"""Appointments of one provider by the PHONE that is associated with each appointment (the contact phone verified when it was booked).

This is how a patient who proved control of a phone finds, and only finds, the appointments tied to that phone. A national ID plays no
part here. Every query (but ``provider_of`` and ``providers_of``, which answer with provider ids only) carries ``provider_id`` (the provider of the verified credential) and the exact normalized phone; only upcoming,
active appointments are visible. Read only: nothing here writes.
"""
from datetime import date
from typing import Any

from sqlalchemy import MetaData, Column, Integer, String, Table, and_, bindparam, func, select, text
from sqlalchemy.orm import Session

from app.models.patient import Patient
from app.models.provider import Provider
from app.repositories.staff_availability_repository import appointments, lab_appointments

ACTIVE_STATUSES = ("pending", "confirmed")

_meta = MetaData()
# only the display columns, read only; the real tables already exist
doctors = Table("doctors", _meta, Column("id", Integer, primary_key=True), Column("full_name_ar", String), Column("full_name_en", String), schema="booking_ai")
services = Table("services", _meta, Column("id", Integer, primary_key=True), Column("name_ar", String), Column("name_en", String), schema="booking_ai")
branches = Table("branches", _meta, Column("id", Integer, primary_key=True), Column("name_ar", String), Column("name_en", String), schema="booking_ai")


class PhoneAppointmentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _upcoming(self, provider_id: int, phone: str, from_date: date, statuses: tuple[str, ...] = ACTIVE_STATUSES):
        return and_(appointments.c.provider_id == provider_id, appointments.c.phone == phone, appointments.c.status.in_(statuses),
                    appointments.c.scheduled_date >= from_date)

    def has_upcoming_for_phone(self, *, provider_id: int, phone: str, from_date: date) -> bool:
        return self.session.scalar(select(appointments.c.id).where(self._upcoming(provider_id, phone, from_date)).limit(1)) is not None

    def provider_of(self, *, reference: str, phone: str, from_date: date) -> int | None:
        """The place of the ONE current appointment that has this number AND this mobile, at an active, verified provider; None when there is none, or more than
        one. The only question here without a provider: it answers with the provider's id and nothing of the appointment, and only the server uses it, to send
        that provider's own code to that same mobile (app/api/global_handoff_bridge.place_of_booking)."""
        eligible = select(Provider.id).where(Provider.is_active == 1, Provider.verification_status == "verified")
        found = self.session.scalars(select(appointments.c.provider_id).where(
            appointments.c.provider_id.in_(eligible), appointments.c.appointment_reference == reference, appointments.c.phone == phone,
            appointments.c.status.in_(ACTIVE_STATUSES), appointments.c.scheduled_date >= from_date).limit(2)).all()
        return int(found[0]) if len(found) == 1 else None

    def providers_of(self, *, phone: str, provider_ids: list[int], from_date: date) -> list[int]:
        """Of ``provider_ids``, those where this mobile has a current appointment, the nearest first. Ids only: before the code nothing else is read."""
        if not provider_ids:
            return []
        first = func.min(appointments.c.scheduled_date)
        eligible = select(Provider.id).where(Provider.id.in_(provider_ids), Provider.is_active == 1, Provider.verification_status == "verified")
        found = self.session.execute(select(appointments.c.provider_id, first).where(
            appointments.c.provider_id.in_(eligible), appointments.c.phone == phone, appointments.c.status.in_(ACTIVE_STATUSES),
            appointments.c.scheduled_date >= from_date).group_by(appointments.c.provider_id).order_by(first, appointments.c.provider_id)).all()
        return [int(row[0]) for row in found]

    def people(self, patient_ids: list[int]) -> dict[int, tuple[str, str]]:
        """(keyed hash of the national ID, own mobile) of these patients: to decide whose appointments they are, never to show."""
        if not patient_ids:
            return {}
        return {row[0]: (row[1], row[2]) for row in self.session.execute(select(Patient.id, Patient.national_id_hash, Patient.phone).where(Patient.id.in_(patient_ids)))}

    def patients_with(self, phone: str, limit: int = 2) -> set[int]:
        """The patients whose own record has this mobile (two are enough to know that it is shared)."""
        return set(self.session.scalars(select(Patient.id).where(Patient.phone == phone, Patient.is_active == 1).limit(limit)))

    def list_for_phone(self, *, provider_id: int, phone: str, from_date: date, limit: int = 20) -> list[dict[str, Any]]:
        query = (
            select(appointments.c.id.label("appointment_row_id"), appointments.c.patient_id, appointments.c.branch_id, appointments.c.appointment_reference, appointments.c.slot_id, appointments.c.doctor_id, appointments.c.service_id, appointments.c.scheduled_date, appointments.c.start_time, appointments.c.end_time,
                   appointments.c.status, doctors.c.full_name_ar.label("doctor_name_ar"), doctors.c.full_name_en.label("doctor_name_en"),
                   services.c.name_ar.label("service_name_ar"), services.c.name_en.label("service_name_en"),
                   branches.c.name_ar.label("branch_name_ar"), branches.c.name_en.label("branch_name_en"))
            .select_from(appointments.outerjoin(doctors, doctors.c.id == appointments.c.doctor_id).outerjoin(services, services.c.id == appointments.c.service_id)
                         .outerjoin(branches, branches.c.id == appointments.c.branch_id))
            .where(self._upcoming(provider_id, phone, from_date))
            .order_by(appointments.c.scheduled_date, appointments.c.start_time).limit(limit)
        )
        rows = [dict(row) for row in self.session.execute(query).mappings()]
        self._add_lab_details(provider_id, rows)
        return rows

    def _add_lab_details(self, provider_id: int, rows: list[dict[str, Any]]) -> None:
        """Read only: the laboratory, its lab time and the test names of the lab bookings among ``rows`` (already limited to the
        verified phone). Names and catalog ids only."""
        by_id = {row.pop("appointment_row_id", None): row for row in rows}
        by_id.pop(None, None)
        if not by_id:
            return
        statement = text("""
            SELECT a.appointment_id, a.appointment_kind, a.lab_slot_id,
                   p.name AS provider_name, p.name_ar AS provider_name_ar,
                   s.name_ar AS test_name_ar, s.name_en AS test_name_en
            FROM booking_ai.appointments AS a
            INNER JOIN booking_ai.providers AS p ON p.id = a.provider_id
            LEFT JOIN booking_ai.lab_orders AS o ON o.appointment_id = a.appointment_id AND o.provider_id = a.provider_id
            LEFT JOIN booking_ai.lab_order_items AS i ON i.lab_order_id = o.id AND i.provider_id = o.provider_id
            LEFT JOIN booking_ai.services AS s ON s.id = i.service_id AND s.provider_id = i.provider_id
            WHERE a.provider_id = :provider_id
              AND a.appointment_kind = 'lab_test'
              AND a.appointment_id IN :appointment_ids
            ORDER BY a.appointment_id, i.service_id
        """).bindparams(bindparam("appointment_ids", expanding=True))
        for found in self.session.execute(statement, {"provider_id": provider_id, "appointment_ids": list(by_id)}).mappings():
            row = by_id.get(found["appointment_id"])
            if row is None:
                continue
            row["appointment_kind"] = found["appointment_kind"]
            row["lab_slot_id"] = found["lab_slot_id"]
            row["lab_name_ar"] = found["provider_name_ar"] or found["provider_name"]
            row["lab_name_en"] = found["provider_name"] or found["provider_name_ar"]
            if found["test_name_ar"] or found["test_name_en"]:
                row.setdefault("tests", []).append((found["test_name_ar"], found["test_name_en"]))

    def get_for_phone(self, *, provider_id: int, reference: str, phone: str, from_date: date,
                      include_cancelled: bool = False) -> dict[str, Any] | None:
        """The appointment with this reference, but ONLY if its own phone is this phone (else None: it is simply not found).
        p109: ``include_cancelled`` (a cancellation sent again with its Idempotency-Key) also finds it once cancelled, so the booking
        core can replay its own stored answer; the phone, provider and date rules are the same."""
        statuses = ACTIVE_STATUSES + ("cancelled",) if include_cancelled else ACTIVE_STATUSES
        row = self.session.execute(
            select(appointments.c.id, appointments.c.patient_id, appointments.c.appointment_reference, appointments.c.status)
            .where(self._upcoming(provider_id, phone, from_date, statuses), appointments.c.appointment_reference == reference)).mappings().first()
        return dict(row) if row else None

    def is_laboratory(self, *, provider_id: int, reference: str) -> bool:
        return self.session.scalar(select(lab_appointments.c.lab_slot_id).where(
            lab_appointments.c.provider_id == provider_id, lab_appointments.c.appointment_reference == reference)) is not None

    def encrypted_national_id(self, patient_id: int) -> bytes | None:
        return self.session.scalar(select(Patient.national_id_encrypted).where(Patient.id == patient_id))
