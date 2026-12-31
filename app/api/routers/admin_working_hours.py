from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.services.lab_slot_generation_service import generate_lab_range

from app.core.ids import EntityId, EntityIdPath
from app.api.dependencies import (
    CurrentProvider,
    DatabaseSession,
    WorkingHoursServiceDependency,
)
from app.schemas.working_hours import (
    LabSlotGenerationResultOut,
    SlotGenerationRequest,
    SlotGenerationResult,
    WorkingHourCreate,
    WorkingHourOut,
)

from app.api.trust import ProtectedProvider, ProtectedScope, ProtectedStaff
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.repositories.working_hours_admin_repository import WorkingHoursAdminRepository
from app.repositories.working_hours_repository import WorkingHoursRepository
from app.schemas.working_hours_admin import WorkingHourUpdate
from app.services.working_hours_admin_service import WorkingHoursAdminService

# P2-06: tenant and caller come from a verified credential; the route registry holds the policy.
_P_GET_API_V1_ADMIN_WORKING_HOURS = ProtectedProvider("GET", "/api/v1/admin/working-hours")
_P_POST_API_V1_ADMIN_WORKING_HOURS = ProtectedProvider("POST", "/api/v1/admin/working-hours")
_P_POST_API_V1_ADMIN_WORKING_HOURS_GENERATE_SLOTS = ProtectedProvider("POST", "/api/v1/admin/working-hours/generate-slots")
_P_POST_GENERATE_LAB_SLOTS = ProtectedProvider("POST", "/api/v1/admin/working-hours/generate-lab-slots")
_S_POST_API_V1_ADMIN_WORKING_HOURS = ProtectedStaff("POST", "/api/v1/admin/working-hours")
_SC_CREATE = ProtectedScope("POST", "/api/v1/admin/working-hours")
_SC_PATCH = ProtectedScope("PATCH", "/api/v1/admin/working-hours/{working_hour_id}")
_SC_ON = ProtectedScope("POST", "/api/v1/admin/working-hours/{working_hour_id}/activate")
_SC_OFF = ProtectedScope("POST", "/api/v1/admin/working-hours/{working_hour_id}/deactivate")
_P_PATCH_WH = ProtectedProvider("PATCH", "/api/v1/admin/working-hours/{working_hour_id}")
_S_PATCH_WH = ProtectedStaff("PATCH", "/api/v1/admin/working-hours/{working_hour_id}")
_P_ON_WH = ProtectedProvider("POST", "/api/v1/admin/working-hours/{working_hour_id}/activate")
_S_ON_WH = ProtectedStaff("POST", "/api/v1/admin/working-hours/{working_hour_id}/activate")
_P_OFF_WH = ProtectedProvider("POST", "/api/v1/admin/working-hours/{working_hour_id}/deactivate")
_S_OFF_WH = ProtectedStaff("POST", "/api/v1/admin/working-hours/{working_hour_id}/deactivate")


def _admin_service(provider, session) -> WorkingHoursAdminService:
    """Audited working-hours changes (P3-09), built from the provider of the VERIFIED credential of this very route."""
    return WorkingHoursAdminService(
        repository=WorkingHoursAdminRepository(session), checks=WorkingHoursRepository(session),
        audit=StaffAuditRepository(session), provider_id=provider.id)

router = APIRouter(
    prefix="/admin/working-hours",
    tags=["admin working hours"],
)


@router.post(
    "",
    response_model=WorkingHourOut,
    status_code=status.HTTP_201_CREATED,
)
def create_working_hour(
    data: WorkingHourCreate,
    provider: _P_POST_API_V1_ADMIN_WORKING_HOURS,
    staff: _S_POST_API_V1_ADMIN_WORKING_HOURS,
    scope: _SC_CREATE,
    session: DatabaseSession,
) -> WorkingHourOut:
    # P3-09: audited, and the overlap rule covers every branch of the doctor; P2-18: a receptionist needs the grant and the branch
    working_hour = _admin_service(provider, session).create(staff, data.model_dump(), scope)

    return WorkingHourOut.model_validate(
        working_hour
    )


