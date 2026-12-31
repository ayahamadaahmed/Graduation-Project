from fastapi import (
    APIRouter,
    Header,
    HTTPException,
    Query,
    status,
)
from typing import Annotated

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.core.ids import EntityId, EntityIdPath
from app.api.dependencies import DatabaseSession

from app.repositories.lab_availability_repository import (
    LabAvailabilityRepository,
)

from app.schemas.lab_booking import (
    LabAvailableSlot,
    LabSlotsResponse,
)

from app.api.dependencies import (
    AppointmentServiceDependency,
    LabBookingServiceDependency,
    CurrentProvider,
    CurrentStaff,
)

from app.schemas.lab_booking import (
    LabBookingRequest,
    LabBookingResponse,
)

from app.schemas.appointment import (
    AppointmentCancelRequest,
    AppointmentCancelResponse,
    AppointmentCreateRequest,
    AppointmentCreateResponse,
    AppointmentDetails,
    AppointmentRead,
    AppointmentRescheduleRequest,
    AppointmentRescheduleResponse,
    AppointmentSearchByNationalIdRequest,
    AppointmentsByNationalIdResponse,
    PatientAppointmentsResponse,
    AppointmentLookupRequest,
    AppointmentLookupResponse,
)

from app.api.trust import ProtectedContext, ProtectedProvider, ProtectedStaff
from app.api.patient_binding import booking_origin, enforce_patient_binding, enforce_result_owner
from app.api.booking_scope import (
    allowed_branches,
    audit_booking,
    branches_of,
    require_appointment_in_scope,
    require_new_slot_in_scope,
    require_result_in_scope,
    require_slot_in_scope,
    staff_identity,
)

# P2-06: tenant and caller come from a verified credential; the route registry holds the policy.
_P_GET_API_V1_APPOINTMENTS_PATIENT_PATIENT_ID = ProtectedProvider("GET", "/api/v1/appointments/patient/{patient_id}")
_P_GET_API_V1_APPOINTMENTS_REFERENCE_APPOINTMENT_REFERENCE = ProtectedProvider("GET", "/api/v1/appointments/reference/{appointment_reference}")
_P_POST_API_V1_APPOINTMENTS = ProtectedProvider("POST", "/api/v1/appointments")
_P_POST_API_V1_APPOINTMENTS_APPOINTMENT_REFERENCE_CANCEL = ProtectedProvider("POST", "/api/v1/appointments/{appointment_reference}/cancel")
_P_POST_API_V1_APPOINTMENTS_APPOINTMENT_REFERENCE_RESCHEDULE = ProtectedProvider("POST", "/api/v1/appointments/{appointment_reference}/reschedule")
_P_POST_API_V1_APPOINTMENTS_LAB = ProtectedProvider("POST", "/api/v1/appointments/lab")
_P_POST_API_V1_APPOINTMENTS_LOOKUP = ProtectedProvider("POST", "/api/v1/appointments/lookup")
_P_POST_API_V1_APPOINTMENTS_SEARCH_BY_NATIONAL_ID = ProtectedProvider("POST", "/api/v1/appointments/search-by-national-id")
_S_POST_API_V1_APPOINTMENTS_LAB = ProtectedStaff("POST", "/api/v1/appointments/lab")
_C_GET_API_V1_APPOINTMENTS_PATIENT_PATIENT_ID = ProtectedContext("GET", "/api/v1/appointments/patient/{patient_id}")
_C_GET_API_V1_APPOINTMENTS_REFERENCE_APPOINTMENT_REFERENCE = ProtectedContext("GET", "/api/v1/appointments/reference/{appointment_reference}")
_C_POST_API_V1_APPOINTMENTS = ProtectedContext("POST", "/api/v1/appointments")
_C_POST_API_V1_APPOINTMENTS_APPOINTMENT_REFERENCE_CANCEL = ProtectedContext("POST", "/api/v1/appointments/{appointment_reference}/cancel")
_C_POST_API_V1_APPOINTMENTS_APPOINTMENT_REFERENCE_RESCHEDULE = ProtectedContext("POST", "/api/v1/appointments/{appointment_reference}/reschedule")
_C_POST_API_V1_APPOINTMENTS_LOOKUP = ProtectedContext("POST", "/api/v1/appointments/lookup")
_C_POST_API_V1_APPOINTMENTS_SEARCH_BY_NATIONAL_ID = ProtectedContext("POST", "/api/v1/appointments/search-by-national-id")

IdempotencyKey = Annotated[
    str | None,
    Header(
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
    ),
]

LabIdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
    ),
]

router = APIRouter(
    prefix="/appointments",
    tags=["appointments"],
)

