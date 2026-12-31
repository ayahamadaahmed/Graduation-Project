"""Staff-side availability (Receptionist Booking): view working hours and slots, block and unblock free slots, mark a doctor unavailable.
Class B routes; the registry declares the permission of each, the trust layer loads the staff member's grants and branches (default deny),
and the service enforces the branch scope. No patient data is returned; no appointment is ever changed."""
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from app.core.ids import EntityId, EntityIdPath
from app.api.dependencies import DatabaseSession
from app.api.trust import ProtectedProvider, ProtectedScope, ProtectedStaff
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.repositories.staff_availability_repository import StaffAvailabilityRepository
from app.repositories.working_hours_repository import WorkingHoursRepository
from app.schemas.staff_availability import (
    DoctorUnavailabilityRequest,
    DoctorUnavailabilityResult,
    SlotChangeResult,
    SlotIdsRequest,
    SlotOut,
    SlotsResponse,
    WorkingHoursImpact,
)
from app.schemas.working_hours import WorkingHourOut
from app.services.staff_availability_service import StaffAvailabilityService

_BASE = "/api/v1/staff/availability"
_HOURS = ("GET", _BASE + "/working-hours")
_P_HOURS, _S_HOURS, _SC_HOURS = ProtectedProvider(*_HOURS), ProtectedStaff(*_HOURS), ProtectedScope(*_HOURS)
_SLOTS = ("GET", _BASE + "/slots")
_P_SLOTS, _S_SLOTS, _SC_SLOTS = ProtectedProvider(*_SLOTS), ProtectedStaff(*_SLOTS), ProtectedScope(*_SLOTS)
_IMPACT = ("GET", _BASE + "/working-hours/{working_hour_id}/impact")
_P_IMPACT, _S_IMPACT, _SC_IMPACT = ProtectedProvider(*_IMPACT), ProtectedStaff(*_IMPACT), ProtectedScope(*_IMPACT)
_BLOCK = ("POST", _BASE + "/slots/block")
_P_BLOCK, _S_BLOCK, _SC_BLOCK = ProtectedProvider(*_BLOCK), ProtectedStaff(*_BLOCK), ProtectedScope(*_BLOCK)
_UNBLOCK = ("POST", _BASE + "/slots/unblock")
_P_UNBLOCK, _S_UNBLOCK, _SC_UNBLOCK = ProtectedProvider(*_UNBLOCK), ProtectedStaff(*_UNBLOCK), ProtectedScope(*_UNBLOCK)
_DOCTOR = ("POST", _BASE + "/doctor-unavailability")
_P_DOCTOR, _S_DOCTOR, _SC_DOCTOR = ProtectedProvider(*_DOCTOR), ProtectedStaff(*_DOCTOR), ProtectedScope(*_DOCTOR)

router = APIRouter(prefix="/staff/availability", tags=["staff availability"])


def _service(provider, session) -> StaffAvailabilityService:
    return StaffAvailabilityService(repository=StaffAvailabilityRepository(session), checks=WorkingHoursRepository(session),
                                    audit=StaffAuditRepository(session), provider_id=provider.id, provider_timezone=provider.timezone)


@router.get("/working-hours", response_model=list[WorkingHourOut])
def list_working_hours(
    provider: _P_HOURS, staff: _S_HOURS, scope: _SC_HOURS, session: DatabaseSession,
    doctor_id: EntityId | None = None, branch_id: EntityId | None = None, day_of_week: Annotated[int | None, Query(ge=0, le=6)] = None,
) -> list[WorkingHourOut]:
    rows = _service(provider, session).working_hours(staff, scope, doctor_id=doctor_id, branch_id=branch_id, day_of_week=day_of_week)
    return [WorkingHourOut.model_validate(row) for row in rows]


@router.get("/working-hours/{working_hour_id}/impact", response_model=WorkingHoursImpact)
def working_hours_impact(working_hour_id: EntityIdPath, provider: _P_IMPACT, staff: _S_IMPACT, scope: _SC_IMPACT, session: DatabaseSession) -> WorkingHoursImpact:
    from_date, counts = _service(provider, session).hours_impact(staff, scope, working_hour_id)
    return WorkingHoursImpact(working_hours_id=working_hour_id, from_date=from_date, slots_by_status=counts)


@router.get("/slots", response_model=SlotsResponse)
def list_slots(
    provider: _P_SLOTS, staff: _S_SLOTS, scope: _SC_SLOTS, session: DatabaseSession,
    branch_id: EntityId | None = None, doctor_id: EntityId | None = None, date_from: date | None = None, date_to: date | None = None,
    status: str | None = None, limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> SlotsResponse:
    start, end, rows = _service(provider, session).slots(staff, scope, branch_id=branch_id, doctor_id=doctor_id, date_from=date_from,
                                                         date_to=date_to, status=status, limit=limit)
    return SlotsResponse(date_from=start, date_to=end, count=len(rows), slots=[SlotOut.model_validate(row) for row in rows])


@router.post("/slots/block", response_model=SlotChangeResult)
def block_slots(data: SlotIdsRequest, provider: _P_BLOCK, staff: _S_BLOCK, scope: _SC_BLOCK, session: DatabaseSession) -> SlotChangeResult:
    changed, skipped = _service(provider, session).block(staff, scope, data.slot_ids)
    return SlotChangeResult(changed=changed, skipped=skipped)


@router.post("/slots/unblock", response_model=SlotChangeResult)
def unblock_slots(data: SlotIdsRequest, provider: _P_UNBLOCK, staff: _S_UNBLOCK, scope: _SC_UNBLOCK, session: DatabaseSession) -> SlotChangeResult:
    changed, skipped = _service(provider, session).unblock(staff, scope, data.slot_ids)
    return SlotChangeResult(changed=changed, skipped=skipped)


@router.post("/doctor-unavailability", response_model=DoctorUnavailabilityResult)
def doctor_unavailability(data: DoctorUnavailabilityRequest, provider: _P_DOCTOR, staff: _S_DOCTOR, scope: _SC_DOCTOR,
                          session: DatabaseSession) -> DoctorUnavailabilityResult:
    result = _service(provider, session).doctor_unavailable(
        staff, scope, doctor_id=data.doctor_id, branch_id=data.branch_id, date_from=data.date_from, date_to=data.date_to,
        start_time=data.start_time, end_time=data.end_time)
    return DoctorUnavailabilityResult(**result)