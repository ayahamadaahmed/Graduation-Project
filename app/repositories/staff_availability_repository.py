"""Storage for the staff-side availability work of Receptionist Booking (P3-10 to P3-13).

Only the columns this module needs are declared, in a private MetaData: the real tables already exist and are NOT created or changed
from here. Rules kept by every method:
  * every query carries ``provider_id`` (the provider of the VERIFIED credential) and, for a branch-restricted staff member, only the
    granted branch ids;
  * a change of a slot is ONE conditional statement (``WHERE status = 'available'`` or ``'blocked'``), so two people (or a person and
    a booking) can never both win; the booking core locks the same row with UPDLOCK/HOLDLOCK, so a slot that is being booked is
    simply not blocked and is reported;
  * a booked slot, a held slot and an appointment are NEVER updated or deleted here.
"""
from datetime import date, time
from typing import Iterable

from sqlalchemy import Column, Date, DateTime, Integer, MetaData, String, Table, Time, and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.working_hours import DoctorWorkingHour

_meta = MetaData()

slots = Table(
    "doctor_availability_slots", _meta,
    Column("id", Integer, primary_key=True), Column("provider_id", Integer), Column("doctor_id", Integer), Column("branch_id", Integer),
    Column("working_hours_id", Integer), Column("slot_date", Date), Column("start_time", Time), Column("end_time", Time),
    Column("status", String(20)), Column("consultation_mode", String(20)), Column("updated_at", DateTime(timezone=True)),
    Column("blocked_by_exception_id", Integer),
    schema="booking_ai",
)
appointments = Table(
    "appointments", _meta,
    Column("appointment_id", Integer, key="id", primary_key=True), Column("provider_id", Integer), Column("appointment_reference", String(40)), Column("slot_id", Integer),
    Column("doctor_id", Integer), Column("branch_id", Integer), Column("scheduled_date", Date), Column("start_time", Time), Column("end_time", Time),
    Column("status", String(20)), Column("patient_id", Integer), Column("service_id", Integer), Column("phone", String(30)),
    schema="booking_ai",
)
lab_appointments = Table("appointments", MetaData(), Column("provider_id", Integer), Column("appointment_reference", String(40)), Column("lab_slot_id", Integer),
                         schema="booking_ai")
lab_slots = Table("lab_availability_slots", _meta, Column("id", Integer, primary_key=True), Column("provider_id", Integer), Column("branch_id", Integer),
                  schema="booking_ai")

AVAILABLE = "available"
BLOCKED = "blocked"
BOOKED = "booked"
HELD = "held"


class StaffAvailabilityRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    # ---- views (read only) ------------------------------------------------------------------------------------------------------------
    def list_working_hours(self, *, provider_id: int, branch_ids: Iterable[int] | None, doctor_id: int | None, branch_id: int | None,
                           day_of_week: int | None) -> list[DoctorWorkingHour]:
        query = select(DoctorWorkingHour).where(DoctorWorkingHour.provider_id == provider_id)
        if branch_ids is not None:
            query = query.where(DoctorWorkingHour.branch_id.in_(list(branch_ids)))
        if doctor_id is not None:
            query = query.where(DoctorWorkingHour.doctor_id == doctor_id)
        if branch_id is not None:
            query = query.where(DoctorWorkingHour.branch_id == branch_id)
        if day_of_week is not None:
            query = query.where(DoctorWorkingHour.day_of_week == day_of_week)
        return list(self.session.scalars(query.order_by(DoctorWorkingHour.doctor_id, DoctorWorkingHour.day_of_week, DoctorWorkingHour.start_time)))

    def working_hours_row(self, *, provider_id: int, row_id: int) -> DoctorWorkingHour | None:
        return self.session.scalar(select(DoctorWorkingHour).where(DoctorWorkingHour.provider_id == provider_id, DoctorWorkingHour.id == row_id))

    def list_slots(self, *, provider_id: int, branch_ids: Iterable[int] | None, branch_id: int | None, doctor_id: int | None, date_from: date,
                   date_to: date, status: str | None, limit: int) -> list[dict]:
        query = select(slots.c.id, slots.c.doctor_id, slots.c.branch_id, slots.c.slot_date, slots.c.start_time, slots.c.end_time, slots.c.status,
                       slots.c.consultation_mode).where(slots.c.provider_id == provider_id, slots.c.slot_date >= date_from, slots.c.slot_date <= date_to)
        if branch_ids is not None:
            query = query.where(slots.c.branch_id.in_(list(branch_ids)))
        if branch_id is not None:
            query = query.where(slots.c.branch_id == branch_id)
        if doctor_id is not None:
            query = query.where(slots.c.doctor_id == doctor_id)
        if status is not None:
            query = query.where(slots.c.status == status)
        rows = self.session.execute(query.order_by(slots.c.slot_date, slots.c.start_time, slots.c.doctor_id).limit(limit)).mappings().all()
        return [dict(row) for row in rows]

    def impact_of_working_hours(self, *, provider_id: int, working_hours_id: int, from_date: date) -> dict[str, int]:
        """Slots generated from these hours, from ``from_date`` on, by status: what a change of the hours would NOT move."""
        rows = self.session.execute(
            select(slots.c.status, func.count()).where(slots.c.provider_id == provider_id, slots.c.working_hours_id == working_hours_id,
                                                       slots.c.slot_date >= from_date).group_by(slots.c.status)).all()
        return {status: int(count) for status, count in rows}

    # ---- branch lookups used to scope the shared booking routes ------------------------------------------------------------------------
    def slot_branch(self, *, provider_id: int, slot_id: int) -> int | None:
        return self.session.scalar(select(slots.c.branch_id).where(slots.c.provider_id == provider_id, slots.c.id == slot_id))

    def new_slot_branch(self, *, provider_id: int, reference: str, slot_id: int) -> int | None:
        """The branch of the time an appointment is moved to: a lab slot for a laboratory appointment, else a doctor's slot."""
        lab = self.session.scalar(select(lab_appointments.c.lab_slot_id).where(
            lab_appointments.c.provider_id == provider_id, lab_appointments.c.appointment_reference == reference)) is not None
        return self.session.scalar(select(lab_slots.c.branch_id).where(lab_slots.c.provider_id == provider_id, lab_slots.c.id == slot_id)) if lab \
            else self.slot_branch(provider_id=provider_id, slot_id=slot_id)

    def appointment_branch(self, *, provider_id: int, reference: str) -> int | None:
        return self.session.scalar(select(appointments.c.branch_id).where(appointments.c.provider_id == provider_id,
                                                                          appointments.c.appointment_reference == reference))

    def branches_of_references(self, *, provider_id: int, references: list[str]) -> dict[str, int]:
        if not references:
            return {}
        rows = self.session.execute(select(appointments.c.appointment_reference, appointments.c.branch_id).where(
            appointments.c.provider_id == provider_id, appointments.c.appointment_reference.in_(references))).all()
        return {reference: branch for reference, branch in rows}

    # ---- changes: the matching rows are locked, then exactly those are changed --------------------------------------------------------
    def _ids_for_change(self, conditions: list) -> list[int]:
        query = select(slots.c.id).where(*conditions).order_by(slots.c.id).with_hint(slots, "WITH (UPDLOCK, HOLDLOCK)", "mssql")
        return [row[0] for row in self.session.execute(query)]

    def _set_status(self, ids: list[int], conditions: list, status: str) -> list[int]:
        if ids:
            self.session.execute(update(slots).where(slots.c.id.in_(ids), *conditions).values(status=status, updated_at=func.sysutcdatetime())
                                 .execution_options(synchronize_session=False))
        return ids

    def block_slots(self, *, provider_id: int, slot_ids: list[int], branch_ids: Iterable[int] | None, from_date: date) -> list[int]:
        """available -> blocked for exactly these slots (inside the granted branches, today or later). Returns the ids really changed."""
        conditions = [slots.c.provider_id == provider_id, slots.c.id.in_(slot_ids), slots.c.status == AVAILABLE, slots.c.slot_date >= from_date]
        if branch_ids is not None:
            conditions.append(slots.c.branch_id.in_(list(branch_ids)))
        return self._set_status(self._ids_for_change(conditions), conditions, BLOCKED)

    def unblock_slots(self, *, provider_id: int, slot_ids: list[int], branch_ids: Iterable[int] | None, from_date: date) -> list[int]:
        """blocked -> available, only for slots that still fit the doctor's hours and are not held back by a recorded exception."""
        from app.repositories.slot_rules_repository import SlotRulesRepository

        conditions = [slots.c.provider_id == provider_id, slots.c.id.in_(slot_ids), slots.c.status == BLOCKED, slots.c.slot_date >= from_date,
                      slots.c.blocked_by_exception_id.is_(None)]
        if branch_ids is not None:
            conditions.append(slots.c.branch_id.in_(list(branch_ids)))
        rules = SlotRulesRepository(self.session)
        ids = [slot_id for slot_id in self._ids_for_change(conditions) if rules.can_be_available(provider_id=provider_id, slot_id=slot_id)]
        return self._set_status(ids, conditions, AVAILABLE)

    def block_doctor_window(self, *, provider_id: int, doctor_id: int, branch_id: int, date_from: date, date_to: date,
                            start_time: time | None, end_time: time | None) -> list[int]:
        """Every FREE slot of the doctor in the branch, inside the date range and (optionally) overlapping the time window."""
        conditions = [slots.c.provider_id == provider_id, slots.c.doctor_id == doctor_id, slots.c.branch_id == branch_id,
                      slots.c.slot_date >= date_from, slots.c.slot_date <= date_to, slots.c.status == AVAILABLE]
        if start_time is not None and end_time is not None:
            conditions += [slots.c.start_time < end_time, slots.c.end_time > start_time]
        return self._set_status(self._ids_for_change(conditions), conditions, BLOCKED)

    # ---- reports about what was NOT changed ---------------------------------------------------------------------------------------------
    def slot_states(self, *, provider_id: int, slot_ids: list[int], branch_ids: Iterable[int] | None) -> dict[int, tuple[str, date]]:
        query = select(slots.c.id, slots.c.status, slots.c.slot_date).where(slots.c.provider_id == provider_id, slots.c.id.in_(slot_ids))
        if branch_ids is not None:
            query = query.where(slots.c.branch_id.in_(list(branch_ids)))
        return {row[0]: (row[1], row[2]) for row in self.session.execute(query).all()}

    def doctor_window_not_changed(self, *, provider_id: int, doctor_id: int, branch_id: int, date_from: date, date_to: date,
                                  start_time: time | None, end_time: time | None) -> tuple[list[dict], int]:
        """(appointments that keep their slot, number of held slots left alone) in the same window. Patients' data is never read."""
        conditions = [slots.c.provider_id == provider_id, slots.c.doctor_id == doctor_id, slots.c.branch_id == branch_id,
                      slots.c.slot_date >= date_from, slots.c.slot_date <= date_to]
        if start_time is not None and end_time is not None:
            conditions += [slots.c.start_time < end_time, slots.c.end_time > start_time]
        booked = self.session.execute(
            select(appointments.c.appointment_reference, slots.c.id.label("slot_id"), slots.c.slot_date.label("scheduled_date"), slots.c.start_time, slots.c.end_time)
            .select_from(slots.join(appointments, and_(appointments.c.slot_id == slots.c.id, appointments.c.provider_id == slots.c.provider_id)))
            .where(and_(*conditions), slots.c.status == BOOKED, or_(appointments.c.status.is_(None), appointments.c.status != "cancelled"))
            .order_by(slots.c.slot_date, slots.c.start_time)).mappings().all()
        held = self.session.scalar(select(func.count()).select_from(slots).where(and_(*conditions), slots.c.status == HELD)) or 0
        return [dict(row) for row in booked], int(held)