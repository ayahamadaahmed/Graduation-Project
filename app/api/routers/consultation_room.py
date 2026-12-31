"""MedMind online consultation, LiveKit side. OFF unless CONSULTATION_ROOM_ENABLED.

  Doctor (verified staff, doctor role, the route's clinical_notes permission):
    POST /staff/consultation-sessions/{consultation_id}/room-token                          generate   a LiveKit token for the doctor's own session
    GET  /staff/consultation-sessions/{consultation_id}/transcript                          view       the consented transcript + its completeness
    POST /staff/consultation-sessions/{consultation_id}/transcript/{utterance_seq}/correct  generate   the doctor fixes a speaker or the text (a new row)
  Patient (the Backend's existing service credential + VERIFIED-PHONE credential carrying ``join_consultation``):
    POST /patient-consultations/{consultation_id}/room-token                                a LiveKit token for the patient of THIS consultation
    POST /patient-consultations/{consultation_id}/consent                                   the patient's own consent or withdrawal
    POST /patient-consultations/{consultation_id}/state                                     is the session open, who has consented
  Patient PORTAL (the patient's own signed-in account; no service credential ever reaches a browser):
    GET  /patient/consultations                                                             this patient's sessions that are open now
    GET  /patient/consultations/{consultation_id}                                           the same state as above
    POST /patient/consultations/{consultation_id}/room-token | /consent                     the same rules as above, for the session's own patient

Locks (any ONE keeps a route off): (1) the route registry; (2) CONSULTATION_ROOM_ENABLED
(default false) answers one 404 BEFORE authentication; (3) the H4b service proofs (clinical-notes identity, resolver, phone hash) still run on every call.
No rule is added here: who is the doctor / the patient is decided by ``ConsultationSessionService``. Errors are fixed codes: no id, no name, no phone, no
text in any answer or log. Joining a room authorizes NOTHING else: audio is processed only after both consents (the agent's consent gate).
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routers.staff_consultation_sessions import DB_CONTEXT, INVALID, NOT_FOUND, STATE_MESSAGES, IDENTITY_REFUSED, UNAVAILABLE
from app.api.trust import ProtectedContext, get_trust_policy
from app.api.account_dependencies import CurrentPatientAccount
from app.clinical_notes import clinical_audit, speaker_review
from app.clinical_notes.binding import ConsultationRefused
from app.clinical_notes.consultation_sessions import ConsultationSessionService, SessionStateRefused
from app.clinical_notes.consultation_store import ConsultationSessionRepository, evaluate_consent, latest_for_role
from app.clinical_notes.identity import IdentityRefused, new_request_id
from app.clinical_notes.room_access import RoomAccessService
from app.clinical_notes.transcript_store import TranscriptRefused, TranscriptRepository
from app.core.config import Settings, get_settings
from app.core.ids import EntityIdPath
from app.clinical_notes.db_context import DbContextUnavailable, get_clinical_db
from app.security.permissions import CLINICAL_NOTES_GENERATE, CLINICAL_NOTES_VIEW
from app.security.role_access import role_permissions

API = "/api/v1"
STAFF_BASE = API + "/staff/consultation-sessions/{consultation_id}"
STAFF_TOKEN = STAFF_BASE + "/room-token"
STAFF_TRANSCRIPT = STAFF_BASE + "/transcript"
STAFF_CORRECT = STAFF_BASE + "/transcript/{utterance_seq}/correct"
PATIENT_BASE = API + "/patient-consultations/{consultation_id}"
PATIENT_TOKEN = PATIENT_BASE + "/room-token"
PATIENT_CONSENT = PATIENT_BASE + "/consent"
PATIENT_STATE = PATIENT_BASE + "/state"

_S_TOKEN = ProtectedContext("POST", STAFF_TOKEN)
_S_TRANSCRIPT = ProtectedContext("GET", STAFF_TRANSCRIPT)
_S_CORRECT = ProtectedContext("POST", STAFF_CORRECT)
_P_TOKEN = ProtectedContext("POST", PATIENT_TOKEN)
_P_CONSENT = ProtectedContext("POST", PATIENT_CONSENT)
_P_STATE = ProtectedContext("POST", PATIENT_STATE)

DISABLED_CODE = "CONSULTATION_ROOM_DISABLED"
ROOM_UNAVAILABLE = {"code": "ROOM_UNAVAILABLE", "message": "The consultation room is not available."}
EXTRA_MESSAGES = {"OUTSIDE_WINDOW": "The consultation room is not open at this time.", "GRANT_HOLDER_CHANGED": "The room access cannot be issued.",
                  "APPOINTMENT_NOT_ONLINE_CONFIRMED": "Only a confirmed online appointment has a room."}


class _SanitizedRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def sanitized(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse({"detail": INVALID}, status_code=422)

        return sanitized


def room_gate(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if not settings.consultation_room_enabled:
        raise HTTPException(status_code=404, detail={"code": DISABLED_CODE, "message": "Not found."})


staff_router = APIRouter(prefix="/staff/consultation-sessions/{consultation_id}", tags=["consultation room (disabled)"], dependencies=[Depends(room_gate)],
                         route_class=_SanitizedRoute)
patient_router = APIRouter(prefix="/patient-consultations/{consultation_id}", tags=["consultation room (disabled)"], dependencies=[Depends(room_gate)],
                           route_class=_SanitizedRoute)

Db = Annotated[Session, Depends(get_clinical_db)]
Policy = Annotated[str, Depends(get_trust_policy)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConsentBody(_Body):
    action: Literal["granted", "withdrawn"]


class CorrectBody(_Body):
    role: Optional[Literal["doctor", "patient", "mixed"]] = None          # mixed: two people speak in this line; nobody is named
    text: Optional[str] = Field(default=None, min_length=1, max_length=4000)


def _run(db: Session, work):
    try:
        return work()
    except ConsultationRefused:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    except IdentityRefused:
        raise HTTPException(status_code=403, detail=IDENTITY_REFUSED) from None
    except SessionStateRefused as refused:
        known = {**STATE_MESSAGES, **EXTRA_MESSAGES}
        code = refused.code if refused.code in known else "SESSION_STATE_REFUSED"
        if code == "APPOINTMENT_NOT_FOUND":
            raise HTTPException(status_code=404, detail=NOT_FOUND) from None
        raise HTTPException(status_code=409, detail={"code": code, "message": known.get(code, "The session cannot do this now.")}) from None
    except TranscriptRefused as refused:
        raise HTTPException(status_code=422, detail={"code": refused.code, "message": "The change is not valid."}) from None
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


def room_token_issuer(settings: Settings):
    """The token signer. Imported late: the LiveKit engine lives in the Clinical Notes folder."""
    from app.clinical_notes.runtime_paths import ensure_clinical_notes_on_path

    ensure_clinical_notes_on_path()
    from medscribe_livekit.engine.contracts import JoinGrant
    from medscribe_livekit.engine.room_tokens import LiveKitTokenIssuer

    if settings.livekit_api_key is None or settings.livekit_api_secret is None:
        raise HTTPException(status_code=503, detail=ROOM_UNAVAILABLE)
    issuer = LiveKitTokenIssuer(settings.livekit_api_key.get_secret_value(), settings.livekit_api_secret.get_secret_value())

    def issue(grant, room: str, now):
        return issuer.issue(JoinGrant(grant.grant_id, "-", grant.role, grant.medmind_ref, grant.assurance, grant.expires_at), room, now)
    return issue


def _rooms(db: Session, settings: Settings) -> RoomAccessService:
    return RoomAccessService(db, sessions=ConsultationSessionService(db, settings=settings), issue_token=room_token_issuer(settings),
                             ws_url=settings.livekit_ws_url)


def _join_answer(join) -> dict:
    return {"role": join.role, "room": join.room, "ws_url": join.ws_url, "token": join.token, "expires_at": join.expires_at.isoformat(),
            "agent_notice": "A Clinical Notes AI assistant joins this call. It listens and transcribes ONLY after the doctor and the patient have both consented."}


def _consent_view(db: Session, record, rows=None) -> dict:
    """``rows``: the consent history when it was read through the patient's door; otherwise it is read as the doctor ``db`` acts for."""
    repo = ConsultationSessionRepository(db)
    rows = repo.consents(record.id) if rows is None else rows
    state = evaluate_consent(rows, session_open=record.is_open, appointment_recordable=repo.appointment_recordable(record))

    def of(role):
        r = latest_for_role(rows, role)
        return "none" if r is None else r.action
    return {"status": record.status, "doctor": of("doctor"), "patient": of("patient"), "recording_authorized": state.active}


