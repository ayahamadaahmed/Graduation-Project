"""Phone-based booking routes for the AI services (AI Chat and AI Call Center): the ONLY booking routes a service can use (F2 redesign).

Every route needs a verified-PHONE credential (a code that was typed after being sent to a phone) PLUS the service token. A national ID
never opens anything here:
  * ``/confirm``  : books ONE appointment; the credential must be for the phone in the request and allow ``book``;
  * ``/lab/confirm`` (L-1): books ONE lab time with its tests, under exactly the rules of ``/confirm`` (the same credential, binding, p45
    refusal and revocation) through the existing lab booking core; the answer has names only;
  * ``/profile`` (p45): the reusable display name and preferred language, ONLY for the national ID's own active record whose stored phone is
    the verified phone and which has an active profile at this provider; the same shape for every other case. A refused ``/confirm`` revokes
    the credential;
  * ``/list``, ``/{reference}/cancel``, ``/{reference}/reschedule`` : the credential must be for the phone in the request and allow
    ``view``/``cancel``/``reschedule``; only appointments whose own phone is that phone are visible or changeable (the rest is "not found").
The booking core, the patient service and the audit history (changed by ``ai_agent``, with the service and the challenge id) are the same as for
staff. No response contains a stored patient name, code, medical record number or national ID.
"""
import logging
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, status

from app.api import dependencies as deps
from app.api.dependencies import DatabaseSession
from app.api.patient_binding import booking_origin, require_operation, verified_phone
from app.api.trust import ProtectedContext, ProtectedProvider
from app.repositories.phone_appointment_repository import PhoneAppointmentRepository
from app.schemas.appointment import AppointmentCancelResponse, AppointmentRescheduleResponse
from app.schemas.patient_bookings import (
    BookingConfirmRequest,
    BookingConfirmResponse,
    LabBookingConfirmRequest,
    LabBookingConfirmResponse,
    MyBookingsRequest,
    MyBookingsResponse,
    PhoneCancelRequest,
    PhoneRescheduleRequest,
    VerifiedProfileRequest,
    VerifiedProfileResponse,
)
from app.services.patient_booking_service import PatientBookingService

IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=8, max_length=128)]

_API = "/api/v1/patient-bookings"
_CONFIRM, _LIST = ("POST", _API + "/confirm"), ("POST", _API + "/list")
_CANCEL, _RESCHEDULE = ("POST", _API + "/{appointment_reference}/cancel"), ("POST", _API + "/{appointment_reference}/reschedule")
_PROFILE = ("POST", _API + "/profile")
_LAB_CONFIRM = ("POST", _API + "/lab/confirm")
_P_LAB_CONFIRM, _C_LAB_CONFIRM = ProtectedProvider(*_LAB_CONFIRM), ProtectedContext(*_LAB_CONFIRM)
_P_CONFIRM, _C_CONFIRM = ProtectedProvider(*_CONFIRM), ProtectedContext(*_CONFIRM)
_P_LIST, _C_LIST = ProtectedProvider(*_LIST), ProtectedContext(*_LIST)
_P_CANCEL, _C_CANCEL = ProtectedProvider(*_CANCEL), ProtectedContext(*_CANCEL)
_P_RESCHEDULE, _C_RESCHEDULE = ProtectedProvider(*_RESCHEDULE), ProtectedContext(*_RESCHEDULE)
_P_PROFILE, _C_PROFILE = ProtectedProvider(*_PROFILE), ProtectedContext(*_PROFILE)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/patient-bookings", tags=["patient bookings (phone credential)"])


def _service(session) -> PatientBookingService:
    return PatientBookingService(
        patients=deps.get_patient_service(session), appointments=deps.get_appointment_service(session), phones=PhoneAppointmentRepository(session),
        identity=deps.get_patient_identity_protector())


def _lab_core(session):
    """L-1: the EXISTING lab booking core (LabBookingService) on this request's session."""
    from app.services.lab_booking_service import LabBookingService

    return LabBookingService(appointment_service=deps.get_appointment_service(session))


def _origin(context) -> tuple[str, str]:
    origin = booking_origin(context)
    assert origin is not None          # a phone credential always names its service (require_operation ran first)
    return origin


