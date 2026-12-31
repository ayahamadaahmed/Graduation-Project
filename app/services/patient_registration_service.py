"""Clinic-assisted patient accounts.

A receptionist or Provider Admin checks the person's identity in the clinic, opens or creates the patient record and enters the
personal e-mail. The patient receives a single-use token at that address and chooses their own password; only then is the e-mail
verified and the account usable. The staff member never sees the token or a password. A verified login e-mail is never replaced."""
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.security import account_email
from app.security.passwords import hash_password
from app.services.password_service import VERIFY, PasswordService, invalid_token, token_hash, _utc

logger = logging.getLogger("uvicorn.error")


def _error(code: int, error: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": error, "message": message})


def email_unavailable() -> HTTPException:
    return _error(409, "EMAIL_NOT_AVAILABLE", "This email address cannot be used for this account.")


@dataclass(frozen=True)
class Invitation:
    patient_id: int
    patient_code: str
    medical_record_number: str | None
    patient_created: bool
    invitation_sent: bool


class PatientRegistrationService:
    def __init__(self, *, patients, passwords: PasswordService, settings: Settings) -> None:
        self.patients = patients                  # PatientService: identity protection, normalisation, repository
        self.passwords = passwords
        self.accounts = passwords.repository
        self.settings = settings

    def invite(self, *, staff, provider, national_id: str, full_name: str, phone: str, email: str, language: str) -> Invitation:
        self.passwords.mailer.require_available()
        email = account_email.normalize(email)
        if not account_email.is_valid(email):
            raise _error(422, "INVALID_EMAIL", "A valid e-mail address is required.")
        if email.endswith("@" + self.settings.staff_email_domain.lower()):
            raise _error(422, "PERSONAL_EMAIL_REQUIRED", "A patient account needs the patient's personal email address.")
        name = self.patients._normalize_name(full_name)
        phone = self.patients._normalize_phone(phone)
        try:
            protected = self.patients.identity_protector.protect(national_id)
        except ValueError as exc:
            raise _error(422, "INVALID_NATIONAL_ID", "The national ID must contain 14 digits.") from exc
        repository = self.patients.repository
        try:
            patient = repository.get_by_national_id_hash(protected.hash_value)
            created = patient is None
            if patient is not None:
                if not patient.is_active:
                    raise _error(409, "PATIENT_INACTIVE", "The patient account is inactive.")
                if patient.email_verified_at is not None:
                    if account_email.normalize(patient.email) != email:
                        raise _error(409, "LOGIN_EMAIL_FIXED", "This patient already has a login email, and it cannot be changed.")
                    raise _error(409, "ACCOUNT_ALREADY_ACTIVE", "This patient already has an account.")
            if self.accounts.staff_by_email(email) is not None or self.accounts.patient_login_by_email(email) is not None:
                raise email_unavailable()
            if created:
                year = datetime.now(ZoneInfo(provider.timezone)).year
                patient = repository.create_patient(
                    patient_code=repository.generate_patient_code(year), national_id_hash=protected.hash_value,
                    national_id_encrypted=protected.encrypted_value, national_id_last4=protected.last4, full_name_ar=name,
                    full_name_en=name if language == "en" else None, phone=phone, preferred_language=language)
            profile = repository.get_provider_profile(patient_id=patient.id, provider_id=provider.id)
            if profile is None:
                profile = repository.create_provider_profile(patient_id=patient.id, provider_id=provider.id, preferred_channel="web")
            elif not profile.medical_record_number:
                repository.assign_medical_record_number(profile)
            patient.email = email
            token = self.passwords.issue_token(purpose=VERIFY, minutes=self.settings.patient_invitation_hours * 60, patient_id=patient.id)
            self.accounts.audit(actor_type="staff", user_id=staff.user_id, membership_id=staff.membership_id,
                                provider_id=provider.id, patient_id=patient.id, action="patient.account_invite",
                                resource_type="patient", outcome="success", resource_id=str(patient.id))
            self.accounts.commit()
        except IntegrityError as exc:
            self.accounts.rollback()
            raise _error(409, "PATIENT_CREATE_CONFLICT", "Another request changed this patient at the same time. Try again.") from exc
        except Exception:
            self.accounts.rollback()
            raise
        result = (patient.id, patient.patient_code, profile.medical_record_number, created)
        sent = True
        try:
            self.passwords.mailer.send_invitation(email, token)
        except Exception as exc:  # noqa: BLE001 - the record is saved; the invitation can be sent again
            logger.error("account_mail event=invitation_failed patient=%s reason=%s", result[0], type(exc).__name__)
            sent = False
        return Invitation(*result, invitation_sent=sent)

    def complete(self, *, token: str, password: str) -> None:
        now = datetime.now(timezone.utc)
        row = self.accounts.challenge_by_hash(token_hash(token))
        if row is None or row.purpose != VERIFY or row.status != "pending" or _utc(row.expires_at) <= now or row.patient_account_id is None:
            raise invalid_token()
        patient = self.accounts.patient_by_id(row.patient_account_id)
        if patient is None or not patient.is_active or not patient.email or patient.email_verified_at is not None:
            raise invalid_token()
        email = account_email.normalize(patient.email)
        if self.accounts.staff_by_email(email) is not None or self.accounts.patient_login_by_email(email) is not None:
            raise email_unavailable()
        self.passwords.check_policy(password, email)
        if not self.accounts.consume(challenge_id=row.id, now=now):
            self.accounts.rollback()
            raise invalid_token()
        try:
            patient.password_hash = hash_password(password)
            patient.email_verified_at = now
            self.accounts.session.flush()
            if self.settings.account_security_enabled:
                self.passwords.patient_security.set_password_changed(patient.id, now)
            self.accounts.audit(actor_type="patient", patient_account_id=patient.id, action="patient.account_activate",
                                resource_type="account", outcome="success")
            self.accounts.commit()
        except IntegrityError as exc:
            self.accounts.rollback()     # another account verified the same address first
            raise email_unavailable() from exc
