"""The visit (``medical_records.ehr_encounters``) an online consultation belongs to, so an approved note sits in the patient's longitudinal record.

    link_or_create   the appointment's own visit when there is exactly one that is not cancelled; otherwise a new ``telehealth`` visit, in progress
    complete         the visit this consultation runs in: in_progress -> completed, when the session ends

A visit is an administrative record: no diagnosis, no text. Creating it must never stop a consultation: when the database refuses (a missing INSERT
permission, a stricter CHECK), the consultation goes on without a visit, the reason CLASS is logged, and the note is still found by patient and
appointment. A cancelled or another doctor's visit is never touched."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from sqlalchemy import insert, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.clinical_notes.booking_tables import appointments
from app.models.ehr_encounter import EHREncounter

logger = logging.getLogger("uvicorn.error")
TELEHEALTH = "telehealth"
_t = EHREncounter.__table__


def _reason(error: SQLAlchemyError) -> str:
    """A fixed word for the log, never the server's text. ``not_permitted``: cn2_2c was not run here; the consultation works, without a visit number."""
    text = str(getattr(error, "orig", "") or "")
    return "not_permitted" if "(229)" in text or "(230)" in text else "database_refused"


def _of_appointment(db: Session, *, provider_id: int, doctor_id: int, patient_id: int, appointment_id: int) -> list[int]:
    c = _t.c
    return [r[0] for r in db.execute(select(c.id).where(
        c.provider_id == provider_id, c.doctor_id == doctor_id, c.patient_id == patient_id, c.appointment_id == appointment_id,
        c.status != "cancelled").order_by(c.id).limit(2))]


def link_or_create(db: Session, *, provider_id: int, doctor_id: int, patient_id: int, appointment_id: int, now: datetime) -> Optional[int]:
    ids = dict(provider_id=provider_id, doctor_id=doctor_id, patient_id=patient_id, appointment_id=appointment_id)
    try:
        with db.begin_nested():
            found = _of_appointment(db, **ids)
            if len(found) == 1:
                return found[0]
            if found:
                logger.warning("consultation_encounter_not_linked reason=ambiguous")
                return None
            branch = db.execute(select(appointments.c.branch_id).where(appointments.c.id == appointment_id, appointments.c.provider_id == provider_id)).scalar()
            # inline: no OUTPUT clause, which SQL Server refuses on a table with triggers; the id is read back below
            db.execute(insert(_t).inline().values(**ids, branch_id=branch, encounter_type=TELEHEALTH, status="in_progress", started_at=now,
                                                  created_at=now, updated_at=now))
            found = _of_appointment(db, **ids)
            return found[0] if len(found) == 1 else None
    except SQLAlchemyError as error:
        logger.warning("consultation_encounter_not_created reason=%s error_type=%s", _reason(error), type(error).__name__)
        return None


def complete(db: Session, *, encounter_id: Optional[int], provider_id: int, appointment_id: int, now: datetime) -> None:
    if encounter_id is None:
        return
    c = _t.c
    try:
        with db.begin_nested():
            db.execute(update(_t).where(c.id == encounter_id, c.provider_id == provider_id, c.appointment_id == appointment_id,
                                        c.encounter_type == TELEHEALTH, c.status == "in_progress").values(status="completed", ended_at=now, updated_at=now))
    except SQLAlchemyError as error:
        logger.warning("consultation_encounter_not_completed reason=%s error_type=%s", _reason(error), type(error).__name__)
