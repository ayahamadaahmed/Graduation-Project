"""Platform Admin credential (P3-01 to P3-04).

A platform credential proves that an active Platform Admin logged in during the last few minutes. It is accepted ONLY on the
``/api/v1/platform`` routes. It has its own secret (``PLATFORM_JWT_SECRET_KEY``) and its own audience, so a staff, service or
verified-patient token can never be accepted as a platform credential, and a platform credential can never be accepted on a tenant
route. It names no provider: a Platform Admin has no tenant and no clinical access.

It is only half of the proof: on every request the server also re-reads the platform admin row and the account (deactivation
works at once). Token values are never logged.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import jwt
from jwt import ExpiredSignatureError, InvalidTokenError

from app.core.config import Settings, get_settings
from app.core.ids import parse_id
from app.security.tokens import ALGORITHM, TokenError, read_secret

PLATFORM_PRINCIPAL = "platform_admin"
_PREFIX = "pa:"


@dataclass(frozen=True)
class PlatformPrincipal:
    platform_admin_id: int
    user_id: int
    token_id: UUID
    session_id: int | None = None


def _secret(settings: Settings) -> str:
    return read_secret(settings.platform_jwt_secret_key, "PLATFORM_JWT_SECRET_KEY")


def create_platform_token(
    *,
    platform_admin_id: int,
    user_id: int,
    settings: Settings | None = None,
    now: datetime | None = None,
    session_id: int | None = None,
) -> str:
    settings = settings or get_settings()
    now = now or datetime.now(timezone.utc)
    payload = {
        "sub": _PREFIX + str(user_id),
        "principal": PLATFORM_PRINCIPAL,
        "pid": str(platform_admin_id),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_platform_audience,
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + timedelta(minutes=settings.platform_token_minutes),
    }
    if session_id is not None:
        payload["sid"] = str(session_id)
    return jwt.encode(payload, _secret(settings), algorithm=ALGORITHM)


def decode_platform_token(token: str, *, settings: Settings | None = None) -> PlatformPrincipal:
    settings = settings or get_settings()
    secret = _secret(settings)
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=settings.jwt_platform_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "principal", "pid", "iss", "aud", "jti", "iat", "exp"]},
        )
        sub = payload["sub"]
        if payload.get("principal") != PLATFORM_PRINCIPAL or not isinstance(sub, str) or not sub.startswith(_PREFIX):
            raise TokenError("Invalid token type.")
        lifetime = int(payload["exp"]) - int(payload["iat"])
        if lifetime <= 0 or lifetime > min(settings.platform_token_minutes, 30) * 60:
            raise TokenError("Invalid token lifetime.")
        return PlatformPrincipal(
            platform_admin_id=parse_id(payload["pid"]),
            user_id=parse_id(sub[len(_PREFIX):]),
            token_id=UUID(payload["jti"]),
            session_id=parse_id(payload["sid"]) if payload.get("sid") is not None else None,
        )
    except ExpiredSignatureError as exc:
        raise TokenError("Platform credential expired.") from exc
    except TokenError:
        raise
    except (InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise TokenError("Invalid platform credential.") from exc