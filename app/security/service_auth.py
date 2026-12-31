"""Service credentials (MCP server, AI gateway, voice gateway, jobs).

A service token proves WHICH SERVICE is calling, for WHICH TENANTS (an explicit allow-list, never a wildcard) and with WHICH
SCOPES. It never authorizes access to an arbitrary patient: routes that act on a patient additionally need a verified-patient
credential (F2), which is checked by the route dependency, not here. Signed with ``SERVICE_JWT_SECRET_KEY`` (different from the
staff secret) and a different audience, so a staff token can never be accepted as a service token or the reverse.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
from jwt import ExpiredSignatureError, InvalidTokenError

from app.core.config import Settings, get_settings
from app.security.tokens import ALGORITHM, TokenError, read_secret

SERVICE_PRINCIPAL = "service"
_SERVICE_PREFIX = "svc:"


@dataclass(frozen=True)
class ServicePrincipal:
    service: str
    scopes: frozenset[str]
    tenants: frozenset[str]
    token_id: UUID


def _secret(settings: Settings) -> str:
    return read_secret(settings.service_jwt_secret_key, "SERVICE_JWT_SECRET_KEY")


def _clean(values: list[str] | tuple[str, ...] | frozenset[str], what: str) -> list[str]:
    cleaned = sorted({str(v).strip() for v in values})
    if not cleaned or any(not v for v in cleaned):
        raise ValueError(f"{what} must not be empty.")
    if any(v == "*" or "*" in v for v in cleaned):
        raise ValueError(f"{what} must be explicit; wildcards are not allowed.")
    return cleaned


def create_service_token(
    *,
    service: str,
    scopes: list[str] | tuple[str, ...] | frozenset[str],
    tenants: list[str] | tuple[str, ...] | frozenset[str],
    minutes: int = 15,
    settings: Settings | None = None,
) -> str:
    """Issue a short-lived service token. Intended for an offline, reviewed issuing script (never an HTTP route)."""
    settings = settings or get_settings()
    if not service.strip():
        raise ValueError("service name is required.")
    if not 0 < minutes <= settings.service_token_max_minutes:
        raise ValueError("service token lifetime is out of range.")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": _SERVICE_PREFIX + service.strip(),
        "principal": SERVICE_PRINCIPAL,
        "scopes": _clean(scopes, "scopes"),
        "tenants": _clean(tenants, "tenants"),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_service_audience,
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
    }
    return jwt.encode(payload, _secret(settings), algorithm=ALGORITHM)


def decode_service_token(token: str, *, settings: Settings | None = None) -> ServicePrincipal:
    settings = settings or get_settings()
    secret = _secret(settings)
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=settings.jwt_service_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "principal", "scopes", "tenants", "iss", "aud", "jti", "iat", "exp"]},
        )
        sub = payload["sub"]
        if payload.get("principal") != SERVICE_PRINCIPAL or not isinstance(sub, str) or not sub.startswith(_SERVICE_PREFIX):
            raise TokenError("Invalid token type.")
        lifetime = int(payload["exp"]) - int(payload["iat"])
        if lifetime <= 0 or lifetime > settings.service_token_max_minutes * 60:
            raise TokenError("Invalid token lifetime.")
        scopes, tenants = payload["scopes"], payload["tenants"]
        if not isinstance(scopes, list) or not isinstance(tenants, list) or not scopes or not tenants:
            raise TokenError("Invalid token claims.")
        if not all(isinstance(v, str) and v and "*" not in v for v in scopes + tenants):
            raise TokenError("Invalid token claims.")
        return ServicePrincipal(
            service=sub[len(_SERVICE_PREFIX):],
            scopes=frozenset(scopes),
            tenants=frozenset(tenants),
            token_id=UUID(payload["jti"]),
        )
    except ExpiredSignatureError as exc:
        raise TokenError("Service token expired.") from exc
    except TokenError:
        raise
    except (InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise TokenError("Invalid service token.") from exc