# ============================================================ doctor
@staff_router.post("/room-token")
def doctor_room_token(consultation_id: EntityIdPath, request: Request, auth: _S_TOKEN, db: Db, policy: Policy, settings: CurrentSettings) -> dict:
    def work():
        svc = ConsultationSessionService(db, settings=settings)
        bound = svc.resolve(request, auth, request_id=new_request_id(), policy=policy, consultation_id=consultation_id,
                            required_code=CLINICAL_NOTES_GENERATE)
        join = _rooms(db, settings).doctor_join(bound)
        clinical_audit.wrote(db, action="consultation.room_token", auth=auth, patient_id=bound.session.patient_id, resource_type="consultation",
                             resource_id=str(consultation_id))
        return _join_answer(join)
    return _run(db, work)


@staff_router.get("/transcript")
def doctor_transcript(consultation_id: EntityIdPath, request: Request, auth: _S_TRANSCRIPT, db: Db, policy: Policy, settings: CurrentSettings) -> dict:
    def work():
        bound = ConsultationSessionService(db, settings=settings).resolve(request, auth, request_id=new_request_id(), policy=policy,
                                                                          consultation_id=consultation_id, required_code=CLINICAL_NOTES_VIEW)
        repo = TranscriptRepository(db)
        lines = repo.lines(bound.session.id)
        clinical_audit.read(db, action="consultation.transcript.view", auth=auth, patient_id=bound.session.patient_id, resource_type="consultation",
                            resource_id=str(consultation_id))
        return {"consent": _consent_view(db, bound.session), "completeness": repo.status(bound.session.id),
                "lines": [{"utterance_seq": l.utterance_seq, "start_ms": l.start_ms, "end_ms": l.end_ms, "text": l.text, "speaker": l.role or "unknown",
                           "speaker_status": "confirmed_by_doctor" if l.speaker_confirmed_by_doctor else l.status,
                           "speaker_method": l.method, "unknown_reason": l.reason, "text_edited": l.text_edited,
                           "possible_speaker_change": speaker_review.patient_voice_in(l.text, l.role)} for l in lines]}
    return _run(db, work)


