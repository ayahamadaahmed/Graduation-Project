from datetime import date, time
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session


class LabSlotScheduleRepository:
    def __init__(self, session: Session):
        self.session = session

    def lock_branch(
        self,
        *,
        provider_id: int,
        branch_id: int,
    ) -> dict | None:
        row = self.session.execute(
            text("""
                SELECT branch.timezone
                FROM booking_ai.branches AS branch
                    WITH (UPDLOCK, HOLDLOCK)
                JOIN booking_ai.providers AS provider
                    ON provider.id = branch.provider_id
                WHERE branch.provider_id = :provider_id
                  AND branch.id = :branch_id
                  AND branch.is_active = 1
                  AND provider.is_active = 1
                  AND provider.org_type = 'diagnostic_lab'
            """),
            {
                "provider_id": provider_id,
                "branch_id": branch_id,
            },
        ).mappings().first()

        return dict(row) if row else None

    def get_working_hours(
        self,
        *,
        provider_id: int,
        branch_id: int,
        day_of_week: int,
    ) -> list[dict]:
        rows = self.session.execute(
            text("""
                SELECT day_of_week,
                       start_time,
                       end_time,
                       slot_duration_minutes,
                       capacity_per_slot
                FROM booking_ai.lab_working_hours
                WHERE provider_id = :provider_id
                  AND branch_id = :branch_id
                  AND day_of_week = :day_of_week
                  AND is_active = 1
                ORDER BY start_time
            """),
            {
                "provider_id": provider_id,
                "branch_id": branch_id,
                "day_of_week": day_of_week,
            },
        ).mappings().all()

        return [dict(row) for row in rows]

    def get_exception(
        self,
        *,
        provider_id: int,
        branch_id: int,
        slot_date: date,
    ) -> dict | None:
        row = self.session.execute(
            text("""
                SELECT exception_date,
                       exception_type,
                       start_time,
                       end_time,
                       slot_duration_minutes,
                       capacity_per_slot
                FROM booking_ai.lab_schedule_exceptions
                WHERE provider_id = :provider_id
                  AND branch_id = :branch_id
                  AND exception_date = :slot_date
                  AND is_active = 1
            """),
            {
                "provider_id": provider_id,
                "branch_id": branch_id,
                "slot_date": slot_date,
            },
        ).mappings().first()

        return dict(row) if row else None

    def get_existing_slots(
        self,
        *,
        provider_id: int,
        branch_id: int,
        slot_date: date,
    ) -> list[dict]:
        rows = self.session.execute(
            text("""
                SELECT id,
                       start_time,
                       end_time,
                       capacity,
                       booked_count,
                       status
                FROM booking_ai.lab_availability_slots
                    WITH (UPDLOCK, HOLDLOCK)
                WHERE provider_id = :provider_id
                  AND branch_id = :branch_id
                  AND slot_date = :slot_date
                ORDER BY start_time
            """),
            {
                "provider_id": provider_id,
                "branch_id": branch_id,
                "slot_date": slot_date,
            },
        ).mappings().all()

        return [dict(row) for row in rows]

    def insert_slot(
        self,
        *,
        provider_id: int,
        branch_id: int,
        slot_date: date,
        start_time: time,
        end_time: time,
        capacity: int,
    ) -> None:
        self.session.execute(
            text("""
                INSERT INTO booking_ai.lab_availability_slots (
                    provider_id,
                    branch_id,
                    slot_date,
                    start_time,
                    end_time,
                    capacity,
                    booked_count,
                    status
                )
                VALUES (
                    :provider_id,
                    :branch_id,
                    :slot_date,
                    :start_time,
                    :end_time,
                    :capacity,
                    0,
                    'available'
                )
            """),
            {
                "provider_id": provider_id,
                "branch_id": branch_id,
                "slot_date": slot_date,
                "start_time": start_time,
                "end_time": end_time,
                "capacity": capacity,
            },
        )