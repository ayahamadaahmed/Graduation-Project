"""Branch management for the Provider Admin (P3-05).

A Provider Admin manages the branches of THEIR provider only (the provider comes from the verified credential; a branch of another
provider is "not found"). The branch code is set at creation and does not change. Medical record numbers are issued per provider, so a
branch needs no MRN code. Branches are never deleted, only deactivated. Every change and its audit row are saved in ONE transaction;
a failed audit write rolls the change back.
"""
import functools
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.models.branch import Branch
from app.models.staff_audit_log import StaffAuditLog
from app.repositories.branch_admin_repository import BranchAdminRepository
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.security.staff_context import StaffContext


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


class BranchAdminService:
    def __init__(self, *, repository: BranchAdminRepository, audit: StaffAuditRepository, provider_id: int, published: bool) -> None:
        self.repository = repository
        self.audit = audit
        self.provider_id = provider_id
        # true while the provider is published: its last active branch may then not be deactivated
        self.published = published

    # ----------------------------------------------------------------- helpers
    def _audit(self, staff: StaffContext, action: str, branch_id: int | None, outcome: str = "success") -> None:
        self.audit.add(
            StaffAuditLog(
                provider_id=staff.provider_id, user_id=staff.user_id, membership_id=staff.membership_id, patient_id=None,
                action=action, resource_type="branch", resource_id=str(branch_id) if branch_id else None, outcome=outcome,
            )
        )

    def _own(self, staff: StaffContext, branch_id: int) -> Branch:
        if staff.provider_id != self.provider_id:  # defence in depth: the credential and the provider must agree
            raise _error(403, "PROVIDER_ACCESS_DENIED", "The credential does not belong to this provider.")
        branch = self.repository.get(provider_id=self.provider_id, branch_id=branch_id)
        if branch is None:
            raise _error(404, "BRANCH_NOT_FOUND", "No branch of this provider matches this id.")
        return branch

    @staticmethod
    def _check_timezone(value: str) -> None:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise _error(422, "INVALID_TIMEZONE", "The timezone is not a valid IANA timezone name.") from exc

    def _commit(self) -> None:
        self.repository.commit()

    # --------------------------------------------------------------- operations
    @_atomic
    def create(self, staff: StaffContext, data: dict) -> Branch:
        if staff.provider_id != self.provider_id:
            raise _error(403, "PROVIDER_ACCESS_DENIED", "The credential does not belong to this provider.")
        self._check_timezone(data["timezone"])
        if data.get("whatsapp"):
            raise _error(422, "FIELD_NOT_STORED", "whatsapp cannot be saved yet: the database has no column for it.")
        code = data["code"].upper()
        # medical record numbers are issued per provider, so a branch MRN code is accepted for older clients and ignored
        data = {key: value for key, value in data.items() if key not in ("mrn_code", "whatsapp")}
        if self.repository.get_by_code(provider_id=self.provider_id, code=code) is not None:
            self._audit(staff, "branch.create", None, "denied")
            self._commit()
            raise _error(409, "BRANCH_CODE_EXISTS", "This provider already has a branch with this code.")
        branch = Branch(provider_id=self.provider_id, is_active=True, **{**data, "code": code})
        try:
            self.repository.add(branch)
            self._audit(staff, "branch.create", branch.id)
            self._commit()
        except IntegrityError as exc:
            self.repository.rollback()
            raise _error(409, "BRANCH_CONFLICT", "The branch could not be created because of conflicting data.") from exc
        return branch

    @_atomic
    def update(self, staff: StaffContext, branch_id: int, changes: dict) -> Branch:
        branch = self._own(staff, branch_id)
        if not changes:
            raise _error(422, "NO_CHANGES", "At least one field is required.")
        if "timezone" in changes:
            self._check_timezone(changes["timezone"])
        if changes.get("whatsapp"):
            raise _error(422, "FIELD_NOT_STORED", "whatsapp cannot be saved yet: the database has no column for it.")
        changes = {key: value for key, value in changes.items() if key != "whatsapp"}
        for key, value in changes.items():
            setattr(branch, key, value)
        self._audit(staff, "branch.update", branch.id)
        self._commit()
        return branch

    @_atomic
    def set_active(self, staff: StaffContext, branch_id: int, active: bool) -> Branch:
        branch = self._own(staff, branch_id)
        if not active and branch.is_active and self.published and self.repository.count_active(provider_id=self.provider_id) <= 1:
            self._audit(staff, "branch.deactivate", branch.id, "denied")
            self._commit()
            raise _error(409, "LAST_ACTIVE_BRANCH", "A published provider must keep at least one active branch.")
        branch.is_active = active
        self._audit(staff, "branch.activate" if active else "branch.deactivate", branch.id)
        self._commit()
        return branch

    def get(self, staff: StaffContext, branch_id: int) -> Branch:
        return self._own(staff, branch_id)

    def list(self, staff: StaffContext, *, is_active: bool | None, limit: int, offset: int):
        if staff.provider_id != self.provider_id:
            raise _error(403, "PROVIDER_ACCESS_DENIED", "The credential does not belong to this provider.")
        return self.repository.list(provider_id=self.provider_id, is_active=is_active, limit=limit, offset=offset)