@router.post(
    "",
    response_model=AppointmentCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_appointment(
    data: AppointmentCreateRequest,
    provider: _P_POST_API_V1_APPOINTMENTS,
    context: _C_POST_API_V1_APPOINTMENTS,
    service: AppointmentServiceDependency,
    idempotency_key: IdempotencyKey = None,
) -> AppointmentCreateResponse:

    enforce_patient_binding(context, operation="book", national_id=data.national_id)
    origin = booking_origin(context) or staff_identity(context)
    if origin is not None:
        # who created the booking comes from the verified credential, never from the request body
        data = data.model_copy(update={"created_by_type": origin[0], "created_by_reference": origin[1]})
    if context.kind == "staff":
        # the channel of a booking made by staff is 'staff' (allowed by CK_appointments_channel); the caller cannot pick another one
        data = data.model_copy(update={"channel": "staff"})
    # staff: branch scope (P2-18) and one audit row saved in the SAME transaction as the booking
    session = service.repository.session
    require_slot_in_scope(context, session, provider.id, data.slot_id, action="booking.create")
    audit_booking(context, session, "booking.create", "availability_slot", data.slot_id)

    return service.create_confirmed_booking(
        provider_id=provider.id,
        provider_timezone=provider.timezone,
        data=data,
        idempotency_key=idempotency_key,
    )


@router.post(
    "/lab",
    response_model=LabBookingResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_lab_appointment(
    data: LabBookingRequest,
    provider: _P_POST_API_V1_APPOINTMENTS_LAB,
    staff: _S_POST_API_V1_APPOINTMENTS_LAB,
    service: LabBookingServiceDependency,
    idempotency_key: LabIdempotencyKey,
) -> LabBookingResponse:

    # Defense in depth: ensure the authenticated
    # staff member belongs to this provider.
    if staff.provider_id != provider.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "PROVIDER_ACCESS_DENIED",
            },
        )

    # Never trust audit identity fields
    # supplied in the HTTP request body.
    trusted_data = data.model_copy(
        update={
            "created_by_type": "staff",
            "created_by_reference": str(staff.user_id),
        }
    )

    return service.create_booking(
        provider_id=provider.id,
        data=trusted_data,
        idempotency_key=idempotency_key,
    )

@router.post(
    "/{appointment_reference}/cancel",
    response_model=AppointmentCancelResponse,
)
def cancel_appointment(
    appointment_reference: str,
    data: AppointmentCancelRequest,
    provider: _P_POST_API_V1_APPOINTMENTS_APPOINTMENT_REFERENCE_CANCEL,
    context: _C_POST_API_V1_APPOINTMENTS_APPOINTMENT_REFERENCE_CANCEL,
    service: AppointmentServiceDependency,
    idempotency_key: IdempotencyKey = None,
) -> AppointmentCancelResponse:

    enforce_patient_binding(context, operation="cancel", national_id=data.national_id)
    identity = staff_identity(context)
    if identity is not None:
        data = data.model_copy(update={"changed_by": identity[0], "actor_reference": identity[1]})
    session = service.repository.session
    require_appointment_in_scope(context, session, provider.id, appointment_reference, action="booking.cancel")
    audit_booking(context, session, "booking.cancel", "appointment", appointment_reference)

    return service.cancel_booking(
        provider_id=provider.id,
        appointment_reference=(
            appointment_reference
        ),
        data=data,
        idempotency_key=idempotency_key,
    )

@router.post(
    "/{appointment_reference}/reschedule",
    response_model=AppointmentRescheduleResponse,
)
def reschedule_appointment(
    appointment_reference: str,
    data: AppointmentRescheduleRequest,
    provider: _P_POST_API_V1_APPOINTMENTS_APPOINTMENT_REFERENCE_RESCHEDULE,
    context: _C_POST_API_V1_APPOINTMENTS_APPOINTMENT_REFERENCE_RESCHEDULE,
    service: AppointmentServiceDependency,
    idempotency_key: IdempotencyKey = None,
) -> AppointmentRescheduleResponse:
    enforce_patient_binding(context, operation="reschedule", national_id=data.national_id)
    identity = staff_identity(context)
    if identity is not None:
        data = data.model_copy(update={"changed_by": identity[0], "actor_reference": identity[1]})
    session = service.repository.session
    require_appointment_in_scope(context, session, provider.id, appointment_reference, action="booking.reschedule")
    require_new_slot_in_scope(context, session, provider.id, appointment_reference, data.new_slot_id, action="booking.reschedule")
    audit_booking(context, session, "booking.reschedule", "appointment", appointment_reference)
    return service.reschedule_booking(
        provider_id=provider.id,
        provider_timezone=provider.timezone,
        appointment_reference=appointment_reference,
        data=data,
        idempotency_key=idempotency_key,
    )

