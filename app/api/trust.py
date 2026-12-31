"""Trusted authentication context (P2-06).

One rule: the tenant is a property of a VERIFIED credential. The public ``X-Tenant-ID`` header is only a selector that must lie
inside what the credential allows. Behaviour depends on ``TENANT_HEADER_POLICY``:

  legacy   today's header-only behavior for routes that had no login (isolated synthetic test environment only)
  verify   a presented credential is fully verified and a conflicting header is refused; header-only calls still pass but are
           counted and logged. This is NOT secure completion.
  enforce  a verified credential is required; the route guard keeps unintegrated sensitive routes disabled

Missing, malformed, expired or wrongly typed credentials always fail with 401/403; a misconfigured secret or an unreachable
dependency fails with 503. Nothing here logs a token, a secret, a password or a national ID.
"""
import logging
from collections import Counter
from typing import Annotated, Any

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import (
    CatalogServiceDependency,
    DatabaseSession,
    PatientVerificationFactoryDependency,
    PlatformServiceDependency,
    StaffAccessServiceDependency,
    staff_bearer_scheme,
)
from app.core.config import Settings, get_settings
from app.models import Provider
from app.security import route_registry as registry
from app.security.platform_auth import PLATFORM_PRINCIPAL, PlatformPrincipal
from app.security.permissions import StaffScope
from app.security.role_access import role_permissions
from app.security.principals import AuthContext
from app.security.service_auth import SERVICE_PRINCIPAL, decode_service_token
from app.security.staff_context import StaffContext
from app.security.tokens import (
    ALGORITHM,
    STAFF_PRINCIPAL,
    SecurityConfigurationError,
    TokenError,
    decode_access_token,
)

logger = logging.getLogger("uvicorn.error")

# Counters for the migration report (how many header-only calls still happen in verify mode, how many refusals).
TRUST_COUNTERS: Counter = Counter()


def get_scope_repository(session: DatabaseSession):
    """Storage of staff grants (P2-18); built only when a route declares a permission."""
    from app.repositories.staff_access_repository import StaffAccessRepository

    return StaffAccessRepository(session)


ScopeRepositoryDependency = Annotated[object, Depends(get_scope_repository)]


def load_staff_scope(staff: StaffContext, scope_repository: Any) -> StaffScope:
    """What this staff member may do: what their role holds (default deny). A Provider Admin works on every branch of their
    provider; every other role on the branches assigned to them."""
    return StaffScope(
        role=staff.role,
        provider_id=staff.provider_id,
        permissions=scope_repository.active_permissions(provider_id=staff.provider_id, membership_id=staff.membership_id),
        branch_ids=None if staff.role == "provider_admin" else
        scope_repository.active_branch_ids(provider_id=staff.provider_id, membership_id=staff.membership_id),
    )


def get_trust_policy() -> str:
    return get_settings().tenant_header_policy


def _fail(code: int, error: str, message: str, *, bearer: bool = False) -> HTTPException:
    TRUST_COUNTERS[error] += 1
    return HTTPException(
        status_code=code,
        detail={"code": error, "message": message},
        headers={"WWW-Authenticate": "Bearer"} if bearer else None,
    )


def _legacy_header_provider(catalog: Any, header_tenant: str | None) -> Provider:
    """Header-only tenant lookup used by the legacy and verify policies (isolated synthetic test environment only).
    A named function so the existing test suite can keep overriding the old header dependency during the migration."""
    if header_tenant is None:
        raise _fail(422, "TENANT_HEADER_REQUIRED", "X-Tenant-ID is required.")
    provider = catalog.get_provider(header_tenant)
    if provider is None:
        raise _fail(404, "PROVIDER_NOT_FOUND", "No active provider matches X-Tenant-ID.")
    return provider


