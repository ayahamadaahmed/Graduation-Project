"""Verified-phone credential (F2, redesigned 2026-11-03).

DECISION: a one-time code proves control of a PHONE NUMBER, nothing more. It never proves who owns a national ID, and a national ID alone
never opens anything. The credential therefore names a phone (as a keyed hash), never a patient:

  * ``book``  : the phone is the one the caller is registering for a NEW booking. It allows creating one booking whose contact phone is
    this phone. It proves nothing about the national ID typed in the booking.
  * ``manage``: the phone is one that is ALREADY associated with at least one upcoming appointment of this provider (the server checked
    that before it sent any code). It allows ``view``, ``cancel`` and ``reschedule`` of exactly the appointments whose own phone is this
    phone, and nothing else. Nobody can pick a phone to verify somebody else's appointment: an unrelated phone matches nothing.

Further properties:
  * signed with its own secret (``PATIENT_JWT_SECRET_KEY``) and its own audience, so a staff or service token can never be accepted as a
    patient credential, nor the other way round;
  * it names one provider, one phone hash, the exact operations allowed, and the calling service; it lives at most
    ``PATIENT_TOKEN_MINUTES`` (default 10, hard cap 15);
  * it is only half of the proof: the server also re-reads the challenge row on every use (revocation, lock-out, expiry);
  * it never unlocks medical records or any clinical data: those routes do not accept this credential at all.
The token never contains a national ID, a phone number or the code. It holds keyed hashes only. Token values are never logged.
"""
import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from jwt import ExpiredSignatureError, InvalidTokenError

from app.core.ids import parse_id
from app.core.config import Settings, get_settings
from app.security.tokens import ALGORITHM, TokenError, read_secret

PATIENT_PRINCIPAL = "verified_patient"
_PATIENT_PREFIX = "pat:"

BOOK_OPERATIONS = frozenset({"book"})
MANAGE_OPERATIONS = frozenset({"view", "cancel", "reschedule"})
# Online consultation (MedMind integration, 2026-12-07): a credential for JOINING one's own online consultation and giving or withdrawing the
# recording consent. It is a third, separate kind: it can never view, cancel, reschedule or book, and a book/manage credential can never join.
JOIN_OPERATIONS = frozenset({"join_consultation"})
OPERATIONS = BOOK_OPERATIONS | MANAGE_OPERATIONS | JOIN_OPERATIONS
INTENTS = frozenset({"book", "manage", "cancel", "reschedule", "join"})
JOIN_TOKEN_HARD_CAP_MINUTES = 120
CHANNELS = frozenset({"whatsapp", "sms"})


def operations_for(intent: str) -> frozenset[str]:
    if intent == "join":
        return JOIN_OPERATIONS
    if intent in ("cancel", "reschedule"):                 # a code asked for one of them never allows the other
        return frozenset({"view", intent})
    return BOOK_OPERATIONS if intent == "book" else MANAGE_OPERATIONS


def valid_operation_set(ops: "set[str] | frozenset[str] | list[str]") -> bool:
    """A credential is for booking, for managing OR for joining a consultation, never a mix, and never anything else."""
    given = frozenset(ops)
    return bool(given) and (given == BOOK_OPERATIONS or given <= MANAGE_OPERATIONS or given == JOIN_OPERATIONS)


def lifetime_minutes(settings: Settings, ops: "set[str] | frozenset[str] | list[str]") -> int:
    """How long a credential for ``ops`` lives. Book/manage: ``PATIENT_TOKEN_MINUTES`` (hard cap 15). Join: ``PATIENT_JOIN_TOKEN_MINUTES`` (hard cap
    120), because the patient must still be able to WITHDRAW consent late in a consultation; the stored challenge is re-read on every use, so it
    can be revoked at any time."""
    if frozenset(ops) == JOIN_OPERATIONS:
        return max(1, min(settings.patient_join_token_minutes, JOIN_TOKEN_HARD_CAP_MINUTES))
    return max(1, min(settings.patient_token_minutes, 15))


