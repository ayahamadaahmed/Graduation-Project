from datetime import date, time
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.repositories.slot_rules_repository import SlotRulesRepository


class AppointmentRepository:
    def __init__(
        self,
        session: Session,
    ) -> None:
        self.session = session

    def get_patient_for_provider(
        self,
        *,
        provider_id: int,
        patient_id: int,
    ) -> dict[str, Any] | None:
        statement = text(
            """
            SELECT
                patient.id,
                patient.patient_code,
                patient.full_name_ar,
                patient.full_name_en,
                patient.phone,
                patient.is_active,
                profile.id AS provider_profile_id,
                profile.is_active AS profile_is_active
            FROM accounts.patients AS patient

            INNER JOIN booking_ai.patient_provider_profiles AS profile
                ON profile.patient_id = patient.id
                AND profile.provider_id = :provider_id

            WHERE
                patient.id = :patient_id
                AND patient.is_active = 1
                AND profile.is_active = 1;
            """
        )

        row = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "patient_id": patient_id,
            },
        ).mappings().first()

        return dict(row) if row else None

    def lock_slot(
        self,
        *,
        provider_id: int,
        slot_id: int,
    ) -> dict[str, Any] | None:
        statement = text(
            """
            SELECT
                slot.id,
                slot.provider_id,
                slot.doctor_id,
                slot.branch_id,
                slot.slot_date,
                slot.start_time,
                slot.end_time,
                slot.status,
                slot.consultation_mode
            FROM booking_ai.doctor_availability_slots AS slot
                WITH (
                    UPDLOCK,
                    HOLDLOCK,
                    ROWLOCK
                )
            WHERE
                slot.id = :slot_id
                AND slot.provider_id = :provider_id;
            """
        )

        row = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "slot_id": slot_id,
            },
        ).mappings().first()

        return dict(row) if row else None

    def doctor_branch_is_valid(
        self,
        *,
        provider_id: int,
        doctor_id: int,
        branch_id: int,
    ) -> bool:
        statement = text(
            """
            SELECT TOP 1
                doctor_branch.id
            FROM booking_ai.doctor_branches AS doctor_branch

            INNER JOIN booking_ai.doctors AS doctor
                ON doctor.id = doctor_branch.doctor_id
                AND doctor.provider_id = :provider_id
                AND doctor.is_active = 1

            INNER JOIN booking_ai.branches AS branch
                ON branch.id = doctor_branch.branch_id
                AND branch.provider_id = :provider_id
                AND branch.is_active = 1

            WHERE
                doctor_branch.provider_id = :provider_id
                AND doctor_branch.doctor_id = :doctor_id
                AND doctor_branch.branch_id = :branch_id
                AND doctor_branch.is_active = 1;
            """
        )

        row = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "doctor_id": doctor_id,
                "branch_id": branch_id,
            },
        ).first()

        return row is not None

    def doctor_service_is_valid(
        self,
        *,
        provider_id: int,
        doctor_id: int,
        service_id: int,
    ) -> bool:
        statement = text(
            """
            SELECT TOP 1
                doctor_service.id
            FROM booking_ai.doctor_services AS doctor_service

            INNER JOIN booking_ai.services AS service
                ON service.id = doctor_service.service_id
                AND service.provider_id = :provider_id
                AND service.is_active = 1

            INNER JOIN booking_ai.doctors AS doctor
                ON doctor.id = doctor_service.doctor_id
                AND doctor.provider_id = :provider_id
                AND doctor.is_active = 1

            WHERE
                doctor_service.provider_id = :provider_id
                AND doctor_service.doctor_id = :doctor_id
                AND doctor_service.service_id = :service_id
                AND doctor_service.is_active = 1;
            """
        )

        row = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "doctor_id": doctor_id,
                "service_id": service_id,
            },
        ).first()

        return row is not None

    def doctor_service_terms(
        self,
        *,
        provider_id: int,
        doctor_id: int,
        service_id: int,
    ) -> dict[str, Any] | None:
        """RB-4: the service type and its duration (a per-doctor duration is not stored by the database: deferred)."""
        row = self.session.execute(
            text(
                """
                SELECT service.service_type,
                       service.duration_minutes AS minutes
                FROM booking_ai.doctor_services AS doctor_service
                INNER JOIN booking_ai.services AS service
                    ON service.id = doctor_service.service_id AND service.provider_id = :provider_id
                WHERE doctor_service.provider_id = :provider_id
                  AND doctor_service.doctor_id = :doctor_id
                  AND doctor_service.service_id = :service_id
                  AND doctor_service.is_active = 1;
                """
            ),
            {"provider_id": provider_id, "doctor_id": doctor_id, "service_id": service_id},
        ).mappings().first()
        return dict(row) if row is not None else None

    def _new_appointment_id(self, provider_id: int, appointment_reference: str) -> int:
        """The number the database gave the row just inserted (the reference is unique inside the provider)."""
        return int(self.session.execute(
            text("SELECT appointment_id FROM booking_ai.appointments "
                 "WHERE provider_id = :provider_id AND appointment_reference = :appointment_reference"),
            {"provider_id": provider_id, "appointment_reference": appointment_reference},
        ).scalar_one())

    def insert_appointment(
        self,
        *,
        consultation_mode: str,
        provider_id: int,
        appointment_reference: str,
        patient_id: int,
        patient_name: str,
        phone: str,
        slot_id: int,
        doctor_id: int,
        branch_id: int,
        service_id: int,
        scheduled_date: Any,
        start_time: Any,
        end_time: Any,
        channel: str,
        notes: str | None,
        created_by_type: str,
        created_by_reference: str | None,
    ) -> int:
        statement = text(
            """
            INSERT INTO booking_ai.appointments (
                provider_id,
                appointment_reference,

                patient_id,
                patient_name,
                phone,

                slot_id,
                doctor_id,
                branch_id,
                service_id,

                scheduled_date,
                start_time,
                end_time,

                channel,
                status,
                notes,

                cancellation_reason,
                confirmed_at,
                cancelled_at,

                created_at,
                updated_at,

                created_by_type,
                created_by_reference,
                reschedule_count,
                appointment_kind,
                consultation_mode
            )
            VALUES (
                :provider_id,
                :appointment_reference,

                :patient_id,
                :patient_name,
                :phone,

                :slot_id,
                :doctor_id,
                :branch_id,
                :service_id,

                :scheduled_date,
                :start_time,
                :end_time,

                :channel,
                'confirmed',
                :notes,

                NULL,
                SYSUTCDATETIME(),
                NULL,

                SYSUTCDATETIME(),
                SYSUTCDATETIME(),

                :created_by_type,
                :created_by_reference,
                0,
                'consultation',
                :consultation_mode
            );
            """
        )

        self.session.execute(
            statement,
            {
                "consultation_mode": consultation_mode,
                "provider_id": provider_id,
                "appointment_reference": (
                    appointment_reference
                ),
                "patient_id": patient_id,
                "patient_name": patient_name,
                "phone": phone,
                "slot_id": slot_id,
                "doctor_id": doctor_id,
                "branch_id": branch_id,
                "service_id": service_id,
                "scheduled_date": scheduled_date,
                "start_time": start_time,
                "end_time": end_time,
                "channel": channel,
                "notes": notes,
                "created_by_type": created_by_type,
                "created_by_reference": (
                    created_by_reference
                ),
            }
        )
        return self._new_appointment_id(provider_id, appointment_reference)

    def hold_patient(self, *, provider_id: int, patient_id: int, timeout_ms: int = 10000) -> bool:
        """One doctor booking or move at a time for this patient at this provider, until commit or rollback. False: not obtained."""
        return self.session.execute(
            text("""
                DECLARE @result INT;
                EXEC @result = sys.sp_getapplock @Resource = :resource, @LockMode = 'Exclusive', @LockOwner = 'Transaction',
                     @LockTimeout = :timeout_ms;
                SELECT @result;
            """),
            {"resource": f"medmind:patient-doctor-time:{provider_id}:{patient_id}", "timeout_ms": timeout_ms},
        ).scalar_one() >= 0

    def patient_is_free(
        self,
        *,
        provider_id: int,
        patient_id: int,
        slot_date: Any,
        start_time: Any,
        end_time: Any,
        except_appointment_id: int | None = None,
    ) -> bool:
        """Read only: does no other pending or confirmed DOCTOR appointment of this patient at this provider overlap the time?
        An appointment that ends when the new one starts does not overlap. Laboratory appointments are not counted."""
        return self.session.execute(
            text("""
                SELECT appointment_id
                FROM booking_ai.appointments
                WHERE provider_id = :provider_id
                  AND patient_id = :patient_id
                  AND scheduled_date = :slot_date
                  AND appointment_kind <> 'lab_test'
                  AND status IN ('pending', 'confirmed')
                  AND start_time < :end_time
                  AND end_time > :start_time
                  AND appointment_id <> :except_appointment_id
            """),
            {"provider_id": provider_id, "patient_id": patient_id, "slot_date": slot_date, "start_time": start_time, "end_time": end_time,
             "except_appointment_id": except_appointment_id or 0},
        ).first() is None

    def has_active_lab_appointment(
        self,
        *,
        provider_id: int,
        patient_id: int,
        lab_slot_id: int,
    ) -> bool:
        """Read only: does this patient hold a pending or confirmed booking on this lab time? A cancelled one does not count."""
        return self.session.execute(
            text("""
                SELECT appointment_id
                FROM booking_ai.appointments
                WHERE provider_id = :provider_id
                  AND patient_id = :patient_id
                  AND lab_slot_id = :lab_slot_id
                  AND appointment_kind = 'lab_test'
                  AND status IN ('pending', 'confirmed')
            """),
            {"provider_id": provider_id, "patient_id": patient_id, "lab_slot_id": lab_slot_id},
        ).first() is not None

    def insert_lab_appointment(
        self,
        *,
        provider_id: int,
        appointment_reference: str,
        patient_id: int,
        patient_name: str,
        phone: str,
        lab_slot_id: int,
        channel: str,
        notes: str | None,
        created_by_type: str,
        created_by_reference: str | None,
        reschedule_count: int = 0,
    ) -> int | None:
        """
        Insert a physical laboratory appointment.

        The branch and schedule are derived from the
        trusted lab slot, not client-provided values.

        Does not commit. The service owns the transaction.
        """

        statement = text("""
            INSERT INTO booking_ai.appointments (
                provider_id,
                appointment_reference,
                patient_id,
                patient_name,
                phone,
                slot_id,
                doctor_id,
                lab_slot_id,
                branch_id,
                service_id,
                scheduled_date,
                start_time,
                end_time,
                channel,
                status,
                notes,
                cancellation_reason,
                confirmed_at,
                cancelled_at,
                created_at,
                updated_at,
                created_by_type,
                created_by_reference,
                reschedule_count,
                appointment_kind,
                consultation_mode
            )
            SELECT
                :provider_id,
                :appointment_reference,
                :patient_id,
                :patient_name,
                :phone,
                NULL,
                NULL,
                slot.id,
                slot.branch_id,
                NULL,
                slot.slot_date,
                slot.start_time,
                slot.end_time,
                :channel,
                'confirmed',
                :notes,
                NULL,
                TODATETIMEOFFSET(
                    SYSUTCDATETIME(), '+00:00'
                ),
                NULL,
                TODATETIMEOFFSET(
                    SYSUTCDATETIME(), '+00:00'
                ),
                TODATETIMEOFFSET(
                    SYSUTCDATETIME(), '+00:00'
                ),
                :created_by_type,
                :created_by_reference,
                :reschedule_count,
                'lab_test',
                'in_person'
            FROM booking_ai.lab_availability_slots AS slot

            INNER JOIN booking_ai.providers AS provider
                ON provider.id = slot.provider_id

            INNER JOIN booking_ai.branches AS branch
                ON branch.id = slot.branch_id
                AND branch.provider_id = slot.provider_id

            WHERE slot.id = :lab_slot_id
            AND slot.provider_id = :provider_id
            AND slot.status = 'available'
            AND provider.org_type = 'diagnostic_lab'
            AND provider.is_active = 1
            AND branch.is_active = 1;
        """)

        result = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_reference": appointment_reference,
                "patient_id": patient_id,
                "patient_name": patient_name,
                "phone": phone,
                "lab_slot_id": lab_slot_id,
                "channel": channel,
                "notes": notes,
                "created_by_type": created_by_type,
                "created_by_reference": (
                    created_by_reference
                ),
                "reschedule_count": reschedule_count,
            },
        )

        if result.rowcount != 1:
            return None
        return self._new_appointment_id(provider_id, appointment_reference)

    def mark_slot_booked(
        self,
        *,
        provider_id: int,
        slot_id: int,
    ) -> bool:
        statement = text(
            """
            UPDATE booking_ai.doctor_availability_slots
            SET
                status = 'booked',
                hold_expires_at = NULL,
                hold_reference = NULL,
                updated_at = SYSUTCDATETIME()
            WHERE
                id = :slot_id
                AND provider_id = :provider_id
                AND status = 'available';
            """
        )

        result = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "slot_id": slot_id,
            },
        )

        return result.rowcount == 1

    def insert_status_history(
        self,
        *,
        provider_id: int,
        appointment_id: int,
        slot_id: int,
        changed_by: str,
        actor_reference: str | None,
    ) -> None:
        statement = text(
            """
            INSERT INTO booking_ai.appointment_status_history (
                provider_id,
                appointment_id,
                event_type,
                previous_status,
                new_status,
                old_slot_id,
                new_slot_id,
                changed_by,
                actor_reference,
                reason,
                changed_at
            )
            VALUES (
                :provider_id,
                :appointment_id,
                'created',
                NULL,
                'confirmed',
                NULL,
                :new_slot_id,
                :changed_by,
                :actor_reference,
                NULL,
                SYSUTCDATETIME()
            );
            """
        )

        self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
                "new_slot_id": slot_id,
                "changed_by": changed_by,
                "actor_reference": actor_reference,
            },
        )

    def insert_lab_status_history(
        self,
        *,
        provider_id: int,
        appointment_id: int,
        lab_slot_id: int,
        changed_by: str,
        actor_reference: str | None,
        reason: str | None = None,
    ) -> None:
        """
        Record successful lab appointment creation.

        Uses the lab-specific slot reference.

        Does not commit.
        The booking service owns the transaction.
        """

        statement = text("""
            INSERT INTO booking_ai.appointment_status_history (
                provider_id,
                appointment_id,
                event_type,
                previous_status,
                new_status,
                old_slot_id,
                new_slot_id,
                old_lab_slot_id,
                new_lab_slot_id,
                changed_by,
                actor_reference,
                reason,
                changed_at
            )
            VALUES (
                :provider_id,
                :appointment_id,
                'created',
                NULL,
                'confirmed',
                NULL,
                NULL,
                NULL,
                :new_lab_slot_id,
                :changed_by,
                :actor_reference,
                :reason,
                SYSUTCDATETIME()
            );
        """)

        self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
                "new_lab_slot_id": lab_slot_id,
                "changed_by": changed_by,
                "actor_reference": actor_reference,
                "reason": reason,
            },
        )    

    def get_appointment_by_id(
        self,
        appointment_id: int,
    ) -> dict[str, Any] | None:
        statement = text(
            """
            SELECT
                appointment.appointment_id AS id,
                appointment.provider_id,
                appointment.appointment_reference,

                appointment.patient_id,
                appointment.patient_name,
                appointment.phone,

                appointment.slot_id,
                appointment.doctor_id,
                appointment.branch_id,
                appointment.service_id,
                appointment.appointment_kind,
                appointment.consultation_mode,
                appointment.lab_slot_id,

                branch_profile.medical_record_number
                    AS branch_medical_record_number,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        doctor.full_name_en,
                        doctor.full_name_ar
                    )
                    ELSE COALESCE(
                        doctor.full_name_ar,
                        doctor.full_name_en
                    )
                END AS doctor_name,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        service.name_en,
                        service.name_ar
                    )
                    ELSE COALESCE(
                        service.name_ar,
                        service.name_en
                    )
                END AS service_name,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        specialty.name_en,
                        specialty.name_ar
                    )
                    ELSE COALESCE(
                        specialty.name_ar,
                        specialty.name_en
                    )
                END AS specialty_name,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        branch.name_en,
                        branch.name_ar
                    )
                    ELSE COALESCE(
                        branch.name_ar,
                        branch.name_en
                    )
                END AS branch_name,

                appointment.scheduled_date,
                appointment.start_time,
                appointment.end_time,

                appointment.channel,
                appointment.status,
                appointment.notes,

                appointment.cancellation_reason,
                appointment.confirmed_at,
                appointment.cancelled_at,

                appointment.created_at,
                appointment.updated_at,

                appointment.created_by_type,
                appointment.created_by_reference,
                appointment.reschedule_count

            FROM booking_ai.appointments AS appointment

            INNER JOIN accounts.patients AS patient
                ON patient.id = appointment.patient_id

            LEFT JOIN booking_ai.doctors AS doctor
                ON doctor.id = appointment.doctor_id
                AND doctor.provider_id =
                    appointment.provider_id

            INNER JOIN booking_ai.branches AS branch
                ON branch.id = appointment.branch_id
                AND branch.provider_id =
                    appointment.provider_id

            LEFT JOIN booking_ai.services AS service
                ON service.id = appointment.service_id
                AND service.provider_id =
                    appointment.provider_id

            LEFT JOIN booking_ai.specialties AS specialty
                ON specialty.id = doctor.specialty_id
                AND specialty.provider_id =
                    appointment.provider_id

            LEFT JOIN booking_ai.patient_provider_profiles AS branch_profile
                ON branch_profile.provider_id =
                    appointment.provider_id
                AND branch_profile.patient_id =
                    appointment.patient_id
                AND branch_profile.is_active = 1

            WHERE
                appointment.appointment_id = :appointment_id;
            """
        )

        row = self.session.execute(
            statement,
            {
                "appointment_id": appointment_id,
            },
        ).mappings().first()

        return dict(row) if row else None

    def lock_appointment_by_reference(
        self,
        *,
        provider_id: int,
        appointment_reference: str,
    ) -> dict[str, Any] | None:
        statement = text(
            """
            SELECT
                appointment.appointment_id AS id,
                appointment.provider_id,
                appointment.appointment_reference,
                appointment.patient_id,
                appointment.patient_name,
                appointment.phone,
                appointment.slot_id,
                appointment.doctor_id,
                appointment.branch_id,
                appointment.service_id,
                appointment.scheduled_date,
                appointment.start_time,
                appointment.end_time,
                appointment.status,
                appointment.cancellation_reason,
                appointment.cancelled_at,
                appointment.appointment_kind,
                appointment.lab_slot_id,
                appointment.channel,
                appointment.notes,
                appointment.reschedule_count
            FROM booking_ai.appointments AS appointment
                WITH (
                    UPDLOCK,
                    HOLDLOCK,
                    ROWLOCK
                )
            WHERE
                appointment.provider_id = :provider_id
                AND appointment.appointment_reference =
                    :appointment_reference;
            """
        )

        row = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_reference": (
                    appointment_reference
                ),
            },
        ).mappings().first()

        return dict(row) if row else None

    def mark_appointment_cancelled(
        self,
        *,
        provider_id: int,
        appointment_id: int,
        reason: str | None,
    ) -> bool:
        statement = text(
            """
            UPDATE booking_ai.appointments
            SET
                status = 'cancelled',
                cancellation_reason = :reason,
                cancelled_at = SYSUTCDATETIME(),
                updated_at = SYSUTCDATETIME()
            WHERE
                appointment_id = :appointment_id
                AND provider_id = :provider_id
                AND status IN (
                    'pending',
                    'confirmed'
                );
            """
        )

        result = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
                "reason": reason,
            },
        )

        return result.rowcount == 1

    def release_slot(
        self,
        *,
        provider_id: int,
        slot_id: int,
    ) -> bool:
        reopen = SlotRulesRepository(self.session).can_be_available(provider_id=provider_id, slot_id=slot_id)
        statement = text(
            """
            UPDATE booking_ai.doctor_availability_slots
            SET
                status = :new_status,
                hold_expires_at = NULL,
                hold_reference = NULL,
                updated_at = SYSUTCDATETIME()
            WHERE
                id = :slot_id
                AND provider_id = :provider_id
                AND status = 'booked';
            """
        )

        result = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "slot_id": slot_id,
                "new_status": "available" if reopen else "blocked",
            },
        )

        return result.rowcount == 1

    def insert_cancellation_history(
        self,
        *,
        provider_id: int,
        appointment_id: int,
        slot_id: int,
        previous_status: str,
        changed_by: str,
        actor_reference: str | None,
        reason: str | None,
    ) -> None:
        statement = text(
            """
            INSERT INTO booking_ai.appointment_status_history (
                provider_id,
                appointment_id,

                event_type,
                previous_status,
                new_status,

                old_slot_id,
                new_slot_id,

                changed_by,
                actor_reference,
                reason,

                changed_at
            )
            VALUES (
                :provider_id,
                :appointment_id,

                'cancelled',
                :previous_status,
                'cancelled',

                :old_slot_id,
                NULL,

                :changed_by,
                :actor_reference,
                :reason,

                SYSUTCDATETIME()
            );
            """
        )

        self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
                "previous_status": (
                    previous_status
                ),
                "old_slot_id": slot_id,
                "changed_by": changed_by,
                "actor_reference": (
                    actor_reference
                ),
                "reason": reason,
            },
        )


    # ------------------------------------------------------------------ L-4: cancelling a LAB appointment
    # p106 (L-4 order status): the status a cancelled lab appointment's order and its tests get. Checked on the live schema by
    # scripts\p106_l4_readiness.py (the CHECK constraints of lab_orders.status and lab_order_items.status must allow it).
    LAB_ORDER_CANCELLED = "cancelled"
    # p108 (the live CHECK, 21 Nov 16:51: pending, sample_collected, processing, completed, cancelled; DEFAULT 'pending'): only an order
    # whose samples were not taken yet is cancelled with its appointment; one already in the lab's hands is never silently cancelled
    LAB_ORDER_CANCELLABLE = "pending"

    def mark_lab_order_cancelled(
        self,
        *,
        provider_id: int,
        appointment_id: int,
    ) -> bool:
        """
        p106 (L-4): the ONE lab order of this lab appointment, and EVERY one of its tests, set to cancelled, this provider's rows only,
        locked first. True only when exactly one order exists, it and all of its items (at least one) are still 'pending' (p108: no sample
        taken yet), and every one of them was updated; otherwise False and nothing is assumed (the caller rolls the whole cancellation
        back). Does not commit.
        """
        orders = self.session.execute(
            text("""
                SELECT id, status
                FROM booking_ai.lab_orders WITH (UPDLOCK, HOLDLOCK)
                WHERE appointment_id = :appointment_id AND provider_id = :provider_id;
            """),
            {"provider_id": provider_id, "appointment_id": appointment_id},
        ).mappings().all()
        if len(orders) != 1 or orders[0]["status"] != self.LAB_ORDER_CANCELLABLE:
            return False
        order_id = orders[0]["id"]
        items = self.session.execute(
            text("""
                SELECT id, status
                FROM booking_ai.lab_order_items WITH (UPDLOCK, HOLDLOCK)
                WHERE lab_order_id = :order_id AND provider_id = :provider_id;
            """),
            {"provider_id": provider_id, "order_id": order_id},
        ).mappings().all()
        if not items or any(item["status"] != self.LAB_ORDER_CANCELLABLE for item in items):
            return False
        updated_items = self.session.execute(
            text("""
                UPDATE booking_ai.lab_order_items
                SET status = :cancelled, updated_at = TODATETIMEOFFSET(SYSUTCDATETIME(), '+00:00')
                WHERE lab_order_id = :order_id AND provider_id = :provider_id AND status = :pending;
            """),
            {"provider_id": provider_id, "order_id": order_id, "cancelled": self.LAB_ORDER_CANCELLED,
             "pending": self.LAB_ORDER_CANCELLABLE},
        ).rowcount
        updated_order = self.session.execute(
            text("""
                UPDATE booking_ai.lab_orders
                SET status = :cancelled, updated_at = TODATETIMEOFFSET(SYSUTCDATETIME(), '+00:00')
                WHERE id = :order_id AND provider_id = :provider_id AND appointment_id = :appointment_id AND status = :pending;
            """),
            {"provider_id": provider_id, "order_id": order_id, "appointment_id": appointment_id,
             "cancelled": self.LAB_ORDER_CANCELLED, "pending": self.LAB_ORDER_CANCELLABLE},
        ).rowcount
        return updated_items == len(items) and updated_order == 1

    def insert_lab_cancellation_history(
        self,
        *,
        provider_id: int,
        appointment_id: int,
        lab_slot_id: int,
        previous_status: str,
        changed_by: str,
        actor_reference: str | None,
        reason: str | None,
    ) -> None:
        """The cancellation of a lab appointment, with its lab slot as old_lab_slot_id (no doctor slot). Does not commit."""
        self.session.execute(
            text("""
                INSERT INTO booking_ai.appointment_status_history (
                    provider_id,
                    appointment_id,
                    event_type,
                    previous_status,
                    new_status,
                    old_slot_id,
                    new_slot_id,
                    old_lab_slot_id,
                    new_lab_slot_id,
                    changed_by,
                    actor_reference,
                    reason,
                    changed_at
                )
                VALUES (
                    :provider_id,
                    :appointment_id,
                    'cancelled',
                    :previous_status,
                    'cancelled',
                    NULL,
                    NULL,
                    :old_lab_slot_id,
                    NULL,
                    :changed_by,
                    :actor_reference,
                    :reason,
                    SYSUTCDATETIME()
                );
            """),
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
                "previous_status": previous_status,
                "old_lab_slot_id": lab_slot_id,
                "changed_by": changed_by,
                "actor_reference": actor_reference,
                "reason": reason,
            },
        )

    def get_lab_cancellation_result(
        self,
        *,
        provider_id: int,
        appointment_id: int,
    ) -> dict[str, Any] | None:
        row = self.session.execute(
            text("""
                SELECT
                    appointment.appointment_reference,
                    appointment.status,
                    appointment.lab_slot_id,
                    appointment.branch_id,
                    appointment.cancelled_at,
                    appointment.cancellation_reason,
                    slot.status AS slot_status
                FROM booking_ai.appointments AS appointment
                INNER JOIN booking_ai.lab_availability_slots AS slot
                    ON slot.id = appointment.lab_slot_id
                    AND slot.provider_id = appointment.provider_id
                WHERE
                    appointment.appointment_id = :appointment_id
                    AND appointment.provider_id = :provider_id;
            """),
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
            },
        ).mappings().first()
        return dict(row) if row else None

    def get_cancellation_result(
        self,
        *,
        provider_id: int,
        appointment_id: int,
    ) -> dict[str, Any] | None:
        statement = text(
            """
            SELECT
                appointment.appointment_reference,
                appointment.status,
                appointment.slot_id,
                appointment.cancelled_at,
                appointment.cancellation_reason,
                slot.status AS slot_status
            FROM booking_ai.appointments AS appointment

            INNER JOIN booking_ai.doctor_availability_slots AS slot
                ON slot.id = appointment.slot_id

            WHERE
                appointment.appointment_id = :appointment_id
                AND appointment.provider_id = :provider_id;
            """
        )

        row = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
            },
        ).mappings().first()

        return dict(row) if row else None

    def update_appointment_for_reschedule(
        self,
        *,
        provider_id: int,
        appointment_id: int,
        old_slot_id: int,
        new_slot_id: int,
        doctor_id: int,
        branch_id: int,
        scheduled_date: Any,
        start_time: Any,
        end_time: Any,
        consultation_mode: str,
    ) -> bool:
        statement = text(
            """
            UPDATE booking_ai.appointments
            SET
                slot_id = :new_slot_id,
                doctor_id = :doctor_id,
                branch_id = :branch_id,

                scheduled_date = :scheduled_date,
                start_time = :start_time,
                end_time = :end_time,
                consultation_mode = :consultation_mode,

                reschedule_count =
                    reschedule_count + 1,

                updated_at =
                    SYSUTCDATETIME()

            WHERE
                appointment_id = :appointment_id
                AND provider_id = :provider_id
                AND slot_id = :old_slot_id
                AND status IN (
                    'pending',
                    'confirmed'
                );
            """
        )

        result = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
                "old_slot_id": old_slot_id,
                "new_slot_id": new_slot_id,
                "doctor_id": doctor_id,
                "branch_id": branch_id,
                "scheduled_date": scheduled_date,
                "start_time": start_time,
                "end_time": end_time,
                "consultation_mode": consultation_mode,
            },
        )

        return result.rowcount == 1

    def insert_reschedule_history(
        self,
        *,
        provider_id: int,
        appointment_id: int,
        old_slot_id: int,
        new_slot_id: int,
        previous_status: str,
        changed_by: str,
        actor_reference: str | None,
        reason: str | None,
    ) -> None:
        statement = text(
            """
            INSERT INTO booking_ai.appointment_status_history (
                provider_id,
                appointment_id,

                event_type,
                previous_status,
                new_status,

                old_slot_id,
                new_slot_id,

                changed_by,
                actor_reference,
                reason,

                changed_at
            )
            VALUES (
                :provider_id,
                :appointment_id,

                'rescheduled',
                :previous_status,
                :new_status,

                :old_slot_id,
                :new_slot_id,

                :changed_by,
                :actor_reference,
                :reason,

                SYSUTCDATETIME()
            );
            """
        )

        self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
                "previous_status": (
                    previous_status
                ),
                "new_status": previous_status,
                "old_slot_id": old_slot_id,
                "new_slot_id": new_slot_id,
                "changed_by": changed_by,
                "actor_reference": (
                    actor_reference
                ),
                "reason": reason,
            },
        )

    def get_reschedule_result(
        self,
        *,
        provider_id: int,
        appointment_id: int,
        old_slot_id: int,
    ) -> dict[str, Any] | None:
        statement = text(
            """
            SELECT
                appointment.appointment_reference,
                appointment.status,

                appointment.slot_id
                    AS new_slot_id,

                appointment.doctor_id,
                appointment.branch_id,
                appointment.service_id,

                appointment.scheduled_date,
                appointment.start_time,
                appointment.end_time,

                appointment.reschedule_count,
                appointment.updated_at,

                old_slot.status
                    AS old_slot_status,

                new_slot.status
                    AS new_slot_status

            FROM booking_ai.appointments AS appointment

            INNER JOIN
                booking_ai.doctor_availability_slots
                AS new_slot
                ON new_slot.id =
                    appointment.slot_id

            INNER JOIN
                booking_ai.doctor_availability_slots
                AS old_slot
                ON old_slot.id =
                    :old_slot_id

            WHERE
                appointment.appointment_id =
                    :appointment_id
                AND appointment.provider_id =
                    :provider_id;
            """
        )

        row = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_id": appointment_id,
                "old_slot_id": old_slot_id,
            },
        ).mappings().first()

        return dict(row) if row else None

    def get_appointment_by_reference(
        self,
        *,
        provider_id: int,
        appointment_reference: str,
    ) -> dict[str, Any] | None:
        statement = text(
            """
            SELECT
                appointment.appointment_id AS id,
                appointment.provider_id,
                appointment.appointment_reference,

                appointment.patient_id,
                appointment.patient_name,
                appointment.phone,
                patient.preferred_language,

                appointment.slot_id,
                appointment.doctor_id,
                appointment.branch_id,
                appointment.service_id,
                appointment.appointment_kind,
                appointment.consultation_mode,
                appointment.lab_slot_id,

                branch_profile.medical_record_number
                    AS branch_medical_record_number,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        doctor.full_name_en,
                        doctor.full_name_ar
                    )
                    ELSE COALESCE(
                        doctor.full_name_ar,
                        doctor.full_name_en
                    )
                END AS doctor_name,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        service.name_en,
                        service.name_ar
                    )
                    ELSE COALESCE(
                        service.name_ar,
                        service.name_en
                    )
                END AS service_name,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        specialty.name_en,
                        specialty.name_ar
                    )
                    ELSE COALESCE(
                        specialty.name_ar,
                        specialty.name_en
                    )
                END AS specialty_name,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        branch.name_en,
                        branch.name_ar
                    )
                    ELSE COALESCE(
                        branch.name_ar,
                        branch.name_en
                    )
                END AS branch_name,

                appointment.scheduled_date,
                appointment.start_time,
                appointment.end_time,

                appointment.channel,
                appointment.status,
                appointment.notes,

                appointment.cancellation_reason,
                appointment.confirmed_at,
                appointment.cancelled_at,

                appointment.created_at,
                appointment.updated_at,

                appointment.created_by_type,
                appointment.created_by_reference,
                appointment.reschedule_count

            FROM booking_ai.appointments AS appointment

            INNER JOIN accounts.patients AS patient
                ON patient.id = appointment.patient_id

            LEFT JOIN booking_ai.doctors AS doctor
                ON doctor.id = appointment.doctor_id
                AND doctor.provider_id =
                    appointment.provider_id

            INNER JOIN booking_ai.branches AS branch
                ON branch.id = appointment.branch_id
                AND branch.provider_id =
                    appointment.provider_id

            LEFT JOIN booking_ai.services AS service
                ON service.id = appointment.service_id
                AND service.provider_id =
                    appointment.provider_id

            LEFT JOIN booking_ai.specialties AS specialty
                ON specialty.id = doctor.specialty_id
                AND specialty.provider_id =
                    appointment.provider_id

            LEFT JOIN booking_ai.patient_provider_profiles AS branch_profile
                ON branch_profile.provider_id =
                    appointment.provider_id
                AND branch_profile.patient_id =
                    appointment.patient_id
                AND branch_profile.is_active = 1

            WHERE
                appointment.provider_id =
                    :provider_id

                AND appointment.appointment_reference =
                    :appointment_reference;
            """
        )

        row = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "appointment_reference": (
                    appointment_reference
                ),
            },
        ).mappings().first()

        return dict(row) if row else None

    def list_appointments_by_patient(
        self,
        *,
        provider_id: int,
        patient_id: int,
        include_cancelled: bool,
        limit: int,
        future_only: bool = False,
        cutoff_date: date | None = None,
        cutoff_time: time | None = None,
    ) -> list[dict[str, Any]]:

        if future_only and (
            cutoff_date is None
            or cutoff_time is None
        ):
            raise ValueError(
                "cutoff_date and cutoff_time are required "
                "when future_only=True"
            )
        statement = text(
            """
            SELECT TOP (:limit)
                appointment.appointment_id AS id,
                appointment.provider_id,
                appointment.appointment_reference,

                appointment.patient_id,
                appointment.patient_name,
                appointment.phone,

                appointment.slot_id,
                appointment.doctor_id,
                appointment.branch_id,
                appointment.service_id,
                appointment.appointment_kind,
                appointment.consultation_mode,
                appointment.lab_slot_id,

                branch_profile.medical_record_number
                    AS branch_medical_record_number,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        doctor.full_name_en,
                        doctor.full_name_ar
                    )
                    ELSE COALESCE(
                        doctor.full_name_ar,
                        doctor.full_name_en
                    )
                END AS doctor_name,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        service.name_en,
                        service.name_ar
                    )
                    ELSE COALESCE(
                        service.name_ar,
                        service.name_en
                    )
                END AS service_name,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        specialty.name_en,
                        specialty.name_ar
                    )
                    ELSE COALESCE(
                        specialty.name_ar,
                        specialty.name_en
                    )
                END AS specialty_name,

                CASE
                    WHEN patient.preferred_language = 'en'
                    THEN COALESCE(
                        branch.name_en,
                        branch.name_ar
                    )
                    ELSE COALESCE(
                        branch.name_ar,
                        branch.name_en
                    )
                END AS branch_name,

                appointment.scheduled_date,
                appointment.start_time,
                appointment.end_time,

                appointment.channel,
                appointment.status,
                appointment.notes,

                appointment.cancellation_reason,
                appointment.confirmed_at,
                appointment.cancelled_at,

                appointment.created_at,
                appointment.updated_at,

                appointment.created_by_type,
                appointment.created_by_reference,
                appointment.reschedule_count

            FROM booking_ai.appointments AS appointment

            INNER JOIN accounts.patients AS patient
                ON patient.id = appointment.patient_id

            LEFT JOIN booking_ai.doctors AS doctor
                ON doctor.id = appointment.doctor_id
                AND doctor.provider_id =
                    appointment.provider_id

            INNER JOIN booking_ai.branches AS branch
                ON branch.id = appointment.branch_id
                AND branch.provider_id =
                    appointment.provider_id

            LEFT JOIN booking_ai.services AS service
                ON service.id = appointment.service_id
                AND service.provider_id =
                    appointment.provider_id

            LEFT JOIN booking_ai.specialties AS specialty
                ON specialty.id = doctor.specialty_id
                AND specialty.provider_id =
                    appointment.provider_id

            LEFT JOIN booking_ai.patient_provider_profiles AS branch_profile
                ON branch_profile.provider_id =
                    appointment.provider_id
                AND branch_profile.patient_id =
                    appointment.patient_id
                AND branch_profile.is_active = 1

            WHERE
                appointment.provider_id =
                    :provider_id

                AND appointment.patient_id =
                    :patient_id

                AND (
                    :include_cancelled = 1
                    OR appointment.status
                        <> 'cancelled'
                )

                AND (
                    :future_only = 0

                    OR appointment.scheduled_date > :cutoff_date

                    OR (
                        appointment.scheduled_date = :cutoff_date
                        AND appointment.start_time >= :cutoff_time
                    )
                )

            ORDER BY
                CASE
                    WHEN :future_only = 1
                    THEN appointment.scheduled_date
                END ASC,

                CASE
                    WHEN :future_only = 1
                    THEN appointment.start_time
                END ASC,

                CASE
                    WHEN :future_only = 0
                    THEN appointment.scheduled_date
                END DESC,

                CASE
                    WHEN :future_only = 0
                    THEN appointment.start_time
                END DESC,

                appointment.created_at DESC;
            """
        )

        rows = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "patient_id": patient_id,
                "include_cancelled": (
                    1
                    if include_cancelled
                    else 0
                ),
                "limit": limit,

                "future_only": (
                    1
                    if future_only
                    else 0
                ),
                "cutoff_date": cutoff_date,
                "cutoff_time": cutoff_time,
            }
        ).mappings().all()

        return [
            dict(row)
            for row in rows
        ]
