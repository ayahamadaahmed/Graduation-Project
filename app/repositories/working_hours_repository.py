from datetime import date, time
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.orm import Session
from typing import List
from app.models import (
    Branch,
    Doctor,
    DoctorBranch,
    DoctorWorkingHour,
)
import hashlib

class WorkingHoursRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def acquire_slot_generation_lock(
        self,
        *,
        provider_id: int,
        doctor_id: int,
        timeout_ms: int = 5000,
    ) -> None:

        raw_resource = (
            f"slot_generation:"
            f"{provider_id}:"
            f"{doctor_id}"
        )

        resource = hashlib.sha256(
            raw_resource.encode("utf-8")
        ).hexdigest()

        statement = text(
            """
            DECLARE @result INT;

            EXEC @result = sys.sp_getapplock
                @Resource = :resource,
                @LockMode = 'Exclusive',
                @LockOwner = 'Transaction',
                @LockTimeout = :timeout_ms;

            SELECT @result;
            """
        )

        result = self.session.execute(
            statement,
            {
                "resource": resource,
                "timeout_ms": timeout_ms,
            },
        ).scalar_one()

        if result < 0:
            raise RuntimeError(
                "SLOT_GENERATION_LOCK_FAILED"
            )    

    def doctor_exists(
        self,
        provider_id: int,
        doctor_id: int,
    ) -> bool:
        statement = select(Doctor.id).where(
            Doctor.id == doctor_id,
            Doctor.provider_id == provider_id,
            Doctor.is_active == 1,
        )

        return self.session.scalar(statement) is not None

    def branch_exists(
        self,
        provider_id: int,
        branch_id: int,
    ) -> bool:
        statement = select(Branch.id).where(
            Branch.id == branch_id,
            Branch.provider_id == provider_id,
            Branch.is_active == 1,
        )

        return self.session.scalar(statement) is not None

    def doctor_works_at_branch(
        self,
        provider_id: int,
        doctor_id: int,
        branch_id: int,
    ) -> bool:
        statement = select(DoctorBranch.id).where(
            DoctorBranch.provider_id == provider_id,
            DoctorBranch.doctor_id == doctor_id,
            DoctorBranch.branch_id == branch_id,
            DoctorBranch.is_active == 1,
        )

        return self.session.scalar(statement) is not None

    def find_overlapping_schedule(
        self,
        provider_id: int,
        doctor_id: int,
        branch_id: int,
        day_of_week: int,
        start_time: time,
        end_time: time,
    ) -> DoctorWorkingHour | None:
        statement = select(DoctorWorkingHour).where(
            DoctorWorkingHour.provider_id == provider_id,
            DoctorWorkingHour.doctor_id == doctor_id,
            DoctorWorkingHour.branch_id == branch_id,
            DoctorWorkingHour.day_of_week == day_of_week,
            DoctorWorkingHour.is_active == 1,

            # Existing schedule starts before the new one ends
            DoctorWorkingHour.start_time < end_time,

            # Existing schedule ends after the new one starts
            DoctorWorkingHour.end_time > start_time,
        )

        return self.session.scalar(statement)

    def add(
        self,
        working_hour: DoctorWorkingHour,
    ) -> DoctorWorkingHour:
        self.session.add(working_hour)
        self.session.flush()

        return working_hour

    def list(
        self,
        provider_id: int,
        doctor_id: int | None = None,
        branch_id: int | None = None,
        day_of_week: int | None = None,
    ) -> list[DoctorWorkingHour]:
        statement = select(DoctorWorkingHour).where(
            DoctorWorkingHour.provider_id == provider_id,
            DoctorWorkingHour.is_active == 1,
        )

        if doctor_id is not None:
            statement = statement.where(
                DoctorWorkingHour.doctor_id == doctor_id
            )

        if branch_id is not None:
            statement = statement.where(
                DoctorWorkingHour.branch_id == branch_id
            )

        if day_of_week is not None:
            statement = statement.where(
                DoctorWorkingHour.day_of_week == day_of_week
            )

        statement = statement.order_by(
            DoctorWorkingHour.doctor_id,
            DoctorWorkingHour.day_of_week,
            DoctorWorkingHour.start_time,
        )

        return list(
            self.session.scalars(statement).all()
        )

    def list_schedulable(
        self,
        provider_id: int,
        doctor_id: int | None = None,
        branch_id: int | None = None,
    ) -> List[DoctorWorkingHour]:
        statement = (
            select(DoctorWorkingHour)
            .join(
                Doctor,
                Doctor.id == DoctorWorkingHour.doctor_id,
            )
            .join(
                Branch,
                Branch.id == DoctorWorkingHour.branch_id,
            )
            .join(
                DoctorBranch,
                (
                    (DoctorBranch.provider_id == provider_id)
                    & (
                        DoctorBranch.doctor_id
                        == DoctorWorkingHour.doctor_id
                    )
                    & (
                        DoctorBranch.branch_id
                        == DoctorWorkingHour.branch_id
                    )
                ),
            )
            .where(
                DoctorWorkingHour.provider_id == provider_id,
                DoctorWorkingHour.is_active == 1,
                Doctor.provider_id == provider_id,
                Doctor.is_active == 1,
                Branch.provider_id == provider_id,
                Branch.is_active == 1,
                DoctorBranch.is_active == 1,
            )
        )

        if doctor_id is not None:
            statement = statement.where(
                DoctorWorkingHour.doctor_id == doctor_id
            )

        if branch_id is not None:
            statement = statement.where(
                DoctorWorkingHour.branch_id == branch_id
            )

        statement = statement.order_by(
            DoctorWorkingHour.doctor_id,
            DoctorWorkingHour.day_of_week,
            DoctorWorkingHour.start_time,
        )

        return list(
            self.session.scalars(statement).all()
        )

    def existing_slot_keys(
    self,
    provider_id: int,
    date_from: date,
    date_to: date,
    doctor_id: int | None = None,
    branch_id: int | None = None,
) -> set[tuple[str, date, time]]:
        sql_parts = [
            """
            SELECT
                doctor_id,
                slot_date,
                start_time
            FROM booking_ai.doctor_availability_slots
            WHERE
                provider_id = :provider_id
                AND slot_date >= :date_from
                AND slot_date <= :date_to
            """
        ]

        parameters: dict[str, object] = {
            "provider_id": provider_id,
            "date_from": date_from,
            "date_to": date_to,
        }

        if doctor_id is not None:
            sql_parts.append(
                "AND doctor_id = :doctor_id"
            )
            parameters["doctor_id"] = doctor_id

        if branch_id is not None:
            sql_parts.append(
                "AND branch_id = :branch_id"
            )
            parameters["branch_id"] = branch_id

        rows = self.session.execute(
            text("\n".join(sql_parts)),
            parameters,
        ).mappings().all()

        return {
            (
                str(row["doctor_id"]).lower(),
                row["slot_date"],
                row["start_time"],
            )
            for row in rows
        }

    def insert_slot(
        self,
        *,
        provider_id: int,
        doctor_id: int,
        branch_id: int,
        working_hours_id: int,
        slot_date: date,
        start_time: time,
        end_time: time,
        consultation_mode: str | None = None,
    ) -> None:
        
        if consultation_mode not in (
            None,
            "online",
            "in_person",
        ):
            raise ValueError(
                "Invalid consultation_mode"
            )
        
        statement = text(
            """
            INSERT INTO booking_ai.doctor_availability_slots (
                provider_id,
                doctor_id,
                branch_id,
                working_hours_id,
                slot_date,
                start_time,
                end_time,
                consultation_mode,
                status,
                hold_expires_at,
                hold_reference,
                is_waitlist_fill,
                created_at,
                updated_at
            )
            VALUES (
                :provider_id,
                :doctor_id,
                :branch_id,
                :working_hours_id,
                :slot_date,
                :start_time,
                :end_time,
                :consultation_mode,
                'available',
                NULL,
                NULL,
                0,
                SYSDATETIMEOFFSET(),
                SYSDATETIMEOFFSET()
            )
            """
        )

        self.session.execute(
            statement,
            {
                "provider_id": provider_id,
                "doctor_id": doctor_id,
                "branch_id": branch_id,
                "working_hours_id": working_hours_id,
                "slot_date": slot_date,
                "start_time": start_time,
                "end_time": end_time,
                "consultation_mode": consultation_mode or "in_person",
            },
        )

    def existing_slot_intervals(
        self,
        provider_id: int,
        date_from: date,
        date_to: date,
        doctor_id: int | None = None,
    ) -> List[tuple[str, date, time, time]]:

        sql = """
            SELECT
                doctor_id,
                slot_date,
                start_time,
                end_time
            FROM booking_ai.doctor_availability_slots
            WHERE
                provider_id = :provider_id
                AND slot_date >= :date_from
                AND slot_date <= :date_to
        """

        parameters = {
            "provider_id": provider_id,
            "date_from": date_from,
            "date_to": date_to,
        }

        if doctor_id is not None:
            sql += "\n AND doctor_id = :doctor_id"
            parameters["doctor_id"] = doctor_id

        rows = self.session.execute(
            text(sql),
            parameters,
        ).mappings().all()

        return [
            (
                str(row["doctor_id"]).lower(),
                row["slot_date"],
                row["start_time"],
                row["end_time"],
            )
            for row in rows
        ]    