@dataclass(frozen=True)
class VerifiedPatient:
    """Who the credential speaks for: a PHONE (never a patient, never a national ID)."""

    challenge_id: UUID
    provider_id: UUID
    phone_hash: str                  # keyed hash of the verified phone (hash_phone)
    operations: frozenset[str]
    channel: str
    service: str                     # the service principal this credential was issued to


def _secret(settings: Settings) -> str:
    return read_secret(settings.patient_jwt_secret_key, "PATIENT_JWT_SECRET_KEY")


def keyed_hash(settings: Settings, domain: str, value: str) -> str:
    """HMAC-SHA256 with the patient secret, domain-separated so a phone hash can never equal a code hash."""
    key = _secret(settings).encode("utf-8")
    return hmac.new(key, f"{domain}\x1f{value}".encode("utf-8"), hashlib.sha256).hexdigest()


def hash_phone(settings: Settings, normalized_phone: str) -> str:
    return keyed_hash(settings, "phone", normalized_phone)


def hash_code(settings: Settings, challenge_id: UUID, code: str) -> str:
    return keyed_hash(settings, "otp", f"{challenge_id}:{code}")


def create_patient_token(
    *,
    challenge_id: UUID,
    provider_id: UUID,
    phone_hash: str,
    operations: frozenset[str] | set[str] | list[str],
    channel: str,
    service: str,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> tuple[str, datetime]:
    settings = settings or get_settings()
    ops = sorted(set(operations))
    if not valid_operation_set(ops) or not set(ops) <= OPERATIONS:
        raise ValueError("operations are not valid.")
    if not phone_hash:
        raise ValueError("a credential must name the verified phone.")
    now = now or datetime.now(timezone.utc)
    expires = now + timedelta(minutes=lifetime_minutes(settings, ops))
    payload = {
        "sub": _PATIENT_PREFIX + "phone",
        "principal": PATIENT_PRINCIPAL,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_patient_audience,
        "jti": str(challenge_id),
        "tid": str(provider_id),
        "ph": phone_hash,
        "ops": ops,
        "ch": channel,
        "svc": service,
        "iat": now,
        "exp": expires,
    }
    return jwt.encode(payload, _secret(settings), algorithm=ALGORITHM), expires


def decode_patient_token(token: str, *, settings: Settings | None = None) -> VerifiedPatient:
    settings = settings or get_settings()
    secret = _secret(settings)
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=settings.jwt_patient_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "principal", "iss", "aud", "jti", "tid", "ph", "ops", "ch", "svc", "iat", "exp"]},
        )
        sub = payload["sub"]
        if payload.get("principal") != PATIENT_PRINCIPAL or not isinstance(sub, str) or not sub.startswith(_PATIENT_PREFIX):
            raise TokenError("Invalid token type.")
        ops = payload["ops"]
        if not isinstance(ops, list) or not ops or not all(isinstance(o, str) for o in ops) or not set(ops) <= OPERATIONS or not valid_operation_set(ops):
            raise TokenError("Invalid token claims.")
        lifetime = int(payload["exp"]) - int(payload["iat"])
        if lifetime <= 0 or lifetime > lifetime_minutes(settings, ops) * 60:
            raise TokenError("Invalid token lifetime.")
        if not isinstance(payload["ph"], str) or not payload["ph"] or payload["ch"] not in CHANNELS:
            raise TokenError("Invalid token claims.")
        if not isinstance(payload["svc"], str) or not payload["svc"]:
            raise TokenError("Invalid token claims.")
        return VerifiedPatient(
            challenge_id=parse_id(payload["jti"]),
            provider_id=parse_id(payload["tid"]),
            phone_hash=payload["ph"],
            operations=frozenset(ops),
            channel=payload["ch"],
            service=payload["svc"],
        )
    except ExpiredSignatureError as exc:
        raise TokenError("Patient credential expired.") from exc
    except TokenError:
        raise
    except (InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise TokenError("Invalid patient credential.") from exc