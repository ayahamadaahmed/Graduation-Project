"""Working-hours management for the Provider Admin (P3-09).

The Provider Admin creates, changes, switches off and on the weekly working hours of THEIR provider's doctors (a row of another provider
is "not found"). Rules: the doctor and the branch must belong to the provider and be active, and the doctor must work at that branch
(the existing repository checks); active hours of the same doctor may not overlap on the same day in ANY branch (a doctor cannot be in
two branches at once: the old check compared one branch only); times are validated (end after start); changing or switching off hours
NEVER changes an existing slot (booked, held, blocked or free): this module does not touch the slots table at all, and the slots that no
longer match the new hours are handled by the slot work of P3-12, P3-13 and P5-14. Every change and its audit row (staff_audit_logs,
ids only) are saved in ONE transaction; a failed audit write rolls the change back.
"""
import functools
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import HTTPException

from app.services.booking_db_errors import maps_database_rules
from app.models.staff_audit_log import StaffAuditLog
from app.models.working_hours import DoctorWorkingHour
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.repositories.working_hours_admin_repository import WorkingHoursAdminRepository
from app.repositories.working_hours_repository import WorkingHoursRepository
from app.security.permissions import StaffScope
from app.security.staff_context import StaffContext


def _error(code: int, error: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": error, "message": message})


def _atomic(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except BaseException:
            self.repository.rollback()
            raise

    return wrapper


class WorkingHoursAdminService:
    def __init__(self, *, repository: WorkingHoursAdminRepository, checks: WorkingHoursRepository, audit: StaffAuditRepository, provider_id: int) -> None:
        self.repository = repository
        self.checks = checks        # the existing repository: doctor, branch and doctor-at-branch checks are reused, not rewritten
        self.audit = audit
        self.provider_id = provider_id

    def _guard(self, actor: StaffContext) -> None:
        if actor.provider_id != self.provider_id:
            raise _error(403, "PROVIDER_ACCESS_DENIED", "The credential does not belong to this provider.")

    def _audit(self, actor: StaffContext, action: str, row_id: int | None, outcome: str = "success") -> None:
        self.audit.add(
            StaffAuditLog(
                provider_id=actor.provider_id, user_id=actor.user_id, membership_id=actor.membership_id, patient_id=None,
                action=f"working_hours.{action}", resource_type="working_hours", resource_id=str(row_id) if row_id else None, outcome=outcome)
        )

    def _own(self, actor: StaffContext, row_id: int, scope: StaffScope | None = None) -> DoctorWorkingHour:
        self._guard(actor)
        row = self.repository.get(provider_id=self.provider_id, row_id=row_id)
        # P2-18: hours of a branch outside the staff member's granted branches are "not found" (a Provider Admin has every branch)
        if row is None or (scope is not None and not scope.can_branch(row.branch_id)):
            raise _error(404, "WORKING_HOURS_NOT_FOUND", "No working hours of this provider match this id.")
        return row

    def _no_overlap(self, actor: StaffContext, action: str, row_id: int | None, *, doctor_id, day_of_week, start_time, end_time) -> None:
        clash = self.repository.overlapping(
            provider_id=self.provider_id, doctor_id=doctor_id, day_of_week=day_of_week, start_time=start_time, end_time=end_time, exclude_id=row_id)
        if clash is not None:
            self._audit(actor, action, row_id, "denied")
            self.repository.commit()
            raise _error(409, "WORKING_HOURS_OVERLAP", "The hours overlap with another active schedule of this doctor (in this or another branch).")

    @maps_database_rules
    @_atomic
    def create(self, actor: StaffContext, data: dict, scope: StaffScope | None = None) -> DoctorWorkingHour:
        self._guard(actor)
        if scope is not None and not scope.can_branch(data["branch_id"]):
            self._audit(actor, "create", None, "denied")
            self.repository.commit()
            raise _error(403, "BRANCH_NOT_IN_SCOPE", "This staff member has not been granted this branch.")
        if not self.checks.doctor_exists(self.provider_id, data["doctor_id"]):
            raise _error(404, "DOCTOR_NOT_FOUND", "Doctor does not belong to this provider.")
        if not self.checks.branch_exists(self.provider_id, data["branch_id"]):
            raise _error(404, "BRANCH_NOT_FOUND", "Branch does not belong to this provider.")
        if not self.checks.doctor_works_at_branch(self.provider_id, data["doctor_id"], data["branch_id"]):
            raise _error(422, "DOCTOR_BRANCH_MISMATCH", "Doctor is not assigned to this branch.")
        self._no_overlap(actor, "create", None, doctor_id=data["doctor_id"], day_of_week=data["day_of_week"],
                         start_time=data["start_time"], end_time=data["end_time"])
        now = datetime.now(timezone.utc)
        row = self.repository.add(DoctorWorkingHour(provider_id=self.provider_id, is_active=True, created_at=now, updated_at=now, **data))
        self._audit(actor, "create", row.id)
        self.repository.commit()
        return row

    @maps_database_rules
    @_atomic
    def update(self, actor: StaffContext, row_id: int, changes: dict, scope: StaffScope | None = None) -> DoctorWorkingHour:
        row = self._own(actor, row_id, scope)
        start, end = changes.get("start_time", row.start_time), changes.get("end_time", row.end_time)
        if end <= start:
            raise _error(422, "INVALID_TIME_RANGE", "end_time must be after start_time.")
        if row.is_active:
            self._no_overlap(actor, "update", row.id, doctor_id=row.doctor_id, day_of_week=row.day_of_week, start_time=start, end_time=end)
        for key, value in changes.items():
            setattr(row, key, value)
        row.updated_at = datetime.now(timezone.utc)
        self._audit(actor, "update", row.id)
        self.repository.commit()
        return row

    @maps_database_rules
    @_atomic
    def set_active(self, actor: StaffContext, row_id: int, active: bool, scope: StaffScope | None = None) -> DoctorWorkingHour:
        row = self._own(actor, row_id, scope)
        if active and not row.is_active:
            if not self.checks.doctor_exists(self.provider_id, row.doctor_id) or not self.checks.branch_exists(self.provider_id, row.branch_id):
                raise _error(409, "DOCTOR_OR_BRANCH_INACTIVE", "The doctor and the branch must be active to switch these hours on.")
            if not self.checks.doctor_works_at_branch(self.provider_id, row.doctor_id, row.branch_id):
                raise _error(422, "DOCTOR_BRANCH_MISMATCH", "Doctor is not assigned to this branch.")
            self._no_overlap(actor, "activate", row.id, doctor_id=row.doctor_id, day_of_week=row.day_of_week, start_time=row.start_time, end_time=row.end_time)
        row.is_active = active
        row.updated_at = datetime.now(timezone.utc)
        self._audit(actor, "activate" if active else "deactivate", row.id)
        self.repository.commit()
        return row