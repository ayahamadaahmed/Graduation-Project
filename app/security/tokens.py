"""Staff access tokens (HS256, fixed).

P2-06: staff and service credentials are cryptographically separated. A staff token is signed with ``JWT_SECRET_KEY`` and carries
its own audience; a service token (``service_auth.py``) uses ``SERVICE_JWT_SECRET_KEY`` and a different audience. Decoding pins
the algorithm, the issuer, the audience and the principal type, and requires every claim. Token values are never logged.
"""
from dataclasses import dataclass
from datetime import (
    datetime,
    timedelta,
    timezone,
)
from uuid import (
    UUID,
    uuid4,
)

import jwt
from jwt import (
    ExpiredSignatureError,
    InvalidTokenError,
)

from app.core.ids import parse_id
from app.core.config import (
    Settings,
    get_settings,
)

# Fixed on purpose: no algorithm negotiation, no configurable downgrade.
ALGORITHM = "HS256"
STAFF_PRINCIPAL = "staff"
MIN_SECRET_BYTES = 32


@dataclass(frozen=True)
class AccessTokenClaims:
    user_id: int
    membership_id: int
    provider_id: int
    jti: UUID
    # Step 3: the staff session this token belongs to (claim "sid"); None for tokens issued while sessions are off
    session_id: int | None = None


class TokenError(Exception):
    pass


class SecurityConfigurationError(RuntimeError):
    """A signing secret is missing or unusable. Callers must fail closed (never allow)."""


def read_secret(secret, name: str) -> str:
    """Return a signing secret or raise SecurityConfigurationError. The secret value is never part of the message."""
    if secret is None:
        raise SecurityConfigurationError(f"{name} is required.")
    value = secret.get_secret_value().strip()
    if len(value.encode("utf-8")) < MIN_SECRET_BYTES:
        raise SecurityConfigurationError(f"{name} must be at least {MIN_SECRET_BYTES} bytes.")
    return value


def _get_jwt_secret(settings: Settings) -> str:
    return read_secret(settings.jwt_secret_key, "JWT_SECRET_KEY")


def create_access_token(
    *,
    user_id: int,
    membership_id: int,
    provider_id: int,
    settings: Settings | None = None,
    session_id: int | None = None,
) -> str:

    settings = settings or get_settings()

    if settings.jwt_access_token_minutes <= 0:
        raise SecurityConfigurationError("JWT_ACCESS_TOKEN_MINUTES must be greater than zero.")

    secret = _get_jwt_secret(settings)
    now = datetime.now(timezone.utc)

    payload = {
        "sub": str(user_id),
        "membership_id": str(membership_id),
        "provider_id": str(provider_id),
        "token_type": "access",
        "principal": STAFF_PRINCIPAL,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_staff_audience,
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_access_token_minutes),
    }
    if session_id is not None:
        payload["sid"] = str(session_id)

    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def decode_access_token(
    token: str,
    *,
    settings: Settings | None = None,
) -> AccessTokenClaims:

    settings = settings or get_settings()
    secret = _get_jwt_secret(settings)

    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=settings.jwt_staff_audience,
            issuer=settings.jwt_issuer,
            options={
                "require": [
                    "sub",
                    "membership_id",
                    "provider_id",
                    "token_type",
                    "principal",
                    "iss",
                    "aud",
                    "jti",
                    "iat",
                    "exp",
                ],
            },
        )

        if payload.get("token_type") != "access" or payload.get("principal") != STAFF_PRINCIPAL:
            raise TokenError("Invalid token type.")

        return AccessTokenClaims(
            user_id=parse_id(payload["sub"]),
            membership_id=parse_id(payload["membership_id"]),
            provider_id=parse_id(payload["provider_id"]),
            jti=UUID(payload["jti"]),
            session_id=parse_id(payload["sid"]) if payload.get("sid") is not None else None,
        )

    except ExpiredSignatureError as exc:
        raise TokenError("Access token expired.") from exc

    except TokenError:
        raise

    except (InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise TokenError("Invalid access token.") from exc