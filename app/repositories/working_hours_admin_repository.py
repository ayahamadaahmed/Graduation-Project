"""Storage for Provider Admin working-hours management (P3-09). Scoped by provider_id; nothing here commits; slots are never touched."""
from datetime import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.working_hours import DoctorWorkingHour


class WorkingHoursAdminRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def get(self, *, provider_id: int, row_id: int) -> DoctorWorkingHour | None:
        return self.session.scalar(select(DoctorWorkingHour).where(DoctorWorkingHour.id == row_id, DoctorWorkingHour.provider_id == provider_id))

    def add(self, row: DoctorWorkingHour) -> DoctorWorkingHour:
        self.session.add(row)
        self.session.flush()
        return row

    def overlapping(
        self, *, provider_id: int, doctor_id: int, day_of_week: int, start_time: time, end_time: time, exclude_id: int | None = None
    ) -> DoctorWorkingHour | None:
        """An ACTIVE schedule of the same doctor on the same day that overlaps, in ANY branch: a doctor cannot be in two places at once."""
        where = [
            DoctorWorkingHour.provider_id == provider_id,
            DoctorWorkingHour.doctor_id == doctor_id,
            DoctorWorkingHour.day_of_week == day_of_week,
            DoctorWorkingHour.is_active == True,  # noqa: E712
            DoctorWorkingHour.start_time < end_time,
            DoctorWorkingHour.end_time > start_time,
        ]
        if exclude_id is not None:
            where.append(DoctorWorkingHour.id != exclude_id)
        return self.session.scalar(select(DoctorWorkingHour).where(*where).limit(1))