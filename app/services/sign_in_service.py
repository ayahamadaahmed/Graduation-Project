"""One e-mail and password sign-in for every account type: Platform Admin, Provider Admin, Receptionist, Doctor, Patient.

No clinic key, patient code, record number, national ID or phone number is accepted. An unknown account, a wrong password, an
inactive or locked account and an account that may not sign in all get the same answer after one password-hash time."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException, status

from app.core.config import Settings
from app.repositories.account_repository import AccountRepository, PatientSecurityRepository
from app.security import account_email
from app.security.passwords import verify_password
from app.security.patient_account import create_patient_account_token
from app.security.platform_auth import create_platform_token
from app.security.role_access import STAFF_ACCOUNT_ROLES, role_permissions
from app.security.tokens import create_access_token
from app.services.staff_access_service import _timing_hash

STAFF = "staff"
PLATFORM = "platform_admin"
PATIENT = "patient"


def _invalid() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "INVALID_CREDENTIALS", "message": "Invalid email or password."},
        headers={"WWW-Authenticate": "Bearer"},
    )


@dataclass
class SignInResult:
    status: str                        # "signed_in" or "clinic_selection_required"
    account_type: str
    role: str | None = None
    access_token: str | None = None
    expires_in: int | None = None
    user_id: int | None = None
    membership_id: int | None = None
    provider_id: int | None = None
    patient_id: int | None = None
    password_change_required: bool = False
    clinics: list = field(default_factory=list)
    issued: object = None              # the session (refresh token), when sessions are on

    def __repr__(self) -> str:         # never print a token
        return f"SignInResult(status={self.status}, account_type={self.account_type}, role={self.role})"


class SignInService:
    def __init__(self, *, repository: AccountRepository, security, patient_security: PatientSecurityRepository,
                 settings: Settings, sessions=None) -> None:
        self.repository = repository
        self.security = security                  # AccountSecurityRepository (staff and platform)
        self.patient_security = patient_security
        self.settings = settings
        self.sessions = sessions

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    def _sessions_on(self) -> bool:
        if not self.settings.staff_sessions_enabled:
            return False
        if self.sessions is None:
            raise HTTPException(status_code=503, detail={"code": "AUTH_UNAVAILABLE", "message": "Authentication is temporarily unavailable."})
        return True

    def _refuse(self, *, actor_type: str, reason: str, user_id=None, patient_id=None):
        # a denied patient/platform row needs the account it is about; everything else is a 'system' row
        if actor_type == PATIENT and patient_id is not None:
            self.repository.audit(actor_type="patient", patient_account_id=patient_id, action="auth.sign_in",
                                  resource_type="account", outcome="denied", resource_id=reason)
        else:
            self.repository.audit(actor_type="system", action="auth.sign_in", resource_type="account", outcome="denied",
                                  resource_id=f"{reason}:{user_id}" if user_id is not None else reason)
        self.repository.commit()
        raise _invalid()

    def _check_password(self, *, account, password: str, security, key: int, actor_type: str) -> None:
        enabled = self.settings.account_security_enabled
        locked = enabled and security.is_locked(key, self._now())
        ok = verify_password(password, account.password_hash or _timing_hash())
        ids = {"patient_id": key} if actor_type == PATIENT else {"user_id": key}
        if locked:
            self._refuse(actor_type=actor_type, reason="locked", **ids)
        if not ok:
            if enabled:
                security.register_failure(key, self._now(), max_attempts=self.settings.login_max_failed_attempts,
                                          lock_minutes=self.settings.login_lockout_minutes)
            self._refuse(actor_type=actor_type, reason="wrong_password", **ids)
        if not account.is_active:
            self._refuse(actor_type=actor_type, reason="inactive", **ids)
        if enabled:
            security.reset_failures(key, self._now())

    def sign_in(self, *, email: str, password: str, provider_id: int | None = None, client_type: str = "web") -> SignInResult:
        email = account_email.normalize(email)
        transport = "body" if client_type == "mobile" else "cookie"
        if self._sessions_on() and transport == "body" and not self.settings.staff_mobile_refresh_enabled:
            raise HTTPException(status_code=422, detail={"code": "MOBILE_SESSIONS_DISABLED", "message": "Sign-in for the mobile app is not enabled on this server."})
        user = self.repository.staff_by_email(email)
        if user is not None:
            admin = self.repository.platform_admin(user.id)
            self._check_password(account=user, password=password, security=self.security, key=user.id, actor_type=STAFF)
            if admin is not None and admin.is_active:
                return self._platform(user, admin, transport)
            return self._staff(user, provider_id, transport)
        patient = self.repository.patient_login_by_email(email)
        if patient is not None and patient.password_hash:
            self._check_password(account=patient, password=password, security=self.patient_security, key=patient.id, actor_type=PATIENT)
            return self._patient(patient, transport)
        verify_password(password, _timing_hash())     # same work as for a real account
        self._refuse(actor_type="system", reason="unknown_account")

    # ------------------------------------------------------------------- by type
    def _staff(self, user, provider_id, transport: str) -> SignInResult:
        allowed = [(m, p) for m, p in self.repository.memberships(user.id) if m.role in STAFF_ACCOUNT_ROLES]
        if not allowed:
            self._refuse(actor_type=STAFF, reason="no_usable_membership", user_id=user.id)
        if provider_id is None and len(allowed) > 1:
            self.repository.commit()
            return SignInResult(status="clinic_selection_required", account_type=STAFF,
                                clinics=[{"provider_id": p.id, "name": p.name} for _, p in allowed])
        chosen = next(((m, p) for m, p in allowed if provider_id is None or p.id == provider_id), None)
        if chosen is None:
            self._refuse(actor_type=STAFF, reason="not_a_member", user_id=user.id)
        membership, provider = chosen
        issued = None
        if self._sessions_on():
            issued = self.sessions.issue(user_id=user.id, membership_id=membership.id, provider_id=provider.id,
                                         role=membership.role, transport=transport)
        else:
            self.repository.audit(actor_type="staff", user_id=user.id, membership_id=membership.id, provider_id=provider.id,
                                  action="auth.login", resource_type="account", outcome="success")
            self.repository.commit()
        token = create_access_token(user_id=user.id, membership_id=membership.id, provider_id=provider.id,
                                    settings=self.settings, session_id=issued.session_id if issued else None)
        must = False
        if self.settings.account_security_enabled:
            row = self.security.get(user.id)
            must = row is not None and bool(row.must_change_password)
        return SignInResult(status="signed_in", account_type=STAFF, role=membership.role, access_token=token,
                            expires_in=self.settings.jwt_access_token_minutes * 60, user_id=user.id,
                            membership_id=membership.id, provider_id=provider.id, password_change_required=must, issued=issued)

    def _platform(self, user, admin, transport: str) -> SignInResult:
        issued = None
        if self._sessions_on():
            issued = self.sessions.issue(user_id=user.id, account_type=PLATFORM, platform_admin_id=admin.id,
                                         role=PLATFORM, transport=transport)
        else:
            self.repository.audit(actor_type="platform_admin", user_id=user.id, platform_admin_id=admin.id,
                                  action="platform.login", resource_type="platform_session", outcome="success")
            self.repository.commit()
        token = create_platform_token(platform_admin_id=admin.id, user_id=user.id, settings=self.settings,
                                      session_id=issued.session_id if issued else None)
        return SignInResult(status="signed_in", account_type=PLATFORM, role=PLATFORM, access_token=token,
                            expires_in=self.settings.platform_token_minutes * 60, user_id=user.id, issued=issued)

    def _patient(self, patient, transport: str) -> SignInResult:
        if "patients.read" not in role_permissions(self.repository.session, PATIENT):
            self._refuse(actor_type=PATIENT, reason="role_has_no_access", patient_id=patient.id)
        issued = None
        if self._sessions_on():
            issued = self.sessions.issue(account_type=PATIENT, patient_account_id=patient.id, role=PATIENT, transport=transport)
        else:
            self.repository.audit(actor_type="patient", patient_account_id=patient.id, action="auth.login",
                                  resource_type="account", outcome="success")
            self.repository.commit()
        token = create_patient_account_token(patient_id=patient.id, settings=self.settings,
                                             session_id=issued.session_id if issued else None)
        return SignInResult(status="signed_in", account_type=PATIENT, role=PATIENT, access_token=token,
                            expires_in=self.settings.patient_account_token_minutes * 60, patient_id=patient.id, issued=issued)