@router.get(
    "/reference/{appointment_reference}",
    response_model=AppointmentDetails,
)
def get_appointment_by_reference(
    appointment_reference: str,
    provider: _P_GET_API_V1_APPOINTMENTS_REFERENCE_APPOINTMENT_REFERENCE,
    context: _C_GET_API_V1_APPOINTMENTS_REFERENCE_APPOINTMENT_REFERENCE,
    service: AppointmentServiceDependency,
) -> AppointmentDetails:
    enforce_patient_binding(context, operation="view")
    details = service.get_booking_by_reference(
        provider_id=provider.id,
        appointment_reference=(
            appointment_reference
        ),
    )
    enforce_result_owner(
        context,
        details.patient_id,
        not_found_code="APPOINTMENT_NOT_FOUND",
        not_found_message="The appointment was not found for this provider.",
    )
    require_result_in_scope(context, service.repository.session, details.branch_id, action="booking.view", reference=appointment_reference)
    return details


@router.get(
    "/patient/{patient_id}",
    response_model=PatientAppointmentsResponse,
)
def get_patient_appointments(
    patient_id: EntityIdPath,
    provider: _P_GET_API_V1_APPOINTMENTS_PATIENT_PATIENT_ID,
    context: _C_GET_API_V1_APPOINTMENTS_PATIENT_PATIENT_ID,
    service: AppointmentServiceDependency,
    include_cancelled: bool = False,
    limit: Annotated[
        int,
        Query(
            ge=1,
            le=100,
        ),
    ] = 50,
) -> PatientAppointmentsResponse:
    enforce_patient_binding(context, operation="view", patient_id=patient_id)
    result = service.list_patient_bookings(
        provider_id=provider.id,
        patient_id=patient_id,
        include_cancelled=include_cancelled,
        limit=limit,
    )
    allowed = allowed_branches(context)
    if allowed is not None:     # a branch-restricted staff member only sees the appointments of the granted branches
        kept = [item for item in result.appointments if item.branch_id in allowed]
        result = result.model_copy(update={"appointments": kept, "count": len(kept)})
    return result



@router.post(
    "/search-by-national-id",
    response_model=(
        AppointmentsByNationalIdResponse
    ),
)
def search_appointments_by_national_id(
    data: AppointmentSearchByNationalIdRequest,
    provider: _P_POST_API_V1_APPOINTMENTS_SEARCH_BY_NATIONAL_ID,
    context: _C_POST_API_V1_APPOINTMENTS_SEARCH_BY_NATIONAL_ID,
    service: AppointmentServiceDependency,
) -> AppointmentsByNationalIdResponse:

    enforce_patient_binding(context, operation="view", national_id=data.national_id)

    result = (
        service.search_bookings_by_national_id(
            provider_id=provider.id,
            provider_timezone=provider.timezone,
            data=data,
        )
    )
    branches = branches_of(context, service.repository.session, provider.id, [item.appointment_reference for item in result.appointments])
    if branches is not None:    # the list items carry no branch id: filter by the stored branch of each reference
        allowed = allowed_branches(context)
        kept = [item for item in result.appointments if branches.get(item.appointment_reference) in allowed]
        result = result.model_copy(update={"appointments": kept, "count": len(kept)})
    return result


@router.post(
    "/lookup",
    response_model=AppointmentLookupResponse,
)
def lookup_appointment(
    data: AppointmentLookupRequest,
    provider: _P_POST_API_V1_APPOINTMENTS_LOOKUP,
    context: _C_POST_API_V1_APPOINTMENTS_LOOKUP,
    service: AppointmentServiceDependency,
) -> AppointmentLookupResponse:

    enforce_patient_binding(context, operation="view", national_id=data.national_id)

    result = service.lookup_booking_for_patient(
        provider_id=provider.id,
        data=data,
    )
    require_result_in_scope(context, service.repository.session, result.branch_id, action="booking.view", reference=data.appointment_reference)
    return result

@router.get(
    "/lab/slots",
    response_model=LabSlotsResponse,
)
def get_lab_available_slots(
    provider: CurrentProvider,
    session: DatabaseSession,
    slot_date: date = Query(...),
    branch_id: EntityId | None = Query(None),
) -> LabSlotsResponse:

    if provider.org_type != "diagnostic_lab":
        raise HTTPException(
            status_code=422,
            detail={
                "code": "NOT_DIAGNOSTIC_LAB",
            },
        )

    now = datetime.now(
        ZoneInfo(provider.timezone)
    )

    if slot_date < now.date():
        raise HTTPException(
            status_code=422,
            detail={
                "code": "PAST_SLOT_DATE",
            },
        )

    repository = LabAvailabilityRepository(
        session
    )

    slots = repository.list_available_slots(
        provider_id=provider.id,
        slot_date=slot_date,
        now_time=now.time(),
        is_today=(slot_date == now.date()),
        branch_id=branch_id,
    )

    return LabSlotsResponse(
        provider_id=provider.id,
        slot_date=slot_date,
        slots=[
            LabAvailableSlot.model_validate(item)
            for item in slots
        ],
    )