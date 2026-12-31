"""What the MCP server presents to the backend (P2-05 / P2-06 / F2): a short-lived SERVICE token for each call and, for patient-bound
operations, the verified-patient credential of the current request.

  * The backend default policy is ``enforce``: a header-only call (``X-Tenant-ID``) is refused on every protected route.
  * The service token is minted per call with the ONE scope the route needs (least privilege), the ONE tenant of the call, the fixed
    service name (the patient credential is bound to that name) and a lifetime of a couple of minutes. It is signed with the backend's
    SERVICE_JWT_SECRET_KEY, configured here as MCP_BACKEND_SERVICE_JWT_SECRET_KEY (a different setting from the key that protects the MCP
    server itself).
  * A service token alone never reaches a patient: patient-bound routes also need ``X-Patient-Credential``. Without it the call is
    refused HERE, before any request is made, with a stable code the agent can act on (start a verification).
  * The credential is never sent to the verification routes and never to public routes.
  * Public catalog routes (class A) need neither: they keep the ``X-Tenant-ID`` selector only.
"""
import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt

from mcp_server.config import get_mcp_settings
from mcp_server.request_context import current_patient_credential

ALGORITHM = "HS256"
MIN_SECRET_BYTES = 32
PATIENT_CREDENTIAL_REQUIRED = "PATIENT_VERIFICATION_REQUIRED"
SERVICE_CREDENTIAL_MISSING = "BACKEND_SERVICE_CREDENTIAL_MISSING"
ROUTE_NOT_ALLOWED = "BACKEND_ROUTE_NOT_ALLOWED"

# (method, path pattern, backend scope, needs a verified-PHONE credential). The scopes are the ones of the backend route registry (a test compares
# both). Anything not listed and not public is refused: a new backend call must be listed here on purpose. The national-ID routes of the staff
# flow (/appointments, /patients/...) are deliberately NOT listed: a service can never reach a patient or an appointment through a national ID.
_API = "/api/v1"
RULES: tuple[tuple[str, re.Pattern, str, bool], ...] = tuple(
    (method, re.compile(pattern), scope, patient_bound)
    for method, pattern, scope, patient_bound in (
        ("POST", rf"^{_API}/patient-bookings/confirm$", "booking:write", True),
        ("POST", rf"^{_API}/patient-bookings/lab/confirm$", "booking:write", True),         # L-2: the lab booking (phone credential)
        ("POST", rf"^{_API}/patient-bookings/list$", "booking:read", True),
        ("POST", rf"^{_API}/patient-bookings/profile$", "booking:read", True),
        ("POST", rf"^{_API}/patient-bookings/[^/]+/(cancel|reschedule)$", "booking:write", True),
        # the patient's own online consultation: its status ONLY. /consent and /room-token are not listed on purpose: they are the patient's own acts
        ("POST", rf"^{_API}/patient-consultations/[1-9][0-9]*/state$", "booking:read", True),
        ("POST", rf"^{_API}/patient-verification/challenges$", "patients:verify", False),
        ("POST", rf"^{_API}/patient-verification/challenges/[^/]+/(verify|revoke)$", "patients:verify", False),
    )
)
# public, anonymous, read-only catalog routes of the backend (class A): tenant selector header only
PUBLIC_PREFIXES = (f"{_API}/providers/current", f"{_API}/branches", f"{_API}/specialties", f"{_API}/services", f"{_API}/doctors", f"{_API}/slots",
                   f"{_API}/public/")


class BackendCredentialError(RuntimeError):
    """The call cannot be made safely. ``code`` is stable and safe to show to the agent; the message never contains a secret."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def rule_for(method: str, path: str) -> tuple[str, bool] | None:
    for rule_method, pattern, scope, patient_bound in RULES:
        if method.upper() == rule_method and pattern.fullmatch(path):
            return scope, patient_bound
    return None


def _is_public(method: str, path: str) -> bool:
    return method.upper() == "GET" and any(path == prefix or path.startswith(prefix + "/") or path.startswith(prefix + "?") for prefix in PUBLIC_PREFIXES)


def mint_service_token(*, tenant_id: str, scope: str) -> str:
    settings = get_mcp_settings()
    secret = settings.backend_service_jwt_secret_key.get_secret_value().strip() if settings.backend_service_jwt_secret_key is not None else ""
    if len(secret.encode("utf-8")) < MIN_SECRET_BYTES:
        raise BackendCredentialError(SERVICE_CREDENTIAL_MISSING, "MCP_BACKEND_SERVICE_JWT_SECRET_KEY is not configured (at least 32 bytes are required).")
    minutes = settings.backend_service_token_minutes
    if not 0 < minutes <= 15:
        raise BackendCredentialError(SERVICE_CREDENTIAL_MISSING, "The backend service token lifetime is out of range.")
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": "svc:" + settings.backend_service_name,
            "principal": "service",
            "scopes": [scope],
            "tenants": [tenant_id],
            "iss": settings.backend_jwt_issuer,
            "aud": settings.backend_jwt_audience,
            "jti": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(minutes=minutes),
        },
        secret,
        algorithm=ALGORITHM,
    )


def backend_credential_headers(*, tenant_id: str, method: str, path: str) -> dict[str, str]:
    """Extra headers for one backend call. {} for a public route; raises BackendCredentialError when the call must not be made."""
    clean_path = path.split("?", 1)[0]
    rule = rule_for(method, clean_path)
    if rule is None:
        if _is_public(method, clean_path):
            return {}
        raise BackendCredentialError(ROUTE_NOT_ALLOWED, "This backend route is not available to the MCP server.")
    scope, patient_bound = rule
    headers: dict[str, str] = {}
    if patient_bound:
        credential = current_patient_credential()
        if credential is None:
            raise BackendCredentialError(PATIENT_CREDENTIAL_REQUIRED, "The patient must be verified (one-time code) before this operation.")
        headers["X-Patient-Credential"] = credential
    headers["Authorization"] = "Bearer " + mint_service_token(tenant_id=tenant_id, scope=scope)
    return headers
