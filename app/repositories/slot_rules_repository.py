"""May a doctor slot be offered again?

The database checks a slot again whenever it goes back to ``available`` (tr_doctor_slots_validate_schedule). If the doctor's hours
changed or an exception was recorded after the slot was made, that change is refused and the whole cancellation or unblock would fail.
So the same rules are read here first: a slot that no longer fits is kept ``blocked`` instead. Read only; nothing here writes.
"""
from datetime import date, datetime, time

from sqlalchemy import Boolean, Column, Date, Integer, MetaData, String, Table, Time, select
from sqlalchemy.orm import Session

from app.models.branch import Branch
from app.models.doctor import Doctor, DoctorBranch
from app.models.provider import Provider
from app.models.working_hours import DoctorWorkingHour
from app.repositories.staff_availability_repository import slots

_meta = MetaData()
schedule_exceptions = Table(
    "doctor_schedule_exceptions", _meta,
    Column("id", Integer, primary_key=True), Column("provider_id", Integer), Column("doctor_id", Integer), Column("branch_id", Integer),
    Column("exception_date", Date), Column("exception_type", String(20)), Column("start_time", Time), Column("end_time", Time),
    Column("is_active", Boolean),
    schema="booking_ai",
)


def _minutes(start: time, end: time) -> float:
    return (datetime.combine(date.min, end) - datetime.combine(date.min, start)).total_seconds() / 60


def exception_allows(rows: list[tuple[str, time | None, time | None]], start: time, end: time) -> bool:
    """``rows`` are the ACTIVE exceptions of one doctor, branch and day: (type, start, end)."""
    if any(kind == "unavailable" for kind, _, _ in rows):
        return False
    custom = [(a, b) for kind, a, b in rows if kind == "custom_hours"]
    return not custom or any(a <= start and b >= end for a, b in custom)


class SlotRulesRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def exceptions_between(self, *, provider_id: int, date_from: date, date_to: date) -> dict[tuple[int, int, date], list]:
        e = schedule_exceptions.c
        found: dict[tuple[int, int, date], list] = {}
        for row in self.session.execute(select(e.doctor_id, e.branch_id, e.exception_date, e.exception_type, e.start_time, e.end_time).where(
                e.provider_id == provider_id, e.exception_date >= date_from, e.exception_date <= date_to, e.is_active == True)):  # noqa: E712
            found.setdefault((row.doctor_id, row.branch_id, row.exception_date), []).append((row.exception_type, row.start_time, row.end_time))
        return found

    def can_be_available(self, *, provider_id: int, slot_id: int) -> bool:
        slot = self.session.execute(
            select(slots.c.doctor_id, slots.c.branch_id, slots.c.working_hours_id, slots.c.slot_date, slots.c.start_time,
                   slots.c.end_time, slots.c.consultation_mode).where(slots.c.provider_id == provider_id, slots.c.id == slot_id)
        ).one_or_none()
        if slot is None or slot.working_hours_id is None:
            return False
        for statement in (
            select(Provider.id).where(Provider.id == provider_id, Provider.is_active == True),  # noqa: E712
            select(Doctor.id).where(Doctor.id == slot.doctor_id, Doctor.provider_id == provider_id, Doctor.is_active == True),  # noqa: E712
            select(Branch.id).where(Branch.id == slot.branch_id, Branch.provider_id == provider_id, Branch.is_active == True),  # noqa: E712
            select(DoctorBranch.id).where(DoctorBranch.provider_id == provider_id, DoctorBranch.doctor_id == slot.doctor_id,
                                          DoctorBranch.branch_id == slot.branch_id, DoctorBranch.is_active == True),  # noqa: E712
        ):
            if self.session.scalar(statement.limit(1)) is None:
                return False
        hours = self.session.scalar(select(DoctorWorkingHour).where(
            DoctorWorkingHour.id == slot.working_hours_id, DoctorWorkingHour.provider_id == provider_id,
            DoctorWorkingHour.doctor_id == slot.doctor_id, DoctorWorkingHour.branch_id == slot.branch_id,
            DoctorWorkingHour.is_active == True))  # noqa: E712
        if (hours is None or hours.day_of_week != slot.slot_date.weekday() or hours.consultation_mode != slot.consultation_mode
                or hours.start_time > slot.start_time or hours.end_time < slot.end_time):
            return False
        length = hours.slot_duration_minutes
        if _minutes(slot.start_time, slot.end_time) != length or _minutes(hours.start_time, slot.start_time) % length != 0:
            return False
        rows = self.exceptions_between(provider_id=provider_id, date_from=slot.slot_date, date_to=slot.slot_date)
        return exception_allows(rows.get((slot.doctor_id, slot.branch_id, slot.slot_date), []), slot.start_time, slot.end_time)
