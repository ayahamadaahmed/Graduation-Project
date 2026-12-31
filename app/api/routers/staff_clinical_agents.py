"""The five supporting agents of an APPROVED note: care-plan, follow-up, referral, patient-instructions, coding-suggestions. OFF with the note routes
(CLINICAL_NOTES_ENABLED, CLINICAL_NOTES_WORKFLOW_ENABLED) and until CLINICAL_NOTES_APPROVAL_ENABLED.

    POST …/notes/{note_id}/agents/{agent}/draft                  clinical_notes.generate   make the draft(s); asked again, the existing ones
    GET  …/notes/{note_id}/agents/{agent}                        clinical_notes.view       this note's records, newest revision of each
    GET  …/notes/{note_id}/agents/coding-suggestions/search?q=   clinical_notes.view       look a code up in the clinic's own reference
    POST …/notes/{note_id}/agents/referral/create                clinical_notes.approve    a referral the doctor writes; a draft like any other
    POST …/notes/{note_id}/agents/{agent}/{record_id}/{action}   clinical_notes.approve    the doctor's edit or decision

Every change needs an ``Idempotency-Key`` header (8 to 64 characters) and the revision the doctor was looking at. Nothing here sends anything to anyone."""
from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app.api.routers.staff_clinical_notes import (CurrentSettings, Db, Policy, _audit, _bound, _handle, _llm, _not_implemented, _SanitizedRoute,
                                                  clinical_notes_gate)
from app.api.trust import ProtectedContext
from app.clinical_notes.identity import new_request_id
from app.core.ids import EntityIdPath
from app.security.permissions import CLINICAL_NOTES_APPROVE, CLINICAL_NOTES_GENERATE, CLINICAL_NOTES_VIEW

Agent = Literal["care-plan", "follow-up", "referral", "patient-instructions", "coding-suggestions"]
_BASE = "/api/v1/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/agents"
_S_DRAFT = ProtectedContext("POST", _BASE + "/{agent}/draft")
_S_LIST = ProtectedContext("GET", _BASE + "/{agent}")
_S_SEARCH = ProtectedContext("GET", _BASE + "/coding-suggestions/search")
_S_CREATE = ProtectedContext("POST", _BASE + "/referral/create")
_S_ACT = ProtectedContext("POST", _BASE + "/{agent}/{record_id}/{action}")

# agent -> (module of its request models, the decision model, the edit model, the decisions offered here)
_ACTIONS = {
    "care-plan": ("care_plan", "CarePlanDecisionRequest", "EditCarePlanRequest", ("approve", "discard", "withdraw")),
    "follow-up": ("follow_up", "FollowUpDecisionRequest", "EditFollowUpRequest", ("accept", "dismiss", "complete", "cancel")),
    "referral": ("referral", "ReferralDecisionRequest", "EditReferralRequest", ("approve", "discard", "cancel")),
    "patient-instructions": ("patient_instructions", "InstructionDecisionRequest", "EditInstructionsRequest", ("approve", "discard", "withdraw")),
    "coding-suggestions": ("coding", "CodingDecisionRequest", "EditCodingRequest", ("confirm", "discard", "withdraw")),
}


_KEYS = {"care-plan": ("care_plan_id",), "follow-up": ("item_id",), "referral": ("referral_id",), "patient-instructions": ("instruction_id",),
         "coding-suggestions": ("set_id",)}


def _agents_gate(settings: CurrentSettings) -> None:
    if not settings.clinical_notes_workflow_enabled or not settings.clinical_notes_approval_enabled:
        _not_implemented()


router = APIRouter(prefix="/staff/clinical-notes/consultations/{consultation_id}/notes/{note_id}/agents", tags=["staff clinical agents"],
                   dependencies=[Depends(clinical_notes_gate)], route_class=_SanitizedRoute)
Key = Annotated[str, Header(alias="Idempotency-Key", max_length=64)]


def _open(db: Any, settings: Any, request: Request, auth: Any, policy: str, consultation_id: int, code: str, agent: str, llm: Any = None) -> tuple:
    """(proven consultation, reviewer context, the agent's service)."""
    from app.api.routers import staff_clinical_notes
    from app.clinical_notes.agents_service import agent_context, build_service
    from app.clinical_notes.coding_reference import CodingReferenceUnavailable

    bound = _bound(db, settings, request, auth, policy, consultation_id, code)
    try:
        service = build_service(agent, staff_clinical_notes.SessionLocal, bound, llm=llm)
    except CodingReferenceUnavailable:
        raise HTTPException(status_code=503, detail={"code": "CODING_REFERENCE_UNAVAILABLE", "message": "No diagnosis-code list is configured."}) from None
    return bound, agent_context(bound.resolved, auth.scope, new_request_id()), service


def _model(agent: str, name: str) -> Any:
    from app.clinical_notes.runtime_paths import ensure_clinical_notes_on_path

    ensure_clinical_notes_on_path()
    return getattr(__import__("medscribe.domain." + _ACTIONS[agent][0], fromlist=["x"]), name)


def _view(record: Any) -> dict:
    return {**record.model_dump(mode="json"), "revision": record.revision}


