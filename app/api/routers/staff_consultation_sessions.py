"""H4c: the doctor's HTTP API for PERSISTENT consultation sessions (H4b). OFF unless CONSULTATION_SESSIONS_ENABLED.

    POST /staff/consultation-sessions                                   clinical_notes.generate   open a session for a proven consultation
    POST /staff/consultation-sessions/lookup                            clinical_notes.view       the caller's sessions of one consultation
    GET  /staff/consultation-sessions/{consultation_id}                 clinical_notes.view       one of the caller's own sessions
    POST /staff/consultation-sessions/{consultation_id}/doctor-consent  clinical_notes.generate   the doctor's recording acknowledgement / stop
    POST /staff/consultation-sessions/{consultation_id}/close           clinical_notes.generate   close or fail it (compare-and-set on revision)

These are NOT the clinical-note routes: ``POST /staff/clinical-notes/consultations/{consultation_id}/start`` stays reserved for SOAP note
generation and the six B1.1 stubs are untouched. Nothing here records audio, transcribes, generates or approves a note.

Locks (any ONE keeps a route off):
  1. the route registry (class B, doctor role, one clinical_notes permission each);
  2. ``CONSULTATION_SESSIONS_ENABLED`` (default false): while false every route answers the same 404 CONSULTATION_SESSIONS_DISABLED BEFORE
     authentication (a router dependency); the start-up check refuses it on without ``CLINICAL_NOTES_ENABLED`` (enforce policy, development/test);
  3. the H4b service refuses unless ``CLINICAL_NOTES_ENABLED`` is true and the trust policy is ``enforce`` (B1.2 ``build_note_identity``).

Security (no rule is added here; everything is the existing chain):
  * the caller is the verified staff credential of the trust layer (``ProtectedContext``): doctor role and the route's permission from the registry;
    the SAME ``AuthContext`` object the trust layer stored on the request is handed to the H4b service, which proves it again (B1.2);
  * the consultation is proven by the B1.3 resolver on every call that uses it: provider (tenant), doctor, patient, appointment, optional
    encounter, branch grant and the appointment's eligibility; H4b adds the confirmed-ONLINE rule and one open session per appointment;
  * a session is only ever read for the verified provider AND doctor; another doctor's, another provider's or a missing session is the same
    404 CONSULTATION_NOT_FOUND;
  * recording is authorized (``recording_authorized``) only while BOTH the doctor's and the patient's consent are active, the session is open and
    the appointment is still a confirmed online one (H4b ``evaluate_consent``). A doctor's credential never records the patient's consent: that is
    the patient's own route (``consultation_room``: the portal account or the verified phone);
  * ``close`` answers ``closing`` while the notes agent writes down what was said before the end, then the session becomes ``closed`` by itself;
  * errors are fixed codes and messages: no id, no name, no phone, no tenant, no SQL text, no echo of the request (validation errors included).
"""
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.trust import ProtectedContext, get_trust_policy
from app.clinical_notes.binding import ConsultationRefused
from app.clinical_notes.consultation_sessions import ConsultationSessionService, SessionStateRefused
from app.clinical_notes.consultation_store import (ConsultationSessionRecord, ConsultationSessionRepository, evaluate_consent,
                                                   latest_for_role)
from app.clinical_notes.identity import IdentityRefused, new_request_id
from app.core.config import Settings, get_settings
from app.clinical_notes.db_context import DbContextUnavailable, get_clinical_db
from app.clinical_notes import clinical_audit
from app.clinical_notes.agent_leases import AgentLeaseRepository
from app.core.ids import EntityId, EntityIdPath
from app.security.permissions import CLINICAL_NOTES_VIEW

BASE = "/api/v1/staff/consultation-sessions"
OPEN = BASE
LOOKUP = BASE + "/lookup"
VIEW = BASE + "/{consultation_id}"
DOCTOR_CONSENT = BASE + "/{consultation_id}/doctor-consent"
CLOSE = BASE + "/{consultation_id}/close"

_OPEN = ProtectedContext("POST", OPEN)
_LOOKUP = ProtectedContext("POST", LOOKUP)
_VIEW = ProtectedContext("GET", VIEW)
_DOCTOR_CONSENT = ProtectedContext("POST", DOCTOR_CONSENT)
_CLOSE = ProtectedContext("POST", CLOSE)

