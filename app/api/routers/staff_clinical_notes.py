"""Clinical-note routes. OFF unless CLINICAL_NOTES_ENABLED and CLINICAL_NOTES_WORKFLOW_ENABLED.

    POST /staff/clinical-notes/consultations/{consultation_id}/start                         clinical_notes.generate   a SOAP draft from the consented transcript
    GET  /staff/clinical-notes/consultations/{consultation_id}/notes                         clinical_notes.view
    GET  /staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}               clinical_notes.view
    POST /staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/edit          clinical_notes.edit       a NEW version by the doctor
    POST /staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/speakers      clinical_notes.generate   who spoke some segments: the draft is made again
    POST /staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/approve       clinical_notes.approve    ALSO needs CLINICAL_NOTES_APPROVAL_ENABLED
    POST /staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/reject        clinical_notes.approve

Locks (any ONE keeps a route off):
  1. the route registry (class B, doctor role, one clinical_notes permission each);
  2. ``CLINICAL_NOTES_ENABLED`` (default false): every route answers the same 404 CLINICAL_NOTES_DISABLED BEFORE authentication;
  3. ``CLINICAL_NOTES_WORKFLOW_ENABLED`` (default false): with the first flag on and this one off, a handler only authenticates and authorizes and then
     answers 501 CLINICAL_NOTES_NOT_IMPLEMENTED, exactly as the B1.1 stubs did. No workflow, no query, no model.
Approval has its own lock (CLINICAL_NOTES_APPROVAL_ENABLED); the database accepts status 'approved' only with a clinician as the last actor.

Nothing here adds a rule: the doctor and the consultation are proven by the H4b resolver for THIS request; the review rules are the Clinical Notes
folder's ``ReviewService``; storage is the B3 SQL store. Errors are fixed codes and PHI-free messages; no request body is echoed.
"""
from __future__ import annotations

import asyncio
from typing import Annotated, Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routers.staff_consultation_sessions import DB_CONTEXT, IDENTITY_REFUSED, INVALID, NOT_FOUND, UNAVAILABLE
from app.api.trust import ProtectedContext, get_trust_policy
from app.clinical_notes import clinical_audit
from app.clinical_notes.binding import ConsultationRefused
from app.clinical_notes.consultation_sessions import ConsultationSessionService, SessionStateRefused
from app.clinical_notes.identity import IdentityRefused, new_request_id
from app.core.config import Settings, get_settings
from app.core.ids import EntityIdPath
from app.clinical_notes.db_context import ClinicalSession as SessionLocal, DbContextUnavailable, get_clinical_db
from app.security.permissions import CLINICAL_NOTES_APPROVE, CLINICAL_NOTES_EDIT, CLINICAL_NOTES_GENERATE, CLINICAL_NOTES_VIEW

_BASE = "/api/v1/staff/clinical-notes/consultations/{consultation_id}"
_S_START = ProtectedContext("POST", _BASE + "/start")
_S_LIST = ProtectedContext("GET", _BASE + "/notes")
_S_VIEW = ProtectedContext("GET", _BASE + "/notes/{note_id}")
_S_EDIT = ProtectedContext("POST", _BASE + "/notes/{note_id}/edit")
_S_SPEAKERS = ProtectedContext("POST", _BASE + "/notes/{note_id}/speakers")
_S_APPROVE = ProtectedContext("POST", _BASE + "/notes/{note_id}/approve")
_S_REJECT = ProtectedContext("POST", _BASE + "/notes/{note_id}/reject")

DISABLED_CODE = "CLINICAL_NOTES_DISABLED"
NOT_IMPLEMENTED_CODE = "CLINICAL_NOTES_NOT_IMPLEMENTED"
_HTTP_BY_CODE = {"not_found": 404, "not_authorized": 403, "tenant_mismatch": 403, "invalid_transition": 409, "version_conflict": 409,
                 "blocking_flags_unacknowledged": 409, "chart_changed": 409, "chart_unavailable": 503, "consent_required": 403, "consent_unavailable": 503,
                 "destination_not_authorized": 422, "destination_unavailable": 503, "idempotency_conflict": 409, "already_exists": 409, "invalid_input": 422, "empty_transcript": 422, "llm_timeout": 504, "llm_unavailable": 503,
                 "llm_invalid_output": 502}