async def _of_note(service: Any, ctx: Any, agent: str, note_id: str) -> list:
    if agent == "patient-instructions":
        return [r for r in await service.list_mine(ctx) if r.note_id == note_id]
    return await service.list_for_note(ctx, note_id)


@router.get("/coding-suggestions/search")
def search_codes(consultation_id: EntityIdPath, note_id: str, request: Request, auth: _S_SEARCH, db: Db, policy: Policy, settings: CurrentSettings,
                 q: Annotated[str, Query(min_length=2, max_length=100)]) -> dict:
    _agents_gate(settings)

    def work():
        _b, ctx, service = _open(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_VIEW, "coding-suggestions")
        return {"codes": [h.model_dump(mode="json") for h in asyncio.run(service.search_reference(ctx, q))]}
    return _handle(db, work)


@router.get("/{agent}")
def list_records(consultation_id: EntityIdPath, note_id: str, agent: Agent, request: Request, auth: _S_LIST, db: Db, policy: Policy,
                 settings: CurrentSettings) -> dict:
    _agents_gate(settings)

    def work():
        bound, ctx, service = _open(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_VIEW, agent)
        records = asyncio.run(_of_note(service, ctx, agent, note_id))
        _audit(db, auth, bound, f"clinical_agent.{agent}.list", note_id, read=True)
        return {"records": [_view(r) for r in records]}
    return _handle(db, work)


@router.post("/{agent}/draft")
def draft_records(consultation_id: EntityIdPath, note_id: str, agent: Agent, request: Request, auth: _S_DRAFT, db: Db, policy: Policy,
                  settings: CurrentSettings, body: Optional[dict] = None) -> dict:
    """``patient-instructions`` needs ``{"care_plan_id": "…", "language": "ar" | "en"}`` (an approved care plan of this note); the others take no body."""
    _agents_gate(settings)

    def work():
        body_ = body or {}
        if agent != "patient-instructions" and body_:
            raise HTTPException(status_code=422, detail={"code": "INVALID_REQUEST", "message": "The request is not valid."})
        llm = _llm(settings)[0] if agent == "follow-up" else None             # the only one that asks a model; its proposals cite the approved note
        bound, ctx, service = _open(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_GENERATE, agent, llm)

        async def go():
            if agent == "patient-instructions":
                plan = body_.get("care_plan_id")
                language = _model(agent, "DraftInstructionsRequest").model_validate({"language": body_.get("language")}).language
                if set(body_) != {"care_plan_id", "language"} or not isinstance(plan, str):
                    raise HTTPException(status_code=422, detail={"code": "INVALID_REQUEST", "message": "The request is not valid."})
                result = await service.draft(ctx, plan, language)
            elif agent == "follow-up":
                result = await service.propose(ctx, note_id)
            else:
                result = await service.draft(ctx, note_id)
            return result, await _of_note(service, ctx, agent, note_id)
        result, records = asyncio.run(go())
        _audit(db, auth, bound, f"clinical_agent.{agent}.draft", note_id)
        return {"created": int(result.created), "records": [_view(r) for r in records]}
    return _handle(db, work)


@router.post("/referral/create")
def create_referral(consultation_id: EntityIdPath, note_id: str, request: Request, body: dict, auth: _S_CREATE, db: Db, policy: Policy,
                    settings: CurrentSettings, idempotency_key: Key) -> dict:
    _agents_gate(settings)

    def work():
        bound, ctx, service = _open(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_APPROVE, "referral")
        record = asyncio.run(service.create(ctx, note_id, _model("referral", "CreateReferralRequest").model_validate(body), idempotency_key=idempotency_key))
        _audit(db, auth, bound, "clinical_agent.referral.create", record.referral_id)
        return {"record": _view(record)}
    return _handle(db, work)


@router.post("/{agent}/{record_id}/{action}")
def act_on_record(consultation_id: EntityIdPath, note_id: str, agent: Agent, record_id: str, action: str, request: Request, body: dict, auth: _S_ACT,
                  db: Db, policy: Policy, settings: CurrentSettings, idempotency_key: Key) -> dict:
    _agents_gate(settings)

    def work():
        _module, decision, edit, offered = _ACTIONS[agent]
        if action != "edit" and action not in offered:
            raise HTTPException(status_code=404, detail={"code": "ACTION_NOT_OFFERED", "message": "This action is not available."})
        bound, ctx, service = _open(db, settings, request, auth, policy, consultation_id, CLINICAL_NOTES_APPROVE, agent)
        req = _model(agent, edit if action == "edit" else decision).model_validate(body)

        async def go():
            if not any(record_id in (getattr(r, k, None) for k in _KEYS[agent])
                       and r.note_id == note_id for r in await _of_note(service, ctx, agent, note_id)):
                raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "Record not found."})
            return await getattr(service, action)(ctx, record_id, req, idempotency_key=idempotency_key)
        record = asyncio.run(go())
        _audit(db, auth, bound, f"clinical_agent.{agent}.{action}", record_id)
        return {"record": _view(record)}
    return _handle(db, work)
