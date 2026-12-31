"""Access token of a patient ACCOUNT (e-mail and password sign-in).

It is not the phone credential of the booking agents: another principal and another audience, so neither is ever accepted in place
of the other, and neither is accepted on a staff or platform route."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from jwt import InvalidTokenError

from app.core.config import Settings, get_settings
from app.core.ids import parse_id
from app.security.tokens import ALGORITHM, TokenError, read_secret

PATIENT_ACCOUNT_PRINCIPAL = "patient_account"
_PREFIX = "acct:"


@dataclass(frozen=True)
class PatientAccount:
    patient_id: int
    session_id: int | None = None


def _secret(settings: Settings) -> str:
    return read_secret(settings.patient_jwt_secret_key, "PATIENT_JWT_SECRET_KEY")


def create_patient_account_token(*, patient_id: int, settings: Settings | None = None, session_id: int | None = None) -> str:
    settings = settings or get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": _PREFIX + str(patient_id),
        "principal": PATIENT_ACCOUNT_PRINCIPAL,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_patient_account_audience,
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + timedelta(minutes=settings.patient_account_token_minutes),
    }
    if session_id is not None:
        payload["sid"] = str(session_id)
    return jwt.encode(payload, _secret(settings), algorithm=ALGORITHM)


def decode_patient_account_token(token: str, *, settings: Settings | None = None) -> PatientAccount:
    settings = settings or get_settings()
    secret = _secret(settings)
    try:
        payload = jwt.decode(
            token, secret, algorithms=[ALGORITHM], audience=settings.jwt_patient_account_audience, issuer=settings.jwt_issuer,
            options={"require": ["sub", "principal", "iss", "aud", "jti", "iat", "exp"]},
        )
        sub = payload["sub"]
        if payload.get("principal") != PATIENT_ACCOUNT_PRINCIPAL or not isinstance(sub, str) or not sub.startswith(_PREFIX):
            raise TokenError("Invalid token type.")
        sid = payload.get("sid")
        return PatientAccount(patient_id=parse_id(sub[len(_PREFIX):]), session_id=parse_id(sid) if sid is not None else None)
    except TokenError:
        raise
    except (InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise TokenError("Invalid patient account token.") from exc