@staff_router.post("/transcript/{utterance_seq}/correct")
def doctor_correct(consultation_id: EntityIdPath, utterance_seq: int, request: Request, body: CorrectBody, auth: _S_CORRECT, db: Db, policy: Policy,
                   settings: CurrentSettings) -> dict:
    def work():
        bound = ConsultationSessionService(db, settings=settings).resolve(request, auth, request_id=new_request_id(), policy=policy,
                                                                          consultation_id=consultation_id, required_code=CLINICAL_NOTES_GENERATE)
        TranscriptRepository(db).correct(bound.session.id, utterance_seq=utterance_seq, doctor_id=bound.session.doctor_id, role=body.role, text=body.text)
        db.commit()
        clinical_audit.wrote(db, action="consultation.transcript.correct", auth=auth, patient_id=bound.session.patient_id, resource_type="consultation",
                             resource_id=f"{consultation_id}:{utterance_seq}")
        return {"corrected": True}
    return _run(db, work)


# ============================================================ patient
def _patient(auth: Any):
    if auth.patient is None:
        raise HTTPException(status_code=403, detail={"code": "PATIENT_CREDENTIAL_REQUIRED", "message": "A verified patient credential is required."})
    return auth.patient


def _patient_joins(db: Session, settings: Settings, patient: Any, consultation_id: EntityIdPath, **who: Any) -> dict:
    join = _rooms(db, settings).patient_join(patient, consultation_id=consultation_id)
    record = ConsultationSessionService(db, settings=settings).patient_session(patient, consultation_id=consultation_id)
    clinical_audit.wrote(db, action="consultation.room_token", patient_id=record.patient_id, provider_id=record.provider_id, resource_type="consultation",
                         resource_id=str(consultation_id), **who)
    return _join_answer(join)