def clinical_notes_gate(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """Feature flag. Runs before the authentication dependencies of every route of this router."""
    if not settings.clinical_notes_enabled:
        raise HTTPException(status_code=404, detail={"code": DISABLED_CODE, "message": "Not found."})


class _SanitizedRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def sanitized(request: Request):
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse({"detail": INVALID}, status_code=422)

        return sanitized


router = APIRouter(prefix="/staff/clinical-notes/consultations/{consultation_id}", tags=["staff clinical notes (disabled)"],
                   dependencies=[Depends(clinical_notes_gate)], route_class=_SanitizedRoute)

Db = Annotated[Session, Depends(get_clinical_db)]
Policy = Annotated[str, Depends(get_trust_policy)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]


def _not_implemented() -> None:
    raise HTTPException(status_code=501, detail={"code": NOT_IMPLEMENTED_CODE, "message": "This operation is not available yet."})


def _models():
    """Imported late: the review models live in the Clinical Notes folder."""
    from app.clinical_notes.runtime_paths import ensure_clinical_notes_on_path

    ensure_clinical_notes_on_path()
    from medscribe.domain import review as r
    from medscribe.domain.soap import SOAPNote

    return r, SOAPNote


def _llm(settings: Settings):
    from app.clinical_notes.notes_llm import build_notes_llm

    try:
        return build_notes_llm()
    except (RuntimeError, ValueError):
        raise HTTPException(status_code=503, detail={"code": "NOTE_MODEL_UNAVAILABLE", "message": "The note model is not available."}) from None


def _service(db: Session, settings: Settings, llm=None, timeout=None):
    from app.clinical_notes.notes_service import NotesService

    return NotesService(db, SessionLocal, llm=llm, approval_enabled=settings.clinical_notes_approval_enabled, extractor_timeout_seconds=timeout)


def _bound(db, settings, request, auth, policy, consultation_id, code):
    return ConsultationSessionService(db, settings=settings).resolve(request, auth, request_id=new_request_id(), policy=policy,
                                                                     consultation_id=consultation_id, required_code=code)


def _handle(db: Session, work):
    from app.clinical_notes.notes_compat import ReviewRefused
    from app.clinical_notes.notes_service import NotesRefused

    try:
        return work()
    except HTTPException:
        raise
    except ValidationError:
        raise HTTPException(status_code=422, detail=INVALID) from None          # never an echo of the submitted note
    except ConsultationRefused:
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    except IdentityRefused:
        raise HTTPException(status_code=403, detail=IDENTITY_REFUSED) from None
    except SessionStateRefused as refused:
        raise HTTPException(status_code=409, detail={"code": refused.code, "message": "The session cannot do this now."}) from None
    except NotesRefused as refused:
        raise HTTPException(status_code=409, detail={"code": refused.code, "message": "The note cannot be made now."}) from None
    except ReviewRefused as refused:
        raise HTTPException(status_code=409 if refused.code != "consent_not_active" else 403,
                            detail={"code": refused.code.upper(), "message": "The note cannot be made now."}) from None
    except DbContextUnavailable:
        raise HTTPException(status_code=503, detail=DB_CONTEXT) from None
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from None
    except Exception as error:  # noqa: BLE001 - the Clinical Notes errors carry a PHI-free code and message by design; anything else is fixed
        code = getattr(getattr(error, "code", None), "value", None)
        if code in _HTTP_BY_CODE:
            raise HTTPException(status_code=_HTTP_BY_CODE[code], detail={"code": code.upper(), "message": getattr(error, "message", "The request failed.")}) from None
        raise HTTPException(status_code=500, detail={"code": "CLINICAL_NOTES_ERROR", "message": "The operation could not be completed."}) from None
    finally:
        try:
            db.rollback()
        except SQLAlchemyError:
            pass


def _ctx(bound, auth, request_id: Optional[str] = None):
    from app.clinical_notes.notes_service import reviewer_context

    return reviewer_context(bound.resolved, auth.scope, request_id or new_request_id())


def _audit(db: Session, auth: Any, bound: Any, action: str, note_id: Optional[str], *, read: bool = False) -> None:
    (clinical_audit.read if read else clinical_audit.wrote)(db, action=action, auth=auth, patient_id=bound.session.patient_id, resource_id=note_id)


def _draft_view(draft: Any) -> dict:
    return {"note": draft.model_dump(mode="json")}


def _list_rows(bound: Any) -> list:
    from app.clinical_notes.db_context import acting_as
    from app.clinical_notes.note_store import NoteScope, SqlNoteRepository
    from app.clinical_notes.notes_service import doctor_of

    scope = NoteScope.from_resolved(bound.resolved, consultation_session_id=bound.session.id)
    return [{**n, "updated_at": n["updated_at"].isoformat()} for n in SqlNoteRepository(acting_as(SessionLocal, doctor_of(bound)), scope).listing()]


# ============================================================================== routes
@router.post("/start")
def start_note(consultation_id: EntityIdPath, request: Request, auth: _S_START, db: Db, policy: Policy, settings: CurrentSettings) -> dict:
    if not settings.clinical_notes_workflow_enabled:
        _not_implemented()

    def work():
        bound = _bound(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_GENERATE)
        llm, timeout = _llm(settings)
        draft, created = asyncio.run(_service(db, settings, llm, timeout).start(bound, auth.scope, new_request_id()))
        _audit(db, auth, bound, "clinical_note.generate" if created else "clinical_note.view", draft.note_id, read=not created)
        out = _draft_view(draft)
        out["created"] = created                                           # false: the live note of this consultation, not a second one
        out["requires_doctor_review"] = True
        return out
    return _handle(db, work)


@router.get("/notes")
def list_notes(consultation_id: EntityIdPath, request: Request, auth: _S_LIST, db: Db, policy: Policy, settings: CurrentSettings) -> dict:
    if not settings.clinical_notes_workflow_enabled:
        _not_implemented()

    def work():
        bound = _bound(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_VIEW)
        rows = _list_rows(bound)
        _audit(db, auth, bound, "clinical_note.list", None, read=True)
        return {"notes": rows}
    return _handle(db, work)


@router.get("/notes/{note_id}")
def view_note(consultation_id: EntityIdPath, note_id: str, request: Request, auth: _S_VIEW, db: Db, policy: Policy, settings: CurrentSettings) -> dict:
    if not settings.clinical_notes_workflow_enabled:
        _not_implemented()

    def work():
        bound = _bound(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_VIEW)
        draft = asyncio.run(_service(db, settings).service(bound).get(_ctx(bound, auth), note_id))
        _audit(db, auth, bound, "clinical_note.view", note_id, read=True)
        return _draft_view(draft)
    return _handle(db, work)


@router.post("/notes/{note_id}/edit")
def edit_note(consultation_id: EntityIdPath, note_id: str, request: Request, body: dict, auth: _S_EDIT, db: Db, policy: Policy, settings: CurrentSettings) -> dict:
    if not settings.clinical_notes_workflow_enabled:
        _not_implemented()

    def work():
        r, SOAPNote = _models()
        req = r.EditNoteRequest.model_validate(body)
        bound = _bound(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_EDIT)
        draft = asyncio.run(_service(db, settings).service(bound).edit(_ctx(bound, auth), note_id, req))
        _audit(db, auth, bound, "clinical_note.edit", note_id)
        return _draft_view(draft)
    return _handle(db, work)


@router.post("/notes/{note_id}/speakers")
def correct_note_speakers(consultation_id: EntityIdPath, note_id: str, request: Request, body: dict, auth: _S_SPEAKERS, db: Db, policy: Policy,
                          settings: CurrentSettings) -> dict:
    """The doctor answers a review item: who spoke some segments. A new draft replaces this one; this one is kept in the history."""
    if not settings.clinical_notes_workflow_enabled:
        _not_implemented()

    def work():
        r, _ = _models()
        req = r.CorrectSpeakersRequest.model_validate(body)
        bound = _bound(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_GENERATE)
        llm, timeout = _llm(settings)
        draft = asyncio.run(_service(db, settings, llm, timeout).correct_speakers(bound, auth.scope, new_request_id(), note_id, req))
        _audit(db, auth, bound, "clinical_note.correct_speakers", draft.note_id)
        return _draft_view(draft)
    return _handle(db, work)


@router.post("/notes/{note_id}/approve")
def approve_note(consultation_id: EntityIdPath, note_id: str, request: Request, body: dict, auth: _S_APPROVE, db: Db, policy: Policy,
                 settings: CurrentSettings) -> dict:
    if not settings.clinical_notes_workflow_enabled:
        _not_implemented()

    def work():
        from app.clinical_notes.notes_service import NotesRefused, SessionConsentProbe

        if not settings.clinical_notes_approval_enabled:
            raise HTTPException(status_code=409, detail={"code": "APPROVAL_DISABLED", "message": "Approval is not available yet."})
        r, _ = _models()
        req = r.ApproveNoteRequest.model_validate(body)
        bound = _bound(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_APPROVE)    # the consultation is proven AGAIN here
        if not SessionConsentProbe(db, bound.session.id).allows():
            raise NotesRefused("CONSENT_NOT_ACTIVE")
        draft = asyncio.run(_service(db, settings).service(bound).approve(_ctx(bound, auth), note_id, req))
        _audit(db, auth, bound, "clinical_note.approve", note_id)
        return _draft_view(draft)
    return _handle(db, work)


@router.post("/notes/{note_id}/reject")
def reject_note(consultation_id: EntityIdPath, note_id: str, request: Request, body: dict, auth: _S_REJECT, db: Db, policy: Policy,
                settings: CurrentSettings) -> dict:
    if not settings.clinical_notes_workflow_enabled:
        _not_implemented()

    def work():
        r, _ = _models()
        req = r.RejectNoteRequest.model_validate(body)
        bound = _bound(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_APPROVE)
        draft = asyncio.run(_service(db, settings).service(bound).reject(_ctx(bound, auth), note_id, req))
        _audit(db, auth, bound, "clinical_note.reject", note_id)
        return _draft_view(draft)
    return _handle(db, work)
