"""Phone-based booking for the AI services (F2 redesign): new booking, list, cancel and reschedule, REUSING the existing patient service and
booking core. This module only decides WHO may do WHAT; it adds no booking logic.

  * confirm : the caller proved control of the phone in the request. The national ID typed with it is a claim: it is used exactly as the
    staff booking flow uses it (find or create the patient record, never changed if it exists) but it authorizes nothing and nothing about
    the stored patient is returned. The appointment's own contact phone is the VERIFIED phone, so who may manage it later is decided by
    this phone, not by a national ID that anybody could type.
  * p45: an EXISTING record is used only when its own stored phone is the verified phone; any other case gets ONE refusal (the route then
    revokes the credential), never "new patient". ``profile`` returns the reusable name and language under the same rule, tenant-scoped.
  * list / cancel / reschedule : only appointments whose own phone is the verified phone (upcoming, active). Any other reference is "not
    found". The booking core is called with the appointment's own patient, found through the appointment, so no national ID ever comes from
    the caller.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.core.patient_identity import PatientIdentityProtector
from app.repositories.phone_appointment_repository import PhoneAppointmentRepository
from app.schemas.appointment import (
    AppointmentCancelRequest,
    AppointmentCreateRequest,
    AppointmentRescheduleRequest,
)
from app.schemas.lab_booking import LabBookingRequest
from app.schemas.patient_bookings import (
    BookingConfirmRequest,
    BookingConfirmResponse,
    LabBookingConfirmRequest,
    LabBookingConfirmResponse,
    LabTestConfirmed,
    MyBooking,
    MyBookingsResponse,
    VerifiedProfileResponse,
)


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail={"code": "APPOINTMENT_NOT_FOUND", "message": "The appointment was not found."})


class PatientBookingService:
    def __init__(self, *, patients, appointments, phones: PhoneAppointmentRepository, identity: PatientIdentityProtector) -> None:
        self.patients = patients            # PatientService
        self.appointments = appointments    # AppointmentService (the shared booking core)
        self.phones = phones
        self.identity = identity

    @staticmethod
    def _today(timezone: str):
        return datetime.now(ZoneInfo(timezone)).date()

    # ------------------------------------------------------------------------------------------------------------------ new booking
    def confirm(self, *, provider_id: int, provider_timezone: str, phone: str, data: BookingConfirmRequest, origin: tuple[str, str],
                idempotency_key: str | None) -> BookingConfirmResponse:
        # p45: an existing record of this national ID is used ONLY if its own stored phone is the verified phone (else the one refusal,
        # before the booking core is asked anything); a new national ID is registered with the verified phone, exactly as before.
        self.patients.resolve_for_booking(
            provider_id=provider_id, provider_timezone=provider_timezone, national_id=data.national_id, patient_name=data.patient_name, phone=phone,
            preferred_language=data.preferred_language, channel=data.channel, verified_phone_only=True)
        created = self.appointments.create_confirmed_booking(
            provider_id=provider_id, provider_timezone=provider_timezone, idempotency_key=idempotency_key, contact_phone=phone,
            data=AppointmentCreateRequest(national_id=data.national_id, slot_id=data.slot_id, service_id=data.service_id, channel=data.channel,
                                          notes=data.notes, created_by_type=origin[0], created_by_reference=origin[1]))
        return BookingConfirmResponse(
            appointment_reference=created.appointment_reference, doctor_name=created.doctor_name, service_name=created.service_name,
            specialty_name=created.specialty_name, branch_name=created.branch_name, scheduled_date=created.scheduled_date,
            start_time=created.start_time, end_time=created.end_time, channel=created.channel, status=created.status, notes=created.notes,
            confirmed_at=created.confirmed_at)

    # ------------------------------------------------------------------------------------------------------------- L-1: a lab booking
    def confirm_lab(self, *, lab, provider_id: int, provider_timezone: str, phone: str, data: LabBookingConfirmRequest,
                    origin: tuple[str, str], idempotency_key: str | None) -> LabBookingConfirmResponse:
        """ONE lab time with its tests, under the SAME rules as ``confirm``: the p45 identity rule first (an existing national ID only with
        its own stored phone; a new one registered with the verified phone), then the UNCHANGED lab booking core (``lab``:
        LabBookingService: the slot locked and re-checked, a VERIFIED active lab, capacity reserved atomically, the tests checked against
        this lab's active diagnostic catalog, idempotency, one commit). Who made it comes from the credential. Nothing stored about the
        patient is returned."""
        self.patients.resolve_for_booking(
            provider_id=provider_id, provider_timezone=provider_timezone, national_id=data.national_id, patient_name=data.patient_name, phone=phone,
            preferred_language=data.preferred_language, channel=data.channel, verified_phone_only=True)
        created = lab.create_booking(
            provider_id=provider_id, idempotency_key=idempotency_key,
            data=LabBookingRequest(national_id=data.national_id, lab_slot_id=data.lab_slot_id, service_ids=data.service_ids, channel=data.channel,
                                   notes=data.notes, created_by_type=origin[0], created_by_reference=origin[1]))
        details = lab.confirmation_details(provider_id=provider_id, lab_slot_id=created.lab_slot_id, service_ids=list(created.service_ids),
                                           language=data.preferred_language)
        return LabBookingConfirmResponse(
            appointment_reference=created.appointment_reference, lab_name=details["lab_name"], branch_name=details["branch_name"],
            tests=[LabTestConfirmed(**test) for test in details["tests"]], scheduled_date=created.scheduled_date, start_time=created.start_time,
            end_time=created.end_time, channel=data.channel, status=created.status)

    def profile(self, *, provider_id: int, phone: str, national_id: str) -> VerifiedProfileResponse:
        """p45: the display name and preferred language a phone-verified caller may reuse (see PatientService.verified_profile)."""
        found = self.patients.verified_profile(provider_id=provider_id, national_id=national_id, phone=phone)
        if found is None:
            return VerifiedProfileResponse(match=False)
        return VerifiedProfileResponse(match=True, display_name=found[0], preferred_language=found[1])

    # ------------------------------------------------------------------------------------------------------------------ manage
    def list(self, *, provider_id: int, provider_timezone: str, phone: str, language: str, limit: int) -> MyBookingsResponse:
        rows = self.phones.list_for_phone(provider_id=provider_id, phone=phone, from_date=self._today(provider_timezone), limit=limit)
        pick = (lambda row, key: row.get(f"{key}_en") or row.get(f"{key}_ar")) if language == "en" else (lambda row, key: row.get(f"{key}_ar") or row.get(f"{key}_en"))
        items = [MyBooking(appointment_reference=row["appointment_reference"], slot_id=row.get("slot_id"), doctor_id=row.get("doctor_id"),
                           service_id=row.get("service_id"), scheduled_date=row["scheduled_date"], start_time=row["start_time"],
                           end_time=row["end_time"], status=row["status"], doctor_name=pick(row, "doctor_name"), service_name=pick(row, "service_name"),
                           branch_name=pick(row, "branch_name"), branch_id=row.get("branch_id"),
                           appointment_kind=row.get("appointment_kind"), lab_slot_id=row.get("lab_slot_id"), lab_name=pick(row, "lab_name"),
                           test_names=[name for name in ((en or ar) if language == "en" else (ar or en) for ar, en in row.get("tests", []))
                                       if name])
                 for row in rows]
        return MyBookingsResponse(count=len(items), appointments=items)

    def _own_appointment(self, *, provider_id: int, provider_timezone: str, phone: str, reference: str,
                         include_cancelled: bool = False) -> tuple[str, str]:
        """(normalized reference, the appointment patient's national ID) for an appointment tied to this phone; else 404. The national ID
        is read server side from the appointment's own patient and goes only to the booking core, never back to the caller."""
        reference = reference.strip().upper()
        row = self.phones.get_for_phone(provider_id=provider_id, reference=reference, phone=phone, from_date=self._today(provider_timezone),
                                        include_cancelled=include_cancelled)
        if row is None or row.get("patient_id") is None:
            raise _not_found()
        encrypted = self.phones.encrypted_national_id(row["patient_id"])
        if encrypted is None:
            raise _not_found()
        try:
            return reference, self.identity.decrypt_national_id(encrypted)
        except ValueError:
            raise _not_found() from None

    def cancel(self, *, provider_id: int, provider_timezone: str, phone: str, reference: str, reason: str | None, origin: tuple[str, str],
               idempotency_key: str | None):
        # p109 (live 17:1x, Case A): a cancellation sent AGAIN with its Idempotency-Key (a retry after a lost answer) must reach the
        # booking core, which replays its stored answer (or refuses a different request as already cancelled); it was "not found"
        # because only active appointments were looked up. Without a key nothing changes; nothing can be cancelled twice either way.
        reference, national_id = self._own_appointment(provider_id=provider_id, provider_timezone=provider_timezone, phone=phone, reference=reference,
                                                       include_cancelled=bool(idempotency_key))
        return self.appointments.cancel_booking(
            provider_id=provider_id, appointment_reference=reference, idempotency_key=idempotency_key,
            data=AppointmentCancelRequest(national_id=national_id, reason=reason, changed_by=origin[0], actor_reference=origin[1]))

    def reschedule(self, *, provider_id: int, provider_timezone: str, phone: str, reference: str, new_slot_id: int, reason: str | None,
                   origin: tuple[str, str], idempotency_key: str | None):
        # A laboratory appointment that was moved is a cancelled one (it was booked again): the same request sent again after a lost answer
        # must still reach the core, which replays its stored answer. A cancelled doctor's appointment stays "not found".
        again = bool(idempotency_key) and self.phones.is_laboratory(provider_id=provider_id, reference=reference.strip().upper())
        reference, national_id = self._own_appointment(provider_id=provider_id, provider_timezone=provider_timezone, phone=phone, reference=reference,
                                                       include_cancelled=again)
        return self.appointments.reschedule_booking(
            provider_id=provider_id, provider_timezone=provider_timezone, appointment_reference=reference, idempotency_key=idempotency_key,
            data=AppointmentRescheduleRequest(national_id=national_id, new_slot_id=new_slot_id, reason=reason, changed_by=origin[0], actor_reference=origin[1]))