def _patient_view(db: Session, settings: Settings, patient: Any, consultation_id: EntityIdPath) -> tuple:
    from app.clinical_notes.consultation_store import _consent_record

    door, record = ConsultationSessionService(db, settings=settings).patient_access(patient, consultation_id=consultation_id)
    return record, _consent_view(db, record, [_consent_record(c) for c in door.consents(record.id)])


def _patient_consents(db: Session, settings: Settings, patient: Any, consultation_id: EntityIdPath, action: str, **who: Any) -> dict:
    svc = ConsultationSessionService(db, settings=settings)
    svc.patient_consent(patient, consultation_id=consultation_id, action=action)
    record, view = _patient_view(db, settings, patient, consultation_id)
    clinical_audit.wrote(db, action=f"consultation.patient_consent_{action}", patient_id=record.patient_id, provider_id=record.provider_id,
                         resource_type="consultation", resource_id=str(consultation_id), **who)
    return view


@patient_router.post("/room-token")
def patient_room_token(consultation_id: EntityIdPath, auth: _P_TOKEN, db: Db, settings: CurrentSettings) -> dict:
    return _run(db, lambda: _patient_joins(db, settings, _patient(auth), consultation_id, auth=auth))


@patient_router.post("/consent")
def patient_consent(consultation_id: EntityIdPath, body: ConsentBody, auth: _P_CONSENT, db: Db, settings: CurrentSettings) -> dict:
    def work():
        return _patient_consents(db, settings, _patient(auth), consultation_id, body.action, auth=auth)
    return _run(db, work)


@patient_router.post("/state")
def patient_state(consultation_id: EntityIdPath, auth: _P_STATE, db: Db, settings: CurrentSettings) -> dict:
    return _run(db, lambda: _patient_view(db, settings, _patient(auth), consultation_id)[1])


# ============================================================ patient portal (class C: a signed-in patient account, own consultations only)
portal_router = APIRouter(prefix="/patient/consultations", tags=["patient consultations"], dependencies=[Depends(room_gate)], route_class=_SanitizedRoute)


def _portal(account: tuple, db: Session):
    """The verified account claims. The patient id is the one in the token; no route takes a patient id."""
    if "patients.read" not in role_permissions(db, "patient"):
        raise HTTPException(status_code=403, detail={"code": "PERMISSION_DENIED", "message": "This account may not read this."})
    return account[1]


@portal_router.get("")
def my_consultations(account: CurrentPatientAccount, db: Db, settings: CurrentSettings) -> dict:
    def work():
        me = _portal(account, db)
        return {"consultations": [{"consultation_id": r.id, "appointment_id": r.appointment_id, "provider_id": r.provider_id,
                                   "opened_at": r.opened_at.isoformat(), **_consent_view(db, r, consents)}
                                  for r, consents in ConsultationSessionService(db, settings=settings).open_for_patient(me)]}
    return _run(db, work)


@portal_router.get("/{consultation_id}")
def my_consultation(consultation_id: EntityIdPath, account: CurrentPatientAccount, db: Db, settings: CurrentSettings) -> dict:
    return _run(db, lambda: _patient_view(db, settings, _portal(account, db), consultation_id)[1])


@portal_router.post("/{consultation_id}/room-token")
def my_room_token(consultation_id: EntityIdPath, account: CurrentPatientAccount, db: Db, settings: CurrentSettings) -> dict:
    def work():
        me = _portal(account, db)
        return _patient_joins(db, settings, me, consultation_id, account=me.patient_id)
    return _run(db, work)


@portal_router.post("/{consultation_id}/consent")
def my_consent(consultation_id: EntityIdPath, body: ConsentBody, account: CurrentPatientAccount, db: Db, settings: CurrentSettings) -> dict:
    def work():
        me = _portal(account, db)
        return _patient_consents(db, settings, me, consultation_id, body.action, account=me.patient_id)
    return _run(db, work)