@router.patch(
    "/{working_hour_id}",
    response_model=WorkingHourOut,
)
def update_working_hour(
    working_hour_id: EntityIdPath,
    data: WorkingHourUpdate,
    provider: _P_PATCH_WH,
    staff: _S_PATCH_WH,
    scope: _SC_PATCH,
    session: DatabaseSession,
) -> WorkingHourOut:
    return WorkingHourOut.model_validate(_admin_service(provider, session).update(staff, working_hour_id, data.changes(), scope))


@router.post(
    "/{working_hour_id}/activate",
    response_model=WorkingHourOut,
)
def activate_working_hour(
    working_hour_id: EntityIdPath,
    provider: _P_ON_WH,
    staff: _S_ON_WH,
    scope: _SC_ON,
    session: DatabaseSession,
) -> WorkingHourOut:
    return WorkingHourOut.model_validate(_admin_service(provider, session).set_active(staff, working_hour_id, True, scope))


@router.post(
    "/{working_hour_id}/deactivate",
    response_model=WorkingHourOut,
)
def deactivate_working_hour(
    working_hour_id: EntityIdPath,
    provider: _P_OFF_WH,
    staff: _S_OFF_WH,
    scope: _SC_OFF,
    session: DatabaseSession,
) -> WorkingHourOut:
    return WorkingHourOut.model_validate(_admin_service(provider, session).set_active(staff, working_hour_id, False, scope))


@router.get(
    "",
    response_model=list[WorkingHourOut],
)
def list_working_hours(
    provider: _P_GET_API_V1_ADMIN_WORKING_HOURS,
    service: WorkingHoursServiceDependency,
    doctor_id: EntityId | None = None,
    branch_id: EntityId | None = None,
    day_of_week: Annotated[
        int | None,
        Query(ge=0, le=6),
    ] = None,
) -> list[WorkingHourOut]:
    rows = service.list(
        provider_id=provider.id,
        doctor_id=doctor_id,
        branch_id=branch_id,
        day_of_week=day_of_week,
    )

    return [
        WorkingHourOut.model_validate(row)
        for row in rows
    ]


@router.post(
    "/generate-lab-slots",
    response_model=LabSlotGenerationResultOut,
)
def generate_lab_slots(
    data: SlotGenerationRequest,
    provider: _P_POST_GENERATE_LAB_SLOTS,
    session: DatabaseSession,
) -> LabSlotGenerationResultOut:
    """Laboratory times from the lab's weekly hours (only future days; running it again adds nothing)."""
    if provider.org_type != "diagnostic_lab":
        raise HTTPException(status_code=400, detail="This provider is not a laboratory.")
    if data.doctor_id is not None:
        raise HTTPException(status_code=400, detail="Laboratory times have no doctor.")
    result = generate_lab_range(
        session, provider_id=provider.id, provider_timezone=provider.timezone, date_from=data.date_from, date_to=data.date_to,
        branch_id=data.branch_id)
    if data.branch_id is not None and not result.branches:
        raise HTTPException(status_code=404, detail="Branch not found.")
    return LabSlotGenerationResultOut(
        provider_id=provider.id, date_from=data.date_from, date_to=data.date_to, branches=result.branches,
        created_slots=result.created, skipped_existing_slots=result.existing, skipped_dates=list(result.skipped_dates[:50]))


@router.post(
    "/generate-slots",
    response_model=SlotGenerationResult,
)
def generate_slots(
    data: SlotGenerationRequest,
    provider: _P_POST_API_V1_ADMIN_WORKING_HOURS_GENERATE_SLOTS,
    service: WorkingHoursServiceDependency,
) -> SlotGenerationResult:
    return service.generate_slots(
        provider_id=provider.id,
        provider_timezone=provider.timezone,
        data=data,
    )