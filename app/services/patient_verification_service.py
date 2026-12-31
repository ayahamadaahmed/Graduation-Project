"""Phone verification by one-time code (F2, redesigned 2026-11-03).

DECISION: a code proves control of a PHONE NUMBER, nothing more. It does not prove who owns a national ID.
Rules this service enforces (each one has a test):
  * ``book``   : the code goes to the phone the caller is registering for the new booking. It never reads or reveals anything about a
    patient; a national ID is not even a parameter of this service;
  * ``manage`` : a code is sent ONLY when the phone is already associated with an upcoming appointment of this provider (view, cancel,
    reschedule). Nobody can choose another phone to verify someone else's appointment. For any other phone nothing is sent, and the answer
    is identical (a decoy that can never be satisfied), so the call cannot be used to find out which phones have appointments;
  * the answer to "start" is identical in every case, and the rate limits (resend cooldown, per phone per hour, per service per hour)
    apply to every case, decoys included;
  * a code works once, for at most PATIENT_OTP_TTL_MINUTES, and at most PATIENT_OTP_MAX_ATTEMPTS wrong tries lock the challenge;
  * attempts are counted by one conditional UPDATE before the code is compared, so parallel guesses cannot exceed the limit;
  * the resulting credential is bound to provider, phone hash, operations and the calling service, and is re-checked against the stored
    challenge on every use (revocation, lock, expiry);
  * neither the code, a national ID nor a phone number is ever logged or stored in clear.
"""
import logging
import secrets
import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi import HTTPException

from app.core.config import Settings
from app.models.patient_verification import PatientVerificationChallenge
from app.repositories.phone_appointment_repository import PhoneAppointmentRepository
from app.repositories.patient_verification_repository import PatientVerificationRepository
from app.security.patient_auth import (
    INTENTS,
    VerifiedPatient,
    create_patient_token,
    decode_patient_token,
    hash_code,
    hash_phone,
    lifetime_minutes,
    operations_for,
)
from app.security.tokens import SecurityConfigurationError, TokenError
from app.integrations.otp_delivery import ConsoleOtpSender, OtpSender
from app.services.patient_service import PatientService

logger = logging.getLogger("uvicorn.error")

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


@dataclass(frozen=True)
class StartResult:
    challenge_id: int
    expires_in_seconds: int
    resend_after_seconds: int
    delivery: str = "message"


@dataclass(frozen=True)
class VerifyResult:
    credential: str
    expires_in_seconds: int
    operations: list[str]


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _error(code: int, error: str, message: str, **extra) -> HTTPException:
    headers = {"Retry-After": str(extra.pop("retry_after"))} if "retry_after" in extra else None
    return HTTPException(status_code=code, detail={"code": error, "message": message, **extra}, headers=headers)


