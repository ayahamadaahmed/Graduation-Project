"""Staff management for the Provider Admin (P3-07).

A Provider Admin creates and switches the accounts of THEIR provider's receptionists, doctors and lab staff. Rules:
  * only the roles receptionist, doctor and lab_staff can be created here; a Provider Admin is created only by a Platform Admin;
  * a Provider Admin can never change a Provider Admin membership (their own or another) and never their own access;
  * a doctor account must point at an active doctor of the same provider, and a doctor has one active account;
  * a new account gets a server-generated temporary password, shown ONCE, and must change it at the first login;
  * nothing is created while account security is switched off (no account may exist without the forced password change);
  * every change and its audit row (staff_audit_logs) are saved in one transaction.
Granting what a new staff member may do (permissions) and which branches they see is P2-18; until then access is by role only.
"""
import functools
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.core.config import Settings
from app.models.staff_audit_log import StaffAuditLog
from app.repositories.platform_repository import AccountSecurityRepository
from app.repositories.staff_admin_repository import StaffAdminRepository
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.security import account_email
from app.security.password_policy import generate_temporary_password
from app.security.passwords import hash_password
from app.security.staff_context import StaffContext
from app.services.platform_service import _EMAIL
from app.services.staff_access_service import StaffAccessService

MANAGEABLE_ROLES = ("receptionist", "doctor", "lab_staff")   # existing lab accounts can still be deactivated
CREATABLE_ROLES = ("receptionist", "doctor")