def _clean_header(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def peek_principal(token: str) -> str | None:
    """Read the principal type WITHOUT trusting it, only to choose which decoder (and secret) must verify the token."""
    try:
        claims = jwt.decode(token, options={"verify_signature": False}, algorithms=[ALGORITHM])
    except Exception:  # noqa: BLE001 - any parsing problem means "not a usable token"
        return None
    value = claims.get("principal") if isinstance(claims, dict) else None
    return value if isinstance(value, str) else None


# ------------------------------------------------------------------ staff
def authenticate_staff(
    *,
    token: str,
    header_tenant: str | None,
    policy: str,
    catalog: Any,
    access: Any,
    settings: Settings | None = None,
    password_change_exempt: bool = False,
) -> tuple[StaffContext, Provider]:
    """Verify a staff token. The provider comes from the token (header only in legacy mode); the account, membership and
    role are re-read from the database on every request, exactly as before."""
    try:
        claims = decode_access_token(token, settings=settings)
    except TokenError as exc:
        raise _fail(401, "INVALID_ACCESS_TOKEN", "The staff access token is invalid or expired.", bearer=True) from exc
    except SecurityConfigurationError as exc:
        logger.error("auth_unavailable reason=staff_secret_misconfigured")
        raise _fail(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.") from exc

    if policy == "legacy":
        if header_tenant is None:
            raise _fail(422, "TENANT_HEADER_REQUIRED", "X-Tenant-ID is required in legacy mode.")
        provider = catalog.get_provider(header_tenant)
        if provider is None:
            raise _fail(404, "PROVIDER_NOT_FOUND", "No active provider matches X-Tenant-ID.")
    else:
        provider = catalog.get_provider_by_id(claims.provider_id)
        if provider is None:
            raise _fail(401, "INVALID_STAFF_SESSION", "The staff session is no longer valid.", bearer=True)
        if header_tenant is not None and header_tenant != provider.tenant_key:
            logger.warning("auth_tenant_header_conflict principal=staff")
            raise _fail(403, "STAFF_TENANT_MISMATCH", "The access token does not belong to this provider.")

    user, membership = access.resolve_current_staff(
        provider_id=provider.id,
        user_id=claims.user_id,
        membership_id=claims.membership_id,
        token_provider_id=claims.provider_id,
    )

    # Step 3: while STAFF_SESSIONS_ENABLED is true the token must name an OPEN session of exactly this account, membership and
    # provider (ended by logout, revocation, idle or absolute timeout). Off: nothing changes. Never allow without the check.
    verify_session = getattr(access, "verify_staff_session", None)
    if verify_session is not None:
        verify_session(claims=claims, user=user, membership=membership)
    elif (settings or get_settings()).staff_sessions_enabled:
        logger.error("auth_unavailable reason=staff_session_checker_missing")
        raise _fail(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.")

    # An account that still has a temporary password may only change it (and read /auth/me). Read from the database on every
    # request, so the restriction cannot be skipped with an old token. Only active once dbo.user_account_security exists.
    if not password_change_exempt and getattr(access, "must_change_password", None) is not None and access.must_change_password(user.id):
        raise _fail(403, "PASSWORD_CHANGE_REQUIRED", "The temporary password must be changed before anything else.")

    return (
        StaffContext(
            user_id=user.id,
            membership_id=membership.id,
            provider_id=provider.id,
            role=membership.role,
            doctor_id=membership.doctor_id,
            session_id=claims.session_id,
        ),
        provider,
    )


# ---------------------------------------------------------------- service
def authenticate_service(
    *,
    token: str,
    header_tenant: str | None,
    scope: str | None,
    catalog: Any,
    settings: Settings | None = None,
):
    """Verify a service token: signature and audience, endpoint scope, tenant allow-list. A service token alone never
    authorizes access to a particular patient."""
    try:
        principal = decode_service_token(token, settings=settings)
    except TokenError as exc:
        raise _fail(401, "INVALID_SERVICE_TOKEN", "The service credential is invalid or expired.", bearer=True) from exc
    except SecurityConfigurationError as exc:
        logger.error("auth_unavailable reason=service_secret_misconfigured")
        raise _fail(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.") from exc

    if scope is not None and scope not in principal.scopes:
        raise _fail(403, "SERVICE_SCOPE_DENIED", "The service credential does not allow this operation.")

    if header_tenant is None:
        if len(principal.tenants) != 1:
            raise _fail(400, "TENANT_REQUIRED", "X-Tenant-ID is required for this credential.")
        (requested,) = tuple(principal.tenants)
    else:
        requested = header_tenant

    if requested not in principal.tenants:
        raise _fail(403, "SERVICE_TENANT_DENIED", "The service credential does not allow this tenant.")

    provider = catalog.get_provider(requested)
    if provider is None:
        raise _fail(403, "SERVICE_TENANT_DENIED", "The service credential does not allow this tenant.")
    return principal, provider


# ------------------------------------------------------------ combination
def resolve_auth(
    *,
    spec: registry.RouteSpec,
    token: str | None,
    header_tenant: str | None,
    policy: str,
    catalog: Any,
    access: Any,
    settings: Settings | None = None,
    patient_token: str | None = None,
    verification_factory: Any = None,
    scope_repository: Any = None,
) -> AuthContext:
    kinds = set(spec.target)
    header_tenant = _clean_header(header_tenant)

    if token is None:
        if policy != "enforce" and registry.header_only_today(spec):
            # legacy and verify keep header-only routes reachable; verify counts and logs them (never secure completion).
            provider = _legacy_header_provider(catalog, header_tenant)
            if policy == "verify":
                TRUST_COUNTERS["verify_unverified_request"] += 1
                logger.warning("auth_verify_unverified_request route=%s %s", spec.method, spec.path)
            return AuthContext(kind="unverified", provider=provider)
        code = "STAFF_AUTH_REQUIRED" if kinds == {"staff"} else "AUTH_REQUIRED"
        raise _fail(401, code, "A valid credential is required.", bearer=True)

    principal = peek_principal(token)

    if principal == STAFF_PRINCIPAL:
        if "staff" not in kinds:
            raise _fail(403, "CREDENTIAL_NOT_ACCEPTED", "This credential type is not accepted here.")
        staff, provider = authenticate_staff(
            token=token, header_tenant=header_tenant, policy=policy, catalog=catalog, access=access, settings=settings,
            password_change_exempt=spec.password_change_exempt,
        )
        if spec.roles and staff.role not in spec.roles:
            raise _fail(403, "STAFF_PERMISSION_DENIED", "This staff role is not allowed to perform this operation.")
        scope = None
        # management routes of a Provider Admin also need the role to hold staff.manage
        permission = spec.permission or ("staff.manage" if spec.roles == ("provider_admin",) else None)
        if permission is not None:
            if scope_repository is None:
                raise _fail(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.")  # never allow without the grants
            scope = load_staff_scope(staff, scope_repository)
            if not scope.can(permission):
                raise _fail(403, "PERMISSION_DENIED", "This staff member has not been granted this permission.")
        return AuthContext(kind="staff", provider=provider, staff=staff, scope=scope)

    if principal == SERVICE_PRINCIPAL:
        if not kinds & {"service", "service_patient"}:
            raise _fail(403, "CREDENTIAL_NOT_ACCEPTED", "This credential type is not accepted here.")
        scope = spec.scopes[0] if spec.scopes else None
        service, provider = authenticate_service(
            token=token, header_tenant=header_tenant, scope=scope, catalog=catalog, settings=settings
        )
        if "service" not in kinds:
            # Patient-bound operations: a service token alone must never reach an arbitrary patient. It must be accompanied by
            # a verified-patient credential (F2, one-time code) that names this provider, this service and this operation.
            if "service_patient" not in spec.enabled or patient_token is None or verification_factory is None:
                raise _fail(403, "PATIENT_CREDENTIAL_REQUIRED", "A verified patient credential is required for this operation.")
            patient = verification_factory().authorize(
                provider_id=provider.id, service_name=service.service, token=patient_token
            )
            return AuthContext(kind="service_patient", provider=provider, service=service, patient=patient)
        return AuthContext(kind="service", provider=provider, service=service)

    if principal == PLATFORM_PRINCIPAL:
        # a platform credential is never a tenant credential (it has no tenant and no clinical access)
        raise _fail(403, "CREDENTIAL_NOT_ACCEPTED", "This credential type is not accepted here.")

    if principal == "patient_account":
        raise _fail(403, "CREDENTIAL_NOT_ACCEPTED", "This credential type is not accepted here.")
    raise _fail(401, "INVALID_ACCESS_TOKEN", "The access token is invalid or expired.", bearer=True)


def _make_dependency(spec: registry.RouteSpec):
    def dependency(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(staff_bearer_scheme)],
        catalog: CatalogServiceDependency,
        access: StaffAccessServiceDependency,
        policy: Annotated[str, Depends(get_trust_policy)],
        verification_factory: PatientVerificationFactoryDependency,
        scope_repository: ScopeRepositoryDependency,
        x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-ID", max_length=100)] = None,
        x_patient_credential: Annotated[str | None, Header(alias="X-Patient-Credential", max_length=2048)] = None,
    ) -> AuthContext:
        try:
            context = resolve_auth(
                spec=spec,
                token=credentials.credentials if credentials is not None else None,
                header_tenant=x_tenant_id,
                policy=policy,
                catalog=catalog,
                access=access,
                patient_token=_clean_header(x_patient_credential),
                verification_factory=verification_factory,
                scope_repository=scope_repository,
            )
        except SQLAlchemyError as exc:
            # The database could not confirm the credential: never allow (fail closed).
            logger.error("auth_unavailable reason=database")
            raise _fail(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.") from exc
        request.state.auth = context
        return context

    dependency.__name__ = f"auth_{spec.method.lower()}_{abs(hash(spec.path)) % 10**8}"
    return dependency


_CACHE: dict[tuple[str, str], Any] = {}


def auth_dependency(method: str, path: str):
    """The (cached) authentication dependency of one registered route, built from the registry."""
    key = (method.upper(), path)
    if key not in _CACHE:
        spec = registry.lookup(*key)
        if spec is None:
            raise LookupError(f"{method} {path} is not in the route registry")
        _CACHE[key] = _make_dependency(spec)
    return _CACHE[key]


def _provider_of(context: AuthContext) -> Provider:
    return context.provider


def _staff_of(context: AuthContext) -> StaffContext:
    if context.staff is None:
        raise _fail(403, "CREDENTIAL_NOT_ACCEPTED", "A staff credential is required.")
    return context.staff


def _service_of(context: AuthContext):
    if context.service is None:
        raise _fail(403, "CREDENTIAL_NOT_ACCEPTED", "A service credential is required.")
    return context.service


def ProtectedService(method: str, path: str):  # noqa: N802
    """The verified ServicePrincipal of a service-only route (shares one evaluation with the other helpers of the same route)."""
    context_dep = auth_dependency(method, path)

    def service_dependency(context: Annotated[AuthContext, Depends(context_dep)]):
        return _service_of(context)

    service_dependency.__name__ = "service_of_" + context_dep.__name__
    return Annotated[Any, Depends(service_dependency)]


def ProtectedContext(method: str, path: str):  # noqa: N802
    """The whole AuthContext of a route, for routes that must also check a patient binding."""
    return Annotated[AuthContext, Depends(auth_dependency(method, path))]


def _scope_of(context: AuthContext) -> StaffScope:
    if context.scope is None:  # the route declares no permission in the registry: a programming error, never an allow
        raise _fail(500, "SCOPE_NOT_LOADED", "This route does not load a staff scope.")
    return context.scope


def ProtectedScope(method: str, path: str):  # noqa: N802
    """The StaffScope (permissions and branches) of a route whose registry entry declares a permission."""
    context_dep = auth_dependency(method, path)

    def scope_dependency(context: Annotated[AuthContext, Depends(context_dep)]) -> StaffScope:
        return _scope_of(context)

    scope_dependency.__name__ = "scope_of_" + context_dep.__name__
    return Annotated[StaffScope, Depends(scope_dependency)]


def ProtectedProvider(method: str, path: str):  # noqa: N802 - used like a type alias in route signatures
    """``provider: ProtectedProvider("POST", "/api/v1/appointments")`` replaces the header-only ``CurrentProvider``."""
    context_dep = auth_dependency(method, path)

    def provider_dependency(context: Annotated[AuthContext, Depends(context_dep)]) -> Provider:
        return _provider_of(context)

    provider_dependency.__name__ = "provider_of_" + context_dep.__name__
    return Annotated[Provider, Depends(provider_dependency)]


def ProtectedStaff(method: str, path: str):  # noqa: N802
    """The verified StaffContext of a staff-only route (shares one evaluation with ProtectedProvider of the same route)."""
    context_dep = auth_dependency(method, path)

    def staff_dependency(context: Annotated[AuthContext, Depends(context_dep)]) -> StaffContext:
        return _staff_of(context)

    staff_dependency.__name__ = "staff_of_" + context_dep.__name__
    return Annotated[StaffContext, Depends(staff_dependency)]


# --------------------------------------------------------------- platform admin
def _platform_permission(path: str) -> str | None:
    """The permission of the Platform Admin role a platform route needs (own-account routes need none)."""
    if path.endswith("/platform/audit"):
        return "audit.read"
    if "/admins" in path:
        return "staff.manage"
    if "/platform/providers" in path:
        return "providers.manage"
    return None


def _make_platform_dependency(permission: str | None = None):
    def dependency(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(staff_bearer_scheme)],
        service: PlatformServiceDependency,
        session: DatabaseSession,
    ) -> PlatformPrincipal:
        if credentials is None:
            raise _fail(401, "PLATFORM_AUTH_REQUIRED", "A platform credential is required.", bearer=True)
        token = credentials.credentials
        kind = peek_principal(token)
        if kind != PLATFORM_PRINCIPAL:
            if kind in (STAFF_PRINCIPAL, SERVICE_PRINCIPAL, "verified_patient", "patient_account"):
                # a tenant credential is never a platform credential
                raise _fail(403, "CREDENTIAL_NOT_ACCEPTED", "This credential type is not accepted here.")
            raise _fail(401, "INVALID_PLATFORM_TOKEN", "The platform credential is invalid or expired.", bearer=True)
        try:
            principal = service.authenticate_token(token)
            if permission is not None and permission not in role_permissions(session, "platform_admin"):
                raise _fail(403, "PERMISSION_DENIED", "This account does not have this permission.")
            return principal
        except SQLAlchemyError as exc:
            logger.error("auth_unavailable reason=database")
            raise _fail(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.") from exc

    return dependency


_PLATFORM_DEPENDENCIES: dict = {}


def ProtectedPlatform(method: str, path: str):  # noqa: N802
    """The verified PlatformPrincipal of a Platform Admin route. The route must be a class P entry of the registry."""
    spec = registry.lookup(method, path)
    if spec is None or spec.cls != "P":
        raise LookupError(f"{method} {path} is not a platform route of the route registry")
    permission = _platform_permission(spec.path)
    if permission not in _PLATFORM_DEPENDENCIES:
        _PLATFORM_DEPENDENCIES[permission] = _make_platform_dependency(permission)
    return Annotated[PlatformPrincipal, Depends(_PLATFORM_DEPENDENCIES[permission])]


# ------------------------------------------------------------------ login
def resolve_login_provider(
    *,
    catalog: Any,
    policy: str,
    body_tenant_key: str | None,
    header_tenant: str | None,
):
    """Tenant selector for staff login. Credentials, not this selector, authorize: the caller still needs a valid password
    AND an active membership. In enforce mode only the body field is used; legacy and verify also accept the header."""
    selector = _clean_header(body_tenant_key)
    if selector is None and policy != "enforce":
        selector = _clean_header(header_tenant)
    if selector is None:
        return None
    return catalog.get_provider(selector)