@router.post("/confirm", response_model=BookingConfirmResponse, status_code=status.HTTP_201_CREATED)
def confirm_booking(data: BookingConfirmRequest, provider: _P_CONFIRM, context: _C_CONFIRM, session: DatabaseSession,
                    verification: deps.PatientVerificationFactoryDependency, idempotency_key: IdempotencyKey = None) -> BookingConfirmResponse:
    require_operation(context, "book")
    phone = verified_phone(context, data.phone)
    try:
        return _service(session).confirm(provider_id=provider.id, provider_timezone=provider.timezone, phone=phone, data=data,
                                         origin=_origin(context), idempotency_key=idempotency_key)
    except HTTPException as exc:
        if _is_identity_refusal(exc):
            # p45: one refused national ID per code: the credential is revoked, so it cannot be used to try other national IDs
            verification().revoke(provider_id=provider.id, service_name=context.service.service, challenge_id=context.patient.challenge_id)
            logger.info("patient_booking event=identity_refused challenge=%s provider=%s", context.patient.challenge_id, provider.id)
        raise


@router.post("/lab/confirm", response_model=LabBookingConfirmResponse, status_code=status.HTTP_201_CREATED)
def confirm_lab_booking(data: LabBookingConfirmRequest, provider: _P_LAB_CONFIRM, context: _C_LAB_CONFIRM, session: DatabaseSession,
                        verification: deps.PatientVerificationFactoryDependency,
                        idempotency_key: IdempotencyKey = None) -> LabBookingConfirmResponse:
    """L-1: ONE lab time with its tests, for a BOOK credential of THIS phone; the same p45 refusal and revocation as /confirm."""
    require_operation(context, "book")
    phone = verified_phone(context, data.phone)
    try:
        return _service(session).confirm_lab(lab=_lab_core(session), provider_id=provider.id, provider_timezone=provider.timezone, phone=phone,
                                             data=data, origin=_origin(context), idempotency_key=idempotency_key)
    except HTTPException as exc:
        if _is_identity_refusal(exc):
            verification().revoke(provider_id=provider.id, service_name=context.service.service, challenge_id=context.patient.challenge_id)
            logger.info("patient_booking event=identity_refused kind=lab challenge=%s provider=%s", context.patient.challenge_id, provider.id)
        raise


@router.post("/profile", response_model=VerifiedProfileResponse)
def verified_profile(data: VerifiedProfileRequest, provider: _P_PROFILE, context: _C_PROFILE, session: DatabaseSession) -> VerifiedProfileResponse:
    """p45: the display name and preferred language the caller may reuse, for a BOOK credential of THIS phone; the same shape for every case."""
    require_operation(context, "book")
    phone = verified_phone(context, data.phone)
    result = _service(session).profile(provider_id=provider.id, phone=phone, national_id=data.national_id)
    logger.info("patient_booking event=profile challenge=%s provider=%s match=%s", context.patient.challenge_id, provider.id, result.match)
    return result


def _is_identity_refusal(exc: HTTPException) -> bool:
    return exc.status_code == 409 and isinstance(exc.detail, dict) and exc.detail.get("code") == "IDENTITY_VERIFICATION_REQUIRED"


@router.post("/list", response_model=MyBookingsResponse)
def list_my_bookings(data: MyBookingsRequest, provider: _P_LIST, context: _C_LIST, session: DatabaseSession) -> MyBookingsResponse:
    require_operation(context, "view")
    phone = verified_phone(context, data.phone)
    return _service(session).list(provider_id=provider.id, provider_timezone=provider.timezone, phone=phone, language=data.language, limit=data.limit)


@router.post("/{appointment_reference}/cancel", response_model=AppointmentCancelResponse)
def cancel_my_booking(appointment_reference: str, data: PhoneCancelRequest, provider: _P_CANCEL, context: _C_CANCEL, session: DatabaseSession,
                      idempotency_key: IdempotencyKey = None) -> AppointmentCancelResponse:
    require_operation(context, "cancel")
    phone = verified_phone(context, data.phone)
    return _service(session).cancel(provider_id=provider.id, provider_timezone=provider.timezone, phone=phone, reference=appointment_reference,
                                    reason=data.reason, origin=_origin(context), idempotency_key=idempotency_key)


@router.post("/{appointment_reference}/reschedule", response_model=AppointmentRescheduleResponse)
def reschedule_my_booking(appointment_reference: str, data: PhoneRescheduleRequest, provider: _P_RESCHEDULE, context: _C_RESCHEDULE,
                          session: DatabaseSession, idempotency_key: IdempotencyKey = None) -> AppointmentRescheduleResponse:
    require_operation(context, "reschedule")
    phone = verified_phone(context, data.phone)
    return _service(session).reschedule(provider_id=provider.id, provider_timezone=provider.timezone, phone=phone, reference=appointment_reference,
                                        new_slot_id=data.new_slot_id, reason=data.reason, origin=_origin(context), idempotency_key=idempotency_key)
