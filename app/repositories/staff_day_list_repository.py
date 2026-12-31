"""Read-only query behind the front-desk day list (feature adoption Step 5, 2026-11-24).

Every query is bound to ONE provider (the verified tenant) and ONE calendar day. The branch restriction of the caller is applied in
the WHERE clause itself (never by filtering afterwards), so an appointment of another provider or of a branch the caller was not
granted is never read. Nothing here writes or commits.

The ``appointments`` table has no ORM model in this Backend, so the query uses a lightweight table construct with only the columns it
reads (as in Steps 1 and 4); doctors, branches, services and specialties are the existing ORM models. The joins are LEFT joins that
also require the joined row to belong to the same provider: every appointment of the day is listed (and counted), and a name of
another provider can never be joined in.
"""
from __future__ import annotations

from datetime import date, time

from sqlalchemy import Date, Integer, String, Time, and_, column, func, or_, select, table
from sqlalchemy.orm import Session

from app.models.branch import Branch
from app.models.doctor import Doctor
from app.models.service import Service
from app.models.specialty import Specialty

_appointments = table(
    "appointments",
    column("provider_id", Integer()),
    column("appointment_reference", String()),
    column("patient_name", String()),
    column("phone", String()),
    column("doctor_id", Integer()),
    column("branch_id", Integer()),
    column("service_id", Integer()),
    column("scheduled_date", Date()),
    column("start_time", Time()),
    column("end_time", Time()),
    column("status", String()),
    column("channel", String()),
    schema="booking_ai",
)

CANCELLED = "cancelled"


class StaffDayListRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------ ownership of the filters
    def branch_of_provider(self, *, provider_id: int, branch_id: int) -> bool:
        return self.session.scalar(select(Branch.id).where(Branch.provider_id == provider_id, Branch.id == branch_id).limit(1)) is not None

    def doctor_of_provider(self, *, provider_id: int, doctor_id: int) -> bool:
        return self.session.scalar(select(Doctor.id).where(Doctor.provider_id == provider_id, Doctor.id == doctor_id).limit(1)) is not None

    # ------------------------------------------------------------ the day
    @staticmethod
    def _conditions(*, provider_id: int, day: date, branch_ids: frozenset[int] | None, doctor_id: int | None,
                    include_cancelled: bool) -> list:
        a = _appointments.c
        conditions = [a.provider_id == provider_id, a.scheduled_date == day]
        if branch_ids is not None:          # the caller's allowed branches, possibly narrowed to one by ?branch_id=
            conditions.append(a.branch_id.in_(sorted(branch_ids)))
        if doctor_id is not None:
            conditions.append(a.doctor_id == doctor_id)
        if not include_cancelled:
            conditions.append(a.status != CANCELLED)
        return conditions

    def count_day(self, **filters) -> int:
        return int(self.session.scalar(select(func.count()).select_from(_appointments).where(*self._conditions(**filters))))

    def list_day(self, *, after: tuple[time, str] | None, limit: int, **filters) -> list[dict]:
        """At most ``limit`` rows after the keyset position ``after`` = (start_time, appointment_reference), in that order."""
        a = _appointments.c
        conditions = self._conditions(**filters)
        if after is not None:
            start, reference = after
            conditions.append(or_(a.start_time > start, and_(a.start_time == start, a.appointment_reference > reference)))
        statement = (
            select(
                a.appointment_reference, a.start_time, a.end_time, a.status, a.channel, a.patient_name, a.phone,
                Doctor.full_name_ar.label("doctor_ar"), Doctor.full_name_en.label("doctor_en"),
                Branch.name_ar.label("branch_ar"), Branch.name_en.label("branch_en"),
                Service.name_ar.label("service_ar"), Service.name_en.label("service_en"),
                Specialty.name_ar.label("specialty_ar"), Specialty.name_en.label("specialty_en"),
            )
            .select_from(_appointments)
            .outerjoin(Doctor, and_(Doctor.id == a.doctor_id, Doctor.provider_id == a.provider_id))
            .outerjoin(Branch, and_(Branch.id == a.branch_id, Branch.provider_id == a.provider_id))
            .outerjoin(Service, and_(Service.id == a.service_id, Service.provider_id == a.provider_id))
            .outerjoin(Specialty, and_(Specialty.id == Doctor.specialty_id, Specialty.provider_id == a.provider_id))
            .where(*conditions)
            .order_by(a.start_time, a.appointment_reference)
            .limit(limit)
        )
        return [dict(row) for row in self.session.execute(statement).mappings()]