DISABLED_CODE = "CONSULTATION_SESSIONS_DISABLED"
NOT_FOUND = {"code": "CONSULTATION_NOT_FOUND", "message": "Consultation not found."}
IDENTITY_REFUSED = {"code": "CLINICAL_IDENTITY_REFUSED", "message": "This request cannot be used for clinical documentation."}
INVALID = {"code": "INVALID_REQUEST", "message": "The request is not valid."}
DB_CONTEXT = {"code": "DB_CONTEXT_NOT_CONFIGURED", "message": "This service is not set up to read clinical records yet."}
UNAVAILABLE = {"code": "CONSULTATION_SESSIONS_UNAVAILABLE", "message": "The operation could not be completed."}
STATE_MESSAGES = {
    "SESSION_ALREADY_OPEN": "This consultation already has an open session.",
    "SESSION_NOT_OPEN": "This session is not open.",
    "SESSION_CHANGED": "This session changed; read it again.",
    "CONSENT_CHANGED": "The consent changed; read the session again.",
    "APPOINTMENT_NOT_CONFIRMED": "Only a confirmed appointment can be recorded.",
    "APPOINTMENT_NOT_ONLINE": "Only an online consultation can be recorded.",
    "APPOINTMENT_NOT_FOUND": "Consultation not found.",
    "CARE_RELATIONSHIP_APPROVAL_REQUIRED": "This patient has earlier records here. A Provider Admin must approve your access first.",
    "CLOCK_BEFORE_SESSION": "The server clock is before the session start.",
}


class _SanitizedRoute(APIRoute):
    """A request that does not validate gets one fixed 422: FastAPI's default answer would echo the submitted values (ids) back."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def sanitized(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse({"detail": INVALID}, status_code=422)

        return sanitized


def consultation_sessions_gate(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """Feature flag. Runs before the authentication dependency of every route of this router."""
    if not settings.consultation_sessions_enabled:
        raise HTTPException(status_code=404, detail={"code": DISABLED_CODE, "message": "Not found."})


router = APIRouter(prefix="/staff/consultation-sessions", tags=["staff consultation sessions (disabled)"],
                   dependencies=[Depends(consultation_sessions_gate)], route_class=_SanitizedRoute)


# ===================================================================== bodies (no free text is accepted anywhere)
class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OpenBody(_Body):
    appointment_id: EntityId
    patient_id: EntityId
    encounter_id: Optional[EntityId] = None


class LookupBody(_Body):
    appointment_id: EntityId
    patient_id: EntityId


class DoctorConsentBody(_Body):
    action: Literal["granted", "withdrawn"]


class CloseBody(_Body):
    expected_revision: int = Field(strict=True, ge=1, le=1_000_000)       # strict: "1" is not a revision
    outcome: Literal["closed", "failed"] = "closed"


# ===================================================================== answers
def _consent_state(rows: list, role: str) -> str:
    row = latest_for_role(rows, role)
    return "none" if row is None else row.action


def _agent_state(db: Session, record: ConsultationSessionRecord) -> str:
    """none | starting | running | released | failed | lost (its worker stopped answering; another one takes over)."""
    lease = AgentLeaseRepository(db).get(record.id)
    if lease is None:
        return "none"
    return lease.state if lease.released or lease.live(datetime.now(timezone.utc)) else "lost"


def _view(db: Session, record: ConsultationSessionRecord) -> dict:
    """What the owning doctor sees: no patient id, no tenant, no transcript reference, no consent row id."""
    repo = ConsultationSessionRepository(db)
    rows = repo.consents(record.id)
    state = evaluate_consent(rows, session_open=record.is_open, appointment_recordable=repo.appointment_recordable(record))
    return {
        "consultation_id": record.id,
        "appointment_id": record.appointment_id,
        "agent": _agent_state(db, record),
        "status": record.status,
        "revision": record.revision,
        "has_encounter": record.encounter_id is not None,
        "opened_at": record.opened_at.isoformat(),
        "closed_at": None if record.closed_at is None else record.closed_at.isoformat(),
        "consent": {"doctor": _consent_state(rows, "doctor"), "patient": _consent_state(rows, "patient"),
                    "recording_authorized": state.active},
    }


def _run(db: Session, work):
    """Run one service call; map every refusal to a fixed answer. The database session is always left without an open transaction."""
    try:
        return work()
    except ConsultationRefused:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    except IdentityRefused:
        raise HTTPException(status_code=403, detail=IDENTITY_REFUSED) from None
    except SessionStateRefused as refused:
        code = refused.code if refused.code in STATE_MESSAGES else "SESSION_STATE_REFUSED"
        if code == "APPOINTMENT_NOT_FOUND":
            raise HTTPException(status_code=404, detail=NOT_FOUND) from None
        raise HTTPException(status_code=409, detail={"code": code, "message": STATE_MESSAGES.get(code, "The session cannot do this now.")}) from None
    except DbContextUnavailable:
        raise HTTPException(status_code=503, detail=DB_CONTEXT) from None
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from None
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail=INVALID) from None
    finally:
        try:
            db.rollback()
        except SQLAlchemyError:
            pass


def _service(db: Session, settings: Settings) -> ConsultationSessionService:
    return ConsultationSessionService(db, settings=settings)


def _owned(db: Session, auth: Any, consultation_id: EntityIdPath) -> ConsultationSessionRecord:
    """The caller's own session, read again after a change (the service already proved ownership in the same request)."""
    record = ConsultationSessionRepository(db).get_owned(consultation_id=consultation_id, provider_id=auth.provider.id,
                                                         doctor_id=auth.staff.doctor_id)
    if record is None:
        raise ConsultationRefused("session_not_found")
    return record


