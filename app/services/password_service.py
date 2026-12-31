"""Password reset by e-mail (all five account types) and password change of patient accounts.

Only the SHA-256 of an e-mailed token is stored. A request for an unknown address gets the same answer as for a known one."""
import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from app.core.config import Settings
from app.models.account_challenge import AccountAuthChallenge
from app.repositories.account_repository import AccountRepository, PatientSecurityRepository
from app.security import account_email
from app.security.password_policy import password_problems
from app.security.passwords import hash_password, verify_password

logger = logging.getLogger("uvicorn.error")

RESET = "password_reset"
VERIFY = "email_verification"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _error(code: int, error: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": error, "message": message, **extra})


def invalid_token() -> HTTPException:
    # unknown, used, expired, replaced and wrong-purpose tokens all look the same
    return _error(400, "INVALID_OR_EXPIRED_TOKEN", "This link or code is no longer valid. Request a new one.")


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class PasswordService:
    def __init__(self, *, repository: AccountRepository, security, patient_security: PatientSecurityRepository,
                 settings: Settings, mailer, sessions=None) -> None:
        self.repository = repository
        self.security = security
        self.patient_security = patient_security
        self.settings = settings
        self.mailer = mailer
        self.sessions = sessions

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    def check_policy(self, password: str, email: str) -> None:
        problems = password_problems(password, email=email, min_length=self.settings.min_password_length)
        if problems:
            raise _error(422, "WEAK_PASSWORD", "The new password does not meet the password policy.", problems=problems)

    def issue_token(self, *, purpose: str, minutes: int, user_id: int | None = None, patient_id: int | None = None,
                    ip: str | None = None) -> str:
        """Replace any earlier token of this purpose. The caller commits."""
        now = self._now()
        self.repository.revoke_pending(purpose=purpose, user_id=user_id, patient_id=patient_id)
        token = secrets.token_urlsafe(32)
        self.repository.add_challenge(AccountAuthChallenge(
            user_id=user_id, patient_account_id=patient_id, purpose=purpose, token_hash=token_hash(token), status="pending",
            attempts=0, max_attempts=5, requested_ip=(ip or None) and ip[:45], created_at=now,
            expires_at=now + timedelta(minutes=minutes)))
        return token

    # --------------------------------------------------------------------- reset
    def forgot(self, *, email: str, ip: str | None = None):
        """Returns a function that sends the message (or None). The route runs it after answering."""
        self.mailer.require_available()     # the same 503 for every address while no mail can be sent at all
        email = account_email.normalize(email)
        user = self.repository.staff_by_email(email)
        patient = None if user is not None else self.repository.patient_login_by_email(email)
        account = user or patient
        if account is None or not account.is_active:
            return None
        ids = {"user_id": user.id} if user is not None else {"patient_id": patient.id}
        since = self._now() - timedelta(hours=1)
        if self.repository.count_since(purpose=RESET, since=since, **ids) >= self.settings.password_reset_max_per_hour:
            return None
        token = self.issue_token(purpose=RESET, minutes=self.settings.password_reset_minutes, ip=ip, **ids)
        self.repository.commit()
        address = email
        return lambda: self.mailer.send_password_reset(address, token)

    def reset(self, *, token: str, new_password: str) -> None:
        row = self.repository.challenge_by_hash(token_hash(token))
        if row is None or row.purpose != RESET or row.status != "pending" or _utc(row.expires_at) <= self._now():
            raise invalid_token()
        staff = row.user_id is not None
        account = self.repository.staff_by_id(row.user_id) if staff else self.repository.patient_by_id(row.patient_account_id)
        if account is None or not account.is_active or (not staff and account.email_verified_at is None):
            raise invalid_token()
        self.check_policy(new_password, account.email)
        now = self._now()
        if not self.repository.consume(challenge_id=row.id, now=now):
            self.repository.rollback()
            raise invalid_token()
        account.password_hash = hash_password(new_password)
        if staff:
            if self.settings.account_security_enabled:
                self.security.set_password_changed(account.id, now)
            if self.sessions is not None:
                self.sessions.revoke_user(account.id, "password_reset", commit=False)
            self.repository.audit(actor_type="system", action="auth.password_reset", resource_type="user_account",
                                  outcome="success", resource_id=str(account.id))
        else:
            if self.settings.account_security_enabled:
                self.patient_security.set_password_changed(account.id, now)
            if self.sessions is not None:
                self.sessions.revoke_patient(account.id, "password_reset", commit=False)
            self.repository.audit(actor_type="patient", patient_account_id=account.id, action="auth.password_reset",
                                  resource_type="account", outcome="success")
        self.repository.commit()

    # ---------------------------------------------------- patient changes own
    def change_patient_password(self, *, patient, current_password: str, new_password: str) -> None:
        patient = self.repository.patient_by_id(patient.id)     # the row in this unit of work
        now = self._now()
        enabled = self.settings.account_security_enabled
        if (enabled and self.patient_security.is_locked(patient.id, now)) or not verify_password(current_password, patient.password_hash):
            if enabled:
                self.patient_security.register_failure(patient.id, now, max_attempts=self.settings.login_max_failed_attempts,
                                                       lock_minutes=self.settings.login_lockout_minutes)
                self.repository.commit()
            raise _error(403, "CURRENT_PASSWORD_INCORRECT", "The current password is not correct.")
        self.check_policy(new_password, patient.email)
        if current_password == new_password:
            raise _error(422, "WEAK_PASSWORD", "The new password must differ from the current one.")
        patient.password_hash = hash_password(new_password)
        if enabled:
            self.patient_security.set_password_changed(patient.id, now)
        if self.sessions is not None:
            self.sessions.revoke_patient(patient.id, "password_change", commit=False)
        self.repository.audit(actor_type="patient", patient_account_id=patient.id, action="auth.password_change",
                              resource_type="account", outcome="success")
        self.repository.commit()
