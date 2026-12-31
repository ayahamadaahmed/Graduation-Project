"""Staff-side availability for the Receptionist (P3-12, P3-13): view hours and slots, block and unblock FREE slots, mark a doctor
unavailable. Every method needs the StaffScope the route loaded (permission already checked by the route registry); here the BRANCH
scope is enforced. Rules:
  * a slot or hours row of a branch outside the granted branches is "not found" (nothing is confirmed to exist);
  * only a slot that is ``available`` can be blocked and only a ``blocked`` one can be freed: booked and held slots and every
    appointment are never touched, they are reported;
  * every change and its audit rows (staff_audit_logs, ids only) are saved in ONE transaction; a failed audit write rolls the change back.
"""
import functools
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.models.staff_audit_log import StaffAuditLog
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.repositories.staff_availability_repository import StaffAvailabilityRepository
from app.repositories.working_hours_repository import WorkingHoursRepository
from app.schemas.staff_availability import MAX_RANGE_DAYS
from app.security.permissions import StaffScope
from app.security.staff_context import StaffContext

SLOT_STATUSES = frozenset({"available", "held", "booked", "blocked"})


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


class StaffAvailabilityService:
    def __init__(self, *, repository: StaffAvailabilityRepository, checks: WorkingHoursRepository, audit: StaffAuditRepository,
                 provider_id: int, provider_timezone: str) -> None:
        self.repository = repository
        self.checks = checks
        self.audit = audit
        self.provider_id = provider_id
        self.timezone = provider_timezone

    def _guard(self, actor: StaffContext) -> None:
        if actor.provider_id != self.provider_id:
            raise _error(403, "PROVIDER_ACCESS_DENIED", "The credential does not belong to this provider.")

    def today(self) -> date:
        return datetime.now(ZoneInfo(self.timezone)).date()

    def _audit(self, actor: StaffContext, action: str, resource_type: str, resource_id, outcome: str = "success") -> None:
        self.audit.add(StaffAuditLog(provider_id=actor.provider_id, user_id=actor.user_id, membership_id=actor.membership_id,
                                     patient_id=None, action=action, resource_type=resource_type,
                                     resource_id=str(resource_id) if resource_id is not None else None, outcome=outcome))

    # ---- views ------------------------------------------------------------------------------------------------------------------------
    def working_hours(self, actor: StaffContext, scope: StaffScope, *, doctor_id=None, branch_id=None, day_of_week=None):
        self._guard(actor)
        return self.repository.list_working_hours(provider_id=self.provider_id, branch_ids=scope.branch_ids, doctor_id=doctor_id,
                                                  branch_id=branch_id, day_of_week=day_of_week)

    def slots(self, actor: StaffContext, scope: StaffScope, *, branch_id=None, doctor_id=None, date_from: date | None = None,
              date_to: date | None = None, status: str | None = None, limit: int = 500) -> tuple[date, date, list[dict]]:
        self._guard(actor)
        date_from = date_from or self.today()
        date_to = date_to or date_from + timedelta(days=6)
        if date_to < date_from or (date_to - date_from).days >= MAX_RANGE_DAYS:
            raise _error(422, "INVALID_DATE_RANGE", f"date_to must not be before date_from and the range may not exceed {MAX_RANGE_DAYS} days.")
        if status is not None and status not in SLOT_STATUSES:
            raise _error(422, "INVALID_STATUS", "Unknown slot status.")
        rows = self.repository.list_slots(provider_id=self.provider_id, branch_ids=scope.branch_ids, branch_id=branch_id, doctor_id=doctor_id,
                                          date_from=date_from, date_to=date_to, status=status, limit=limit)
        return date_from, date_to, rows

    def hours_impact(self, actor: StaffContext, scope: StaffScope, row_id: int) -> tuple[date, dict[str, int]]:
        self._guard(actor)
        row = self.repository.working_hours_row(provider_id=self.provider_id, row_id=row_id)
        if row is None or not scope.can_branch(row.branch_id):
            raise _error(404, "WORKING_HOURS_NOT_FOUND", "No working hours of this provider match this id.")
        today = self.today()
        return today, self.repository.impact_of_working_hours(provider_id=self.provider_id, working_hours_id=row_id, from_date=today)

    # ---- changes ----------------------------------------------------------------------------------------------------------------------
    def _report(self, slot_ids: list[int], changed: list[int], scope: StaffScope, wanted_status: str, not_reason: str) -> list[dict]:
        states = self.repository.slot_states(provider_id=self.provider_id, slot_ids=slot_ids, branch_ids=scope.branch_ids)
        today = self.today()
        changed_set = set(changed)
        skipped = []
        for slot_id in slot_ids:
            if slot_id in changed_set:
                continue
            state = states.get(slot_id)
            if state is None:
                reason = "not_found"
            elif state[1] < today:
                reason = "past"
            elif state[0] == "booked":
                reason = "booked"
            elif state[0] == "held":
                reason = "held"
            elif state[0] == wanted_status:
                reason = not_reason
            else:
                reason = "unavailable"
            skipped.append({"slot_id": slot_id, "reason": reason})
        return skipped

    @_atomic
    def block(self, actor: StaffContext, scope: StaffScope, slot_ids: list[int]) -> tuple[list[int], list[dict]]:
        self._guard(actor)
        ids = list(dict.fromkeys(slot_ids))
        changed = self.repository.block_slots(provider_id=self.provider_id, slot_ids=ids, branch_ids=scope.branch_ids, from_date=self.today())
        for slot_id in changed:
            self._audit(actor, "availability.slot.block", "availability_slot", slot_id)
        skipped = self._report(ids, changed, scope, wanted_status="blocked", not_reason="already_blocked")
        self.repository.commit()
        return changed, skipped

    @_atomic
    def unblock(self, actor: StaffContext, scope: StaffScope, slot_ids: list[int]) -> tuple[list[int], list[dict]]:
        self._guard(actor)
        ids = list(dict.fromkeys(slot_ids))
        changed = self.repository.unblock_slots(provider_id=self.provider_id, slot_ids=ids, branch_ids=scope.branch_ids, from_date=self.today())
        for slot_id in changed:
            self._audit(actor, "availability.slot.unblock", "availability_slot", slot_id)
        skipped = self._report(ids, changed, scope, wanted_status="available", not_reason="not_blocked")
        self.repository.commit()
        return changed, skipped

    @_atomic
    def doctor_unavailable(self, actor: StaffContext, scope: StaffScope, *, doctor_id: int, branch_id: int, date_from: date, date_to: date,
                           start_time=None, end_time=None) -> dict:
        self._guard(actor)
        if not scope.can_branch(branch_id):
            self._audit(actor, "availability.doctor.unavailable", "doctor", doctor_id, "denied")
            self.repository.commit()
            raise _error(403, "BRANCH_NOT_IN_SCOPE", "This staff member has not been granted this branch.")
        if not self.checks.doctor_exists(self.provider_id, doctor_id):
            raise _error(404, "DOCTOR_NOT_FOUND", "Doctor does not belong to this provider.")
        if not self.checks.branch_exists(self.provider_id, branch_id):
            raise _error(404, "BRANCH_NOT_FOUND", "Branch does not belong to this provider.")
        date_from = max(date_from, self.today())      # the past is never touched
        if date_to < date_from:
            raise _error(422, "INVALID_DATE_RANGE", "The whole range is in the past.")
        window = dict(provider_id=self.provider_id, doctor_id=doctor_id, branch_id=branch_id, date_from=date_from, date_to=date_to,
                      start_time=start_time, end_time=end_time)
        blocked = self.repository.block_doctor_window(**window)
        kept, held = self.repository.doctor_window_not_changed(**window)
        self._audit(actor, "availability.doctor.unavailable", "doctor", doctor_id)
        for slot_id in blocked:
            self._audit(actor, "availability.doctor.unavailable.slot", "availability_slot", slot_id)
        self.repository.commit()
        return {"blocked_count": len(blocked), "blocked_slot_ids": blocked, "appointments_kept": kept, "held_slots_left_alone": held}