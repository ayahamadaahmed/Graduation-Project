"""Who may see a patient's consultation records at this provider (``clinical_notes.care_relationship``, which the row-level security asks for every row).

    a relationship OPENS by itself when a doctor opens the consultation of his own confirmed online appointment, unless that would show him records that exist
    already: then the consultation answers 409 CARE_RELATIONSHIP_APPROVAL_REQUIRED, and a Provider Admin decides:

    POST /admin/care-relationships/approve   {"appointment_id": n}                 Provider Admin (staff.manage): the appointment's doctor gets access to the patient
    POST /admin/care-relationships/end       {"doctor_id": n, "patient_id": n}     Provider Admin: ends it now
    POST /staff/care-relationships/end       {"patient_id": n}                     the doctor gives up his own

It runs out by itself 30 days after the appointment. The database decides each time (``db_doors.CareDoor``) and records every decision in the account audit log;
nothing here reads a clinical record. Off with CONSULTATION_SESSIONS_ENABLED."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from app.api.routers.staff_consultation_sessions import DB_CONTEXT, NOT_FOUND, UNAVAILABLE, Db, _SanitizedRoute, consultation_sessions_gate
from app.api.trust import ProtectedStaff
from app.clinical_notes.db_context import DbContextUnavailable
from app.clinical_notes.db_doors import CareDoor
from app.core.ids import MAX_ID

_S_APPROVE = ProtectedStaff("POST", "/api/v1/admin/care-relationships/approve")
_S_ADMIN_END = ProtectedStaff("POST", "/api/v1/admin/care-relationships/end")
_S_END = ProtectedStaff("POST", "/api/v1/staff/care-relationships/end")
router = APIRouter(tags=["care relationships"], dependencies=[Depends(consultation_sessions_gate)], route_class=_SanitizedRoute)
Id = Annotated[int, Field(gt=0, le=MAX_ID, strict=True)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApproveBody(_Body):
    appointment_id: Id


class PatientBody(_Body):
    patient_id: Id


class EndBody(PatientBody):
    doctor_id: Id


def _answer(work) -> dict:
    try:
        outcome = work()
    except DbContextUnavailable:
        raise HTTPException(status_code=503, detail=DB_CONTEXT) from None
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from None
    if outcome == "refused":
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return {"outcome": outcome}


@router.post("/admin/care-relationships/approve")
def approve(body: ApproveBody, staff: _S_APPROVE, db: Db) -> dict:
    return _answer(lambda: CareDoor(db, staff).approve(body.appointment_id))


@router.post("/admin/care-relationships/end")
def end_for_doctor(body: EndBody, staff: _S_ADMIN_END, db: Db) -> dict:
    return _answer(lambda: CareDoor(db, staff).end(doctor_id=body.doctor_id, patient_id=body.patient_id))


@router.post("/staff/care-relationships/end")
def end_own(body: PatientBody, staff: _S_END, db: Db) -> dict:
    return _answer(lambda: CareDoor(db, staff).end(doctor_id=staff.doctor_id, patient_id=body.patient_id))