Db = Annotated[Session, Depends(get_clinical_db)]
Policy = Annotated[str, Depends(get_trust_policy)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]


# ===================================================================== routes
@router.post("", status_code=201)
def open_session(request: Request, body: OpenBody, auth: _OPEN, db: Db, policy: Policy, settings: CurrentSettings) -> dict:
    def work():
        bound = _service(db, settings).open(request, auth, request_id=new_request_id(), policy=policy, patient_id=body.patient_id,
                                            appointment_id=body.appointment_id, encounter_id=body.encounter_id)
        clinical_audit.wrote(db, action="consultation.open", auth=auth, patient_id=body.patient_id, resource_type="consultation",
                             resource_id=str(bound.session.id))
        return _view(db, bound.session)
    return _run(db, work)


@router.post("/lookup")
def lookup_sessions(request: Request, body: LookupBody, auth: _LOOKUP, db: Db, policy: Policy, settings: CurrentSettings) -> dict:
    def work():
        records = _service(db, settings).list_for_appointment(request, auth, request_id=new_request_id(), policy=policy,
                                                              patient_id=body.patient_id, appointment_id=body.appointment_id,
                                                              required_code=CLINICAL_NOTES_VIEW)
        return {"sessions": [_view(db, r) for r in records]}
    return _run(db, work)


@router.get("/{consultation_id}")
def view_session(consultation_id: EntityIdPath, request: Request, auth: _VIEW, db: Db, policy: Policy, settings: CurrentSettings) -> dict:
    def work():
        bound = _service(db, settings).resolve(request, auth, request_id=new_request_id(), policy=policy, consultation_id=consultation_id,
                                               required_code=CLINICAL_NOTES_VIEW)
        return _view(db, bound.session)
    return _run(db, work)


@router.post("/{consultation_id}/doctor-consent")
def doctor_consent(consultation_id: EntityIdPath, request: Request, body: DoctorConsentBody, auth: _DOCTOR_CONSENT, db: Db, policy: Policy,
                   settings: CurrentSettings) -> dict:
    def work():
        _service(db, settings).doctor_consent(request, auth, request_id=new_request_id(), policy=policy, consultation_id=consultation_id,
                                              action=body.action)
        record = _owned(db, auth, consultation_id)
        clinical_audit.wrote(db, action=f"consultation.doctor_consent_{body.action}", auth=auth, patient_id=record.patient_id,
                             resource_type="consultation", resource_id=str(record.id))
        return _view(db, record)
    return _run(db, work)


@router.post("/{consultation_id}/close")
def close_session(consultation_id: EntityIdPath, request: Request, body: CloseBody, auth: _CLOSE, db: Db, policy: Policy,
                  settings: CurrentSettings) -> dict:
    def work():
        record = _service(db, settings).finish(request, auth, request_id=new_request_id(), policy=policy, consultation_id=consultation_id,
                                               expected_revision=body.expected_revision, status=body.outcome)
        clinical_audit.wrote(db, action="consultation.close", auth=auth, patient_id=record.patient_id, resource_type="consultation",
                             resource_id=str(record.id))
        if settings.consultation_room_enabled and record.closed_at is not None:
            # the room is over: every join grant of the session ends now; never blocks the close itself. While the session is ``closing`` the agent's
            # host does it, once the last words (whose speaker is known through the grant) are stored. No new token is issued either way
            from app.clinical_notes.join_grants import JoinGrantRepository

            try:
                JoinGrantRepository(db).revoke_all(consultation_session_id=record.id, now=datetime.now(timezone.utc))
                db.commit()
            except SQLAlchemyError:
                db.rollback()
        return _view(db, record)
    return _run(db, work)