def _error(code: int, error: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": error, "message": message, **extra})


def _atomic(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except BaseException:
            self.repository.rollback()
            raise

    return wrapper


@dataclass(frozen=True)
class CreatedStaff:
    user_id: UUID
    membership_id: UUID
    email: str
    role: str
    temporary_password: str


class StaffAdminService:
    def __init__(
        self,
        *,
        repository: StaffAdminRepository,
        audit: StaffAuditRepository,
        security: AccountSecurityRepository,
        staff_access: StaffAccessService,
        settings: Settings,
        provider_id: UUID,
        clock=None,
        sessions=None,
    ) -> None:
        self.repository = repository
        self.audit = audit
        self.security = security
        self.staff_access = staff_access
        self.settings = settings
        self.provider_id = provider_id
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        # Step 3 (optional): staff login sessions; deactivation and password reset end the affected sessions in the same transaction
        self.sessions = sessions

    # ----------------------------------------------------------------- helpers
    def _guard(self, actor: StaffContext) -> None:
        if actor.provider_id != self.provider_id:
            raise _error(403, "PROVIDER_ACCESS_DENIED", "The credential does not belong to this provider.")
        if not self.settings.account_security_enabled:
            # never create or reset an account without the forced password change it depends on
            raise _error(503, "ACCOUNT_SECURITY_DISABLED", "Staff management is unavailable until account security is enabled.")

    def _audit(self, actor: StaffContext, action: str, membership_id: UUID | None, outcome: str = "success") -> None:
        self.audit.add(
            StaffAuditLog(
                provider_id=actor.provider_id, user_id=actor.user_id, membership_id=actor.membership_id, patient_id=None,
                action=action, resource_type="staff_membership", resource_id=str(membership_id) if membership_id else None, outcome=outcome,
            )
        )

    def _manageable(self, actor: StaffContext, membership_id: UUID):
        found = self.repository.get_membership(provider_id=self.provider_id, membership_id=membership_id)
        if found is None:
            raise _error(404, "STAFF_NOT_FOUND", "No staff member of this provider matches this id.")
        membership, user = found
        if membership.id == actor.membership_id or membership.user_id == actor.user_id:
            self._audit(actor, "staff.denied", membership.id, "denied")
            self.repository.commit()
            raise _error(409, "CANNOT_CHANGE_OWN_ACCESS", "A Provider Admin cannot change their own access.")
        if membership.role not in MANAGEABLE_ROLES:
            self._audit(actor, "staff.denied", membership.id, "denied")
            self.repository.commit()
            raise _error(403, "ROLE_NOT_MANAGEABLE", "This role can only be managed by a Platform Admin.")
        return membership, user

    # --------------------------------------------------------------- operations
    @_atomic
    def create(self, actor: StaffContext, *, role: str, doctor_id: UUID | None, email: str | None = None,
               full_name_en: str | None = None, full_name_ar: str | None = None, phone: str | None = None) -> CreatedStaff:
        self._guard(actor)
        if role not in CREATABLE_ROLES:
            raise _error(422, "ROLE_NOT_ALLOWED", "Only receptionist and doctor accounts can be created here.")
        if email is None:
            parts = account_email.name_parts(full_name_en)
            if parts is None:
                raise _error(422, "NAME_REQUIRED_FOR_EMAIL", "Give an email address, or a first and last name in English letters.")
            email = account_email.generate(*parts, self.settings.staff_email_domain,
                                           lambda e: self.staff_access.repository.get_user_by_email(email=e) is not None)
        normalized = email.strip().lower()
        if not _EMAIL.match(normalized) or len(normalized) > 254:
            raise _error(422, "INVALID_EMAIL", "A valid e-mail address is required.")
        if role == "doctor" and doctor_id is not None and self.repository.doctor_has_active_account(provider_id=self.provider_id, doctor_id=doctor_id):
            self._audit(actor, "staff.create", None, "denied")
            self.repository.commit()
            raise _error(409, "DOCTOR_ALREADY_HAS_ACCOUNT", "This doctor already has an active account.")
        temporary = generate_temporary_password(max(16, self.settings.min_password_length + 4))
        try:
            user, membership = self.staff_access.create_staff_account(
                provider_id=self.provider_id, email=normalized, password=temporary, role=role, doctor_id=doctor_id, commit=False
            )
        except HTTPException:
            self.repository.rollback()
            self._audit(actor, "staff.create", None, "denied")
            self.repository.commit()
            raise
        user.full_name_en, user.full_name_ar, user.phone = full_name_en, full_name_ar, phone
        self.security.set_must_change(user.id, True, self._clock())
        self._audit(actor, "staff.create", membership.id)
        self.repository.commit()
        return CreatedStaff(user.id, membership.id, normalized, role, temporary)

    @_atomic
    def set_active(self, actor: StaffContext, membership_id: UUID, active: bool):
        self._guard(actor)
        membership, user = self._manageable(actor, membership_id)
        if active and not user.is_active:
            raise _error(409, "ACCOUNT_INACTIVE", "The account of this staff member is inactive.")
        if active and membership.role == "doctor" and membership.doctor_id is not None and not membership.is_active:
            if self.repository.doctor_has_active_account(provider_id=self.provider_id, doctor_id=membership.doctor_id):
                raise _error(409, "DOCTOR_ALREADY_HAS_ACCOUNT", "This doctor already has an active account.")
        membership.is_active = active
        self._audit(actor, "staff.activate" if active else "staff.deactivate", membership.id)
        if not active and self.sessions is not None:
            self.sessions.revoke_membership(provider_id=self.provider_id, membership_id=membership.id, reason="deactivated",
                                            actor=actor, commit=False)
        self.repository.commit()
        return membership, user

    @_atomic
    def reset_password(self, actor: StaffContext, membership_id: UUID) -> CreatedStaff:
        self._guard(actor)
        membership, user = self._manageable(actor, membership_id)
        temporary = generate_temporary_password(max(16, self.settings.min_password_length + 4))
        now = self._clock()
        user.password_hash = hash_password(temporary)
        self.security.set_must_change(user.id, True, now)
        self.security.reset_failures(user.id, now)
        self._audit(actor, "staff.reset_password", membership.id)
        if self.sessions is not None:
            # the account has a new (temporary) password: every session of the account ends, at every provider
            self.sessions.revoke_user(user.id, "password_reset", actor=actor, commit=False)
        self.repository.commit()
        return CreatedStaff(user.id, membership.id, user.email, membership.role, temporary)

    def list(self, actor: StaffContext, *, role: str | None, is_active: bool | None, limit: int, offset: int):
        if actor.provider_id != self.provider_id:
            raise _error(403, "PROVIDER_ACCESS_DENIED", "The credential does not belong to this provider.")
        return self.repository.list_staff(provider_id=self.provider_id, role=role, is_active=is_active, limit=limit, offset=offset)