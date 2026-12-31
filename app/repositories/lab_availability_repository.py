
from sqlalchemy import text
from sqlalchemy.orm import Session
from typing import Any
from datetime import date, time

class LabAvailabilityRepository:

    def __init__(
        self,
        session: Session,
    ) -> None:
        self.session = session

    def try_reserve_capacity(
        self,
        *,
        provider_id: int,
        lab_slot_id: int,
    ) -> bool:
        """
        Is there still a place in this lab slot? The row is locked until the booking commits or rolls back.

        The place itself is counted by the database trigger tr_appointments_sync_lab_capacity when the
        appointment is inserted (and given back when it is cancelled); counting it here would count it twice.

        Does not commit. The booking service owns the transaction.
        """

        statement = text("""
            SELECT id
            FROM booking_ai.lab_availability_slots WITH (UPDLOCK, HOLDLOCK)
            WHERE id = :lab_slot_id
                AND provider_id = :provider_id
                AND status = 'available'
                AND booked_count < capacity;
        """)

        result = self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "lab_slot_id": lab_slot_id,
            },
        )

        return result.first() is not None

    def lock_slot_for_booking(
        self,
        *,
        provider_id: int,
        lab_slot_id: int,
    ) -> dict[str, Any] | None:
        """
        Lock a lab slot within the booking transaction.

        The caller must commit or rollback.
        """

        statement = text("""
            SELECT
                slot.id,
                slot.provider_id,
                slot.branch_id,
                slot.slot_date,
                slot.start_time,
                slot.end_time,
                slot.capacity,
                slot.booked_count,
                slot.status,
                provider.timezone AS provider_timezone

            FROM booking_ai.lab_availability_slots AS slot
                WITH (UPDLOCK, HOLDLOCK)

            INNER JOIN booking_ai.providers AS provider
                ON provider.id = slot.provider_id
                AND provider.org_type = 'diagnostic_lab'
                AND provider.is_active = 1
                -- L-1 (G4): only a VERIFIED laboratory, as every public lab route requires
                AND provider.verification_status = 'verified'

            INNER JOIN booking_ai.branches AS branch
                ON branch.id = slot.branch_id
                AND branch.provider_id = slot.provider_id
                AND branch.is_active = 1

            WHERE slot.id = :lab_slot_id
            AND slot.provider_id = :provider_id
        """)

        row = self.session.execute(
            statement,
            {
                "lab_slot_id": lab_slot_id,
                "provider_id": provider_id,
            },
        ).mappings().one_or_none()

        return dict(row) if row is not None else None

    def list_available_slots(
        self,
        *,
        provider_id: int,
        slot_date: date,
        now_time: time,
        is_today: bool,
        branch_id: int | None = None,
    ) -> list[dict]:
        branch_filter = (
            "AND slot.branch_id = :branch_id"
            if branch_id is not None
            else ""
        )

        statement = text(f"""
            SELECT TOP (200)
                slot.id,
                slot.branch_id,
                slot.slot_date,
                slot.start_time,
                slot.end_time,
                slot.capacity - slot.booked_count
                    AS remaining_capacity
            FROM booking_ai.lab_availability_slots AS slot
            INNER JOIN booking_ai.branches AS branch
                ON branch.id = slot.branch_id
                AND branch.provider_id = slot.provider_id
                AND branch.is_active = 1
            INNER JOIN booking_ai.providers AS provider
                ON provider.id = slot.provider_id
                AND provider.is_active = 1
                AND provider.org_type = 'diagnostic_lab'
            WHERE slot.provider_id = :provider_id
            AND slot.slot_date = :slot_date
            AND slot.status = 'available'
            AND slot.booked_count < slot.capacity
            AND (
                :is_today = 0
                OR slot.start_time > :now_time
            )
            {branch_filter}
            ORDER BY slot.start_time, slot.branch_id
        """)

        params = {
            "provider_id": provider_id,
            "slot_date": slot_date,
            "now_time": now_time,
            "is_today": int(is_today),
        }

        if branch_id is not None:
            params["branch_id"] = branch_id

        rows = self.session.execute(
            statement,
            params,
        ).mappings().all()

        return [dict(row) for row in rows]