class PatientVerificationService:
    def __init__(
        self,
        *,
        repository: PatientVerificationRepository,
        sender: OtpSender,
        settings: Settings,
        clock: Callable[[], datetime] | None = None,
        appointments: PhoneAppointmentRepository | None = None,
        patients: object = None,       # accepted and ignored (earlier versions looked patients up by national ID)
        identity: object = None,       # accepted and ignored
    ) -> None:
        self.repository = repository
        self._appointments = appointments
        self.sender = sender
        self.settings = settings
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        return self._clock()

    def _ready(self) -> None:
        try:
            hash_phone(self.settings, "0")  # proves the patient secret is configured and strong enough
        except SecurityConfigurationError as exc:
            logger.error("patient_verification event=unavailable reason=secret_misconfigured")
            raise _error(503, "VERIFICATION_UNAVAILABLE", "Patient verification is temporarily unavailable.") from exc

    def _generate_code(self) -> str:
        length = self.settings.patient_otp_length
        return str(secrets.randbelow(10**length)).zfill(length)

    def _normalize_code(self, code: str) -> str:
        cleaned = "".join(ch for ch in code.translate(_DIGITS) if ch not in " -‏‎٬.")
        if not cleaned.isascii() or not cleaned.isdigit() or len(cleaned) != self.settings.patient_otp_length:
            raise _error(422, "INVALID_CODE_FORMAT", f"The code must be {self.settings.patient_otp_length} digits.")
        return cleaned

    def _fail(self) -> HTTPException:
        return _error(400, "VERIFICATION_FAILED", "The verification code is not valid.")

    # -------------------------------------------------------------------- start
    def _phone_appointments(self) -> PhoneAppointmentRepository:
        if self._appointments is None:
            self._appointments = PhoneAppointmentRepository(self.repository.session)
        return self._appointments

    def start(
        self,
        *,
        provider_id: int,
        service_name: str,
        phone: str,
        channel: str,
        intent: str,
        language: str,
    ) -> StartResult:
        self._ready()
        if intent not in INTENTS:
            raise _error(422, "INVALID_INTENT", "The verification intent is not valid.")
        normalized_phone = PatientService._normalize_phone(phone)        # 422 INVALID_PHONE
        settings = self.settings
        subject_hash = hash_phone(settings, normalized_phone)
        now = self._now()
        hour_ago = now - timedelta(hours=1)
        # Limits first, and independent of the intent, so they cannot be used to find out anything.
        last = self.repository.latest_for_subject(provider_id=provider_id, subject_hash=subject_hash)
        if last is not None:
            wait = settings.patient_otp_resend_cooldown_seconds - int((now - _utc(last)).total_seconds())
            if wait > 0:
                raise _error(429, "VERIFICATION_RATE_LIMITED", "Please wait before requesting another code.", retry_after=wait)
        if self.repository.count_for_subject_since(provider_id=provider_id, subject_hash=subject_hash, since=hour_ago) >= settings.patient_otp_max_per_subject_per_hour:
            raise _error(429, "VERIFICATION_RATE_LIMITED", "Too many verification requests. Try again later.", retry_after=3600)
        if self.repository.count_for_service_since(provider_id=provider_id, service_name=service_name, since=hour_ago) >= settings.patient_otp_max_per_service_per_hour:
            logger.warning("patient_verification event=service_rate_limited provider=%s service=%s", provider_id, service_name)
            raise _error(429, "VERIFICATION_RATE_LIMITED", "Too many verification requests. Try again later.", retry_after=3600)

        destination: str | None = None
        granted = operations_for(intent)
        if intent == "book":
            kind, destination = "booking", normalized_phone
        elif self._phone_appointments().has_upcoming_for_phone(provider_id=provider_id, phone=normalized_phone, from_date=(now - timedelta(days=1)).date()):
            kind, destination = "manage", normalized_phone
        else:
            kind = "decoy"          # no appointment is tied to this phone: nothing is sent, and the caller cannot tell
        if kind == "decoy":
            # A row that can never be satisfied (its "code" is not made of digits): same counters, same answers, nothing sent.
            code = None
            delivery = "suppressed"
        else:
            code = self._generate_code()
            delivery = "sent"

        row = PatientVerificationChallenge(
                provider_id=provider_id,
                subject_hash=subject_hash,
                subject_kind=kind,
                channel=channel,
                operations=",".join(sorted(granted)),
                service_name=service_name,
                code_hash="0" * 64,   # replaced below: the hash is bound to the ID the database assigns
                status="pending",
                attempts=0,
                max_attempts=settings.patient_otp_max_attempts,
                delivery_status=delivery,
                created_at=now,
                expires_at=now + timedelta(minutes=settings.patient_otp_ttl_minutes),
        )
        self.repository.add(row)
        challenge_id = row.id
        row.code_hash = hash_code(settings, challenge_id, code if code is not None else "decoy-" + secrets.token_hex(16))
        self.repository.session.flush()
        self.repository.commit()

        if code is not None and destination is not None:
            try:
                self.sender.send(destination=destination, code=code, language=language, channel=channel, reference=str(challenge_id))
            except Exception as exc:  # noqa: BLE001
                self.repository.set_delivery_status(challenge_id, "failed")
                self.repository.commit()
                logger.error("patient_verification event=delivery_failed challenge=%s provider=%s service=%s intent=%s reason=%s",
                             challenge_id, provider_id, service_name, intent, type(exc).__name__)
                if intent == "book":
                    # p41: 'book' sends to the phone the caller typed, whatever is on file, so saying the code could not be sent reveals
                    # nothing; the patient is never told "a code was sent" when none was. 'manage' keeps ONE answer for every case (a
                    # failure there happens only for phones that have appointments, so reporting it would reveal them).
                    raise _error(503, "VERIFICATION_DELIVERY_FAILED", "The verification code could not be sent right now.")

        logger.info("patient_verification event=challenge_created challenge=%s provider=%s service=%s", challenge_id, provider_id, service_name)
        return StartResult(
            challenge_id=challenge_id,
            expires_in_seconds=settings.patient_otp_ttl_minutes * 60,
            resend_after_seconds=settings.patient_otp_resend_cooldown_seconds,
            delivery="test_console" if isinstance(self.sender, ConsoleOtpSender) else "message",      # of this server, never of this phone
        )

    # ------------------------------------------------------------------- verify
    def verify(self, *, provider_id: int, service_name: str, challenge_id: int, code: str) -> VerifyResult:
        self._ready()
        entered = self._normalize_code(code)
        settings = self.settings
        now = self._now()

        row = self.repository.get(challenge_id)
        if row is None or row.provider_id != provider_id or row.service_name != service_name:
            hash_code(settings, challenge_id, entered)  # similar work, so timing does not separate "unknown" from "wrong"
            raise self._fail()
        if row.status == "locked":
            raise _error(429, "VERIFICATION_LOCKED", "Too many wrong codes. Request a new code.")
        if row.status != "pending":
            raise self._fail()
        if _utc(row.expires_at) <= now:
            raise _error(410, "VERIFICATION_EXPIRED", "The verification code has expired. Request a new code.")

        counted = self.repository.register_attempt(challenge_id=challenge_id, now=now)
        self.repository.commit()
        if not counted:
            row = self.repository.get(challenge_id)
            if row is not None and row.status == "pending" and row.attempts >= row.max_attempts:
                self.repository.lock(challenge_id=challenge_id)
                self.repository.commit()
                raise _error(429, "VERIFICATION_LOCKED", "Too many wrong codes. Request a new code.")
            raise self._fail()

        expected = hash_code(settings, challenge_id, entered)
        if not hmac.compare_digest(expected, row.code_hash) or row.subject_kind == "decoy":
            fresh = self.repository.get(challenge_id)
            remaining = max(0, (fresh.max_attempts - fresh.attempts)) if fresh is not None else 0
            if remaining == 0:
                self.repository.lock(challenge_id=challenge_id)
                self.repository.commit()
                logger.warning("patient_verification event=locked challenge=%s provider=%s service=%s", challenge_id, provider_id, service_name)
                raise _error(429, "VERIFICATION_LOCKED", "Too many wrong codes. Request a new code.")
            logger.info("patient_verification event=wrong_code challenge=%s remaining=%s", challenge_id, remaining)
            raise _error(400, "VERIFICATION_FAILED", "The verification code is not valid.", attempts_remaining=remaining)

        credential_expires = now + timedelta(minutes=lifetime_minutes(settings, set(row.operations.split(","))))
        if not self.repository.accept(challenge_id=challenge_id, now=now, credential_expires_at=credential_expires):
            raise self._fail()  # somebody else just used this code
        self.repository.commit()

        token, expires = create_patient_token(
            challenge_id=challenge_id,
            provider_id=provider_id,
            phone_hash=row.subject_hash,
            operations=set(row.operations.split(",")),
            channel=row.channel,
            service=service_name,
            settings=settings,
            now=now,
        )
        logger.info("patient_verification event=verified challenge=%s provider=%s service=%s", challenge_id, provider_id, service_name)
        return VerifyResult(credential=token, expires_in_seconds=int((expires - now).total_seconds()), operations=sorted(row.operations.split(",")))

    # ------------------------------------------------------------------- revoke
    def revoke(self, *, provider_id: int, service_name: str, challenge_id: int) -> bool:
        done = self.repository.revoke(challenge_id=challenge_id, provider_id=provider_id, service_name=service_name, now=self._now())
        self.repository.commit()
        if done:
            logger.info("patient_verification event=revoked challenge=%s provider=%s service=%s", challenge_id, provider_id, service_name)
        return done

    # ---------------------------------------------------------------- authorize
    def authorize(self, *, provider_id: int, service_name: str, token: str) -> VerifiedPatient:
        """Check a presented credential on a patient-bound route. Signature and claims first, then the stored challenge."""
        try:
            claims = decode_patient_token(token, settings=self.settings)
        except TokenError as exc:
            raise _error(401, "INVALID_PATIENT_CREDENTIAL", "The patient credential is invalid or expired.") from exc
        except SecurityConfigurationError as exc:
            logger.error("patient_verification event=unavailable reason=secret_misconfigured")
            raise _error(503, "VERIFICATION_UNAVAILABLE", "Patient verification is temporarily unavailable.") from exc

        if claims.provider_id != provider_id:
            raise _error(403, "PATIENT_CREDENTIAL_TENANT_MISMATCH", "The patient credential belongs to another provider.")
        if claims.service != service_name:
            raise _error(403, "PATIENT_CREDENTIAL_SERVICE_MISMATCH", "The patient credential was issued to another service.")

        row = self.repository.get(claims.challenge_id)
        now = self._now()
        stale = (
            row is None
            or row.status != "verified"
            or row.provider_id != provider_id
            or row.subject_hash != claims.phone_hash
            or row.subject_kind == "decoy"
            or row.credential_expires_at is None
            or _utc(row.credential_expires_at) <= now
        )
        if stale:
            raise _error(401, "INVALID_PATIENT_CREDENTIAL", "The patient credential is invalid or expired.")
        return claims