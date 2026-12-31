from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

from app.services.booking_db_errors import database_rule_error, maps_database_rules
from app.core.idempotency import stable_caller_fields
from app.core.idempotency_exceptions import (
    IdempotencyConflictError,
    IdempotencyInProgressError,
)
from app.repositories.idempotency_repository import (
    idempotency_repository,
)
from app.repositories.lab_availability_repository import (
    LabAvailabilityRepository,
)
from app.repositories.lab_order_repository import (
    LabOrderRepository,
)
from app.schemas.appointment import AppointmentRescheduleResponse
from app.schemas.lab_booking import (
    LabBookingRequest,
    LabBookingResponse,
)
from app.services.appointment_service import (
    AppointmentService,
)


class LabBookingService:
    def __init__(
        self,
        appointment_service: AppointmentService,
    ) -> None:
        self.appointment_service = appointment_service

        self.repository = appointment_service.repository
        self.session = self.repository.session

        self.availability_repository = (
            LabAvailabilityRepository(self.session)
        )
        self.lab_order_repository = (
            LabOrderRepository(self.session)
        )

    def confirmation_details(
        self,
        *,
        provider_id: int,
        lab_slot_id: int,
        service_ids: list[int],
        language: str,
    ) -> dict:
        """L-1: the lab, branch and test names (and the catalog's preparation text) a booked time is confirmed with. Read only."""
        return self.lab_order_repository.confirmation_details(
            provider_id=provider_id,
            lab_slot_id=lab_slot_id,
            service_ids=service_ids,
            language=language,
        )

    def _place(self, *, provider_id: int, patient, lab_slot_id: int, service_ids: list[int], channel: str, notes: str | None,
               made_by: tuple[str, str | None], phone: str, reference: str | None = None, reason: str | None = None,
               reschedule_count: int = 0) -> LabBookingResponse:
        """One laboratory appointment at one time, with every check of a booking. Does not commit: the caller owns the transaction."""
        # 4. Lock and validate the lab slot.
        slot = (
            self.availability_repository
            .lock_slot_for_booking(
                provider_id=provider_id,
                lab_slot_id=lab_slot_id,
            )
        )

        if slot is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "LAB_SLOT_NOT_FOUND"},
            )

        if (
            slot["status"] != "available"
            or slot["booked_count"] >= slot["capacity"]
        ):
            raise HTTPException(
                status_code=409,
                detail={"code": "LAB_SLOT_UNAVAILABLE"},
            )

        provider_timezone = slot["provider_timezone"]
        local_now = datetime.now(
            ZoneInfo(provider_timezone)
        )

        slot_start = datetime.combine(
            slot["slot_date"],
            slot["start_time"],
            tzinfo=ZoneInfo(provider_timezone),
        )

        if slot_start <= local_now:
            raise HTTPException(
                status_code=422,
                detail={"code": "PAST_SLOT"},
            )

        # One active booking for each patient and lab time. The slot row is locked (UPDLOCK, HOLDLOCK) until this
        # transaction ends, so a second request for the same time waits here and then sees the first booking. A retry
        # with the same Idempotency-Key was already answered above.
        if self.repository.has_active_lab_appointment(
            provider_id=provider_id,
            patient_id=patient.id,
            lab_slot_id=lab_slot_id,
        ):
            raise HTTPException(
                status_code=409,
                detail={"code": "LAB_ALREADY_BOOKED",
                        "message": "This patient already has an active booking for this laboratory time."},
            )

        branch_id = int(slot["branch_id"])

        # 5. Resolve the patient's branch record.
        branch_profile = (
            self.appointment_service
            .branch_profile_service.resolve(
                provider_id=provider_id,
                branch_id=branch_id,
                patient_id=patient.id,
                year=local_now.year,
            )
        )

        # 6. Reserve capacity atomically.
        reserved = (
            self.availability_repository
            .try_reserve_capacity(
                provider_id=provider_id,
                lab_slot_id=lab_slot_id,
            )
        )

        if not reserved:
            raise HTTPException(
                status_code=409,
                detail={"code": "LAB_CAPACITY_EXHAUSTED"},
            )

        # 7. Create the appointment.
        appointment_reference = reference or self.appointment_service._generate_reference(provider_timezone)

        patient_name = (
            patient.full_name_ar
            or patient.full_name_en
        )

        appointment_id = self.repository.insert_lab_appointment(
            provider_id=provider_id,
            appointment_reference=appointment_reference,
            patient_id=patient.id,
            patient_name=patient_name,
            phone=phone,
            lab_slot_id=lab_slot_id,
            channel=channel,
            notes=notes,
            created_by_type=made_by[0],
            created_by_reference=made_by[1],
            reschedule_count=reschedule_count,
        )

        if appointment_id is None:
            raise HTTPException(
                status_code=409,
                detail={"code": "LAB_APPOINTMENT_CONFLICT"},
            )

        # 8. Create one lab order with multiple tests.
        try:
            lab_order_id = (
                self.lab_order_repository
                .create_for_appointment(
                    provider_id=provider_id,
                    appointment_id=appointment_id,
                    service_ids=service_ids,
                )
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "INVALID_LAB_SERVICES",
                    "message": str(exc),
                },
            ) from exc

        # 9. Appointment history.
        self.repository.insert_lab_status_history(
            provider_id=provider_id,
            appointment_id=appointment_id,
            lab_slot_id=lab_slot_id,
            changed_by=made_by[0],
            actor_reference=made_by[1],
            reason=reason,
        )

        # 10. The answer; the caller commits.
        return LabBookingResponse(
            appointment_id=appointment_id,
            appointment_reference=appointment_reference,
            lab_order_id=lab_order_id,
            lab_slot_id=lab_slot_id,
            service_ids=service_ids,
            patient_code=patient.patient_code,
            branch_medical_record_number=(
                branch_profile.medical_record_number
            ),
            scheduled_date=slot["slot_date"],
            start_time=slot["start_time"],
            end_time=slot["end_time"],
        )

    def move(self, *, provider_id: int, provider_timezone: str, patient, appointment: dict, new_lab_slot_id: int, reason: str | None,
             changed_by: tuple[str, str | None]) -> AppointmentRescheduleResponse:
        """A laboratory appointment moved to another time: the old one is cancelled and a new one is booked with the same tests, contact
        phone, channel and notes, in the CALLER'S transaction (AppointmentService.reschedule_booking: the patient was checked, the
        appointment row is locked). Nothing is committed here: any refusal below rolls everything back, so the old appointment stays.

        The history of both appointments names the other one. The place in each lab slot is counted by the database trigger."""
        if appointment.get("lab_slot_id") is None:
            raise HTTPException(status_code=409, detail={"code": "LAB_APPOINTMENT_INCONSISTENT", "message": "The lab appointment has no lab slot; it was not moved."})
        appointment_id, old_slot_id = int(appointment["id"]), int(appointment["lab_slot_id"])
        if new_lab_slot_id == old_slot_id:
            raise HTTPException(status_code=422, detail={"code": "SAME_SLOT", "message": "The new slot must be different from the current slot."})

        # Both slots, always in the same order: two opposite moves wait for each other instead of deadlocking.
        for slot_id in sorted((old_slot_id, new_lab_slot_id)):
            self.availability_repository.lock_slot_for_booking(provider_id=provider_id, lab_slot_id=slot_id)

        service_ids = self.lab_order_repository.service_ids_of(provider_id=provider_id, appointment_id=appointment_id)
        old_reference = appointment["appointment_reference"]
        new_reference = self.appointment_service._generate_reference(provider_timezone)
        why = f"Moved to {new_reference}." + (f" {reason.strip()}" if reason and reason.strip() else "")

        # 1. The old appointment, its order and tests. An order the laboratory already works on is never cancelled.
        if not self.repository.mark_appointment_cancelled(provider_id=provider_id, appointment_id=appointment_id, reason=why[:500]):
            raise HTTPException(status_code=409, detail={"code": "RESCHEDULE_CONFLICT", "message": "The appointment changed while it was being moved."})
        if not service_ids or not self.repository.mark_lab_order_cancelled(provider_id=provider_id, appointment_id=appointment_id):
            raise HTTPException(status_code=409, detail={"code": "LAB_ORDER_INCONSISTENT",
                                                         "message": "The appointment was not moved because its lab order cannot be changed any more."})
        self.repository.insert_lab_cancellation_history(
            provider_id=provider_id, appointment_id=appointment_id, lab_slot_id=old_slot_id, previous_status=str(appointment["status"]),
            changed_by=changed_by[0], actor_reference=changed_by[1], reason=why[:500])

        # 2. The new one, with every check of a new booking.
        count = int(appointment.get("reschedule_count") or 0) + 1
        placed = self._place(
            provider_id=provider_id, patient=patient, lab_slot_id=new_lab_slot_id, service_ids=service_ids, channel=appointment["channel"],
            notes=appointment.get("notes"), made_by=changed_by, phone=appointment["phone"], reference=new_reference,
            reason=f"Moved from {old_reference}.", reschedule_count=count)

        # 3. Both rows as the database now has them.
        old = self.repository.get_lab_cancellation_result(provider_id=provider_id, appointment_id=appointment_id)
        new = self.repository.get_lab_cancellation_result(provider_id=provider_id, appointment_id=placed.appointment_id)
        if old is None or new is None or old["status"] != "cancelled" or new["status"] != "confirmed":
            raise RuntimeError("The lab appointment was moved but could not be read back.")
        return AppointmentRescheduleResponse(
            appointment_reference=placed.appointment_reference, previous_appointment_reference=old_reference,
            previous_status=str(appointment["status"]), status="confirmed", old_slot_id=old_slot_id, new_slot_id=new_lab_slot_id, doctor_id=None,
            branch_id=new["branch_id"], service_id=None, scheduled_date=placed.scheduled_date, start_time=placed.start_time, end_time=placed.end_time,
            old_slot_status=old["slot_status"], new_slot_status=new["slot_status"], reschedule_count=count, updated_at=old["cancelled_at"])

    @maps_database_rules
    def create_booking(
        self,
        *,
        provider_id: int,
        data: LabBookingRequest,
        idempotency_key: str | None = None,
    ) -> LabBookingResponse:
        session = self.session

        try:
            # 1. Validate requested tests.
            if len(data.service_ids) != len(
                set(data.service_ids)
            ):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "DUPLICATE_LAB_TESTS",
                        "message": (
                            "Duplicate lab tests are not allowed."
                        ),
                    },
                )

            # 2. Reuse existing patient identity validation.
            patient = (
                self.appointment_service
                ._resolve_patient_by_national_id(
                    provider_id=provider_id,
                    national_id=data.national_id,
                )
            )

            # 3. Idempotency — before locking the slot.
            idempotency_record = None

            if idempotency_key:
                payload = data.model_dump(
                    mode="json",
                    exclude={"national_id"},
                )
                payload["patient_id"] = str(patient.id)
                payload["service_ids"] = sorted(
                    str(item) for item in data.service_ids
                )
                stable_caller_fields(
                    payload,
                    type_field="created_by_type",
                    reference_field="created_by_reference",
                )

                try:
                    idem = (
                        self.appointment_service
                        .idempotency_service.begin(
                            session,
                            tenant_id=str(provider_id),
                            operation="create_lab_booking",
                            idempotency_key=idempotency_key,
                            payload=payload,
                        )
                    )
                except IdempotencyConflictError as exc:
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "IDEMPOTENCY_CONFLICT"},
                    ) from exc
                except IdempotencyInProgressError as exc:
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "IDEMPOTENCY_IN_PROGRESS"},
                    ) from exc
                except RuntimeError as exc:
                    raise HTTPException(
                        status_code=503,
                        detail={"code": "IDEMPOTENCY_UNAVAILABLE"},
                    ) from exc

                if idem.is_replay:
                    response = LabBookingResponse.model_validate(
                        idem.cached_response
                    )
                    session.rollback()
                    return response

                idempotency_record = idem.record

            # 4 to 10. The time, its place, the appointment, its order and history (shared with ``move``).
            response = self._place(
                provider_id=provider_id, patient=patient, lab_slot_id=data.lab_slot_id, service_ids=data.service_ids, channel=data.channel,
                notes=data.notes, made_by=(data.created_by_type, data.created_by_reference), phone=patient.phone)

            if idempotency_record is not None:
                idempotency_repository.mark_completed(
                    idempotency_record,
                    response=response.model_dump(mode="json"),
                )

            # 11. One atomic commit.
            session.commit()
            return response

        except HTTPException:
            session.rollback()
            raise

        except IntegrityError as exc:
            session.rollback()
            mapped = database_rule_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "LAB_BOOKING_CONFLICT"},
            ) from exc

        except Exception:
            session.rollback()
            raise
