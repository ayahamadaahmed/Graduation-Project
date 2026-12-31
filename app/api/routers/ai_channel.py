"""The one authenticated entry of the phone, WhatsApp and mobile channels into the Global AI (no second agent, no second engine).

POST /api/v1/ai/channel/chat      service credential, scope ai:chat, header X-Tenant-ID = one of the credential's providers

  line = "all"       a MedMind number: the Global AI chat (discovery, booking, rescheduling, cancellation). Its session is created
                     and kept here for the gateway's own session id. It may search every public provider, but it books, moves or
                     cancels only at providers the credential names.
  line = "provider"  one provider's own number: exactly what POST /api/v1/ai/chat does for that provider (the same Global engine,
                     kept to that provider: app/api/ai_line.py), answered in the same shape as a MedMind number.

The answer carries what a gateway needs: reply, stage (the engine's step; "" while searching), language, response_type, the booking
reference and the provider it belongs to. The anonymous Global routes and their rate limit are unchanged.
"""
from __future__ import annotations

import json
import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from app.api.ai_line import channel_sessions
from app.api.routers import global_ai, medmind_ai
from medmind.engine.discovery.replies.doctor import conversation_language
from medmind.engine.discovery.turn.operation import open_stage
from medmind.engine.discovery.turn.pipeline import emergency_answer
from app.api.trust import ProtectedProvider, ProtectedService
from app.schemas.ai_chat import AIChatRequest
from medmind.state.store import GlobalSessionLimitError

logger = logging.getLogger("uvicorn.error")

_PROVIDER = ProtectedProvider("POST", "/api/v1/ai/channel/chat")
_SERVICE = ProtectedService("POST", "/api/v1/ai/channel/chat")

router = APIRouter(prefix="/ai/channel", tags=["ai channels"])


class ChannelChatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)       # the gateway's id of this call or chat
    message: str = Field(min_length=1, max_length=4000)
    channel: Literal["voice", "whatsapp", "mobile", "web"]
    line: Literal["all", "provider"] = "all"
    # both optional; a gateway that does not send them is answered exactly as before
    message_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")      # the same id again: the same answer, nothing done twice
    review_heard: bool = True                                    # a call: False while the whole review was not played, so no yes to it is taken

    @field_validator("session_id", "message")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be empty.")
        return value


class ChannelChatResponse(BaseModel):
    session_id: str
    line: str
    reply: str
    stage: str = ""
    intent: str | None = None
    language: str | None = None
    response_type: str | None = None
    appointment_reference: str | None = None
    provider_tenant_id: str | None = None
    message_id: str | None = None
    open_stage: str | None = None                                # the step still open beside an answer that names none ("" for no step)


def _record_session(request: Request, session_id: str, channel: str) -> None:
    from app.services.ai_conversation_recorder import SessionStarted, get_recorder, session_hash

    recorder = get_recorder()
    if not recorder.enabled:
        return
    try:
        recorder.session_started(SessionStarted(session_hash=session_hash(session_id), provider_id=None, entry_point="global_ai",
                                                channel=channel, service_name=None))
    except Exception as exc:  # noqa: BLE001 - storage never stops a call
        logger.warning("ai_storage_session_skipped error_type=%s", type(exc).__name__)


_WORKING, _MESSAGE_SECONDS = "working", 300


@router.post("/chat", response_model=ChannelChatResponse)
async def channel_chat(
    payload: ChannelChatRequest,
    request: Request,
    provider: _PROVIDER,
    principal: _SERVICE,
    global_service: global_ai.GlobalServiceDependency,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-ID")],
) -> ChannelChatResponse:
    """One message. With a ``message_id`` its answer is kept for five minutes: a gateway that lost the answer asks with the same id and gets it, or 425 while it is still
    being worked on. The id belongs to this service, channel and call, so it opens nobody else's answer."""
    request.state.global_review_heard = payload.review_heard
    if payload.message_id is None:
        return await _channel_turn(payload, request, provider, principal, global_service, x_tenant_id)
    records = channel_sessions(request).records
    name = json.dumps([principal.service, payload.channel, payload.line, x_tenant_id, payload.session_id, payload.message_id])
    try:
        first = await records.put_once("message", name, _WORKING, _MESSAGE_SECONDS)
    except Exception as exc:  # noqa: BLE001 - an emergency is answered even then; the answer carries no id, so nobody relies on it
        logger.warning("ai_channel_message_id_not_kept error_type=%s", type(exc).__name__)
        return await _channel_turn(payload, request, provider, principal, global_service, x_tenant_id)
    if not first:
        kept = await records.get("message", name)
        if kept is None or kept == _WORKING:
            raise HTTPException(status_code=425, detail="This message is still being worked on.")
        return ChannelChatResponse.model_validate_json(kept)
    try:
        answer = await _channel_turn(payload, request, provider, principal, global_service, x_tenant_id)
    except Exception:
        await records.drop("message", name)                                   # nothing to give back; a write without a known outcome is settled by the step itself
        raise
    if not isinstance(answer, ChannelChatResponse):
        await records.drop("message", name)
        return answer
    answer = answer.model_copy(update={"message_id": payload.message_id})
    try:
        await records.put("message", name, answer.model_dump_json(), _MESSAGE_SECONDS)
    except Exception as exc:  # noqa: BLE001 - what was done is done: its answer is still given now
        logger.warning("ai_channel_answer_not_kept error_type=%s", type(exc).__name__)
    return answer


async def _channel_turn(
    payload: ChannelChatRequest,
    request: Request,
    provider: Any,
    principal: Any,
    global_service: Any,
    x_tenant_id: str,
) -> ChannelChatResponse | JSONResponse:

    if payload.line == "provider":
        answer = await medmind_ai.chat(
            payload=AIChatRequest(session_id=payload.session_id, message=payload.message, channel=payload.channel),
            request=request, provider=provider, x_tenant_id=x_tenant_id,
        )
        return ChannelChatResponse(
            session_id=payload.session_id, line="provider", reply=answer.reply, stage=answer.stage, intent=answer.intent,
            language=answer.language, response_type=answer.response_type, appointment_reference=answer.appointment_reference,
            provider_tenant_id=provider.tenant_key)

    store = getattr(request.app.state, "medmind_global_state_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Global session service unavailable.")
    request.state.global_channel = payload.channel
    request.state.global_allowed_tenants = frozenset(principal.tenants)        # it books and manages only there
    key = (principal.service, payload.channel, payload.session_id)

    response = None
    for attempt in (False, True):
        try:
            session_id, created = await channel_sessions(request).get(key, store, fresh=attempt)
        except Exception as exc:  # noqa: BLE001 - an emergency is answered even when no conversation can be opened
            urgent = emergency_answer(payload.message)
            if urgent is not None:
                return ChannelChatResponse(session_id=payload.session_id, line="all", **urgent)
            if isinstance(exc, GlobalSessionLimitError):
                raise HTTPException(status_code=503, detail="The assistant is busy. Please try again shortly.") from exc
            raise
        if created:
            _record_session(request, session_id, payload.channel)
        try:
            response = await global_ai.channel_turn(
                payload=global_ai.GlobalChatRequest(session_id=session_id, message=payload.message),
                service=global_service, request=request)
            break
        except HTTPException as exc:
            if exc.status_code == 404 and exc.detail == "Global session not found." and not attempt:
                continue                                                      # it expired: the call goes on in a new one
            if exc.status_code == 409 and "cannot take" in str(exc.detail):
                language = await _language(store, session_id, payload.message)
                return ChannelChatResponse(
                    session_id=payload.session_id, line="all", language=language, response_type="place_not_on_this_line",
                    reply=("الحجز في المكان ده مش متاح من الخط ده." if language == "ar"
                           else "That place cannot be booked on this line."))
            raise

    if isinstance(response, JSONResponse):                                     # planning or the catalog is unavailable
        return response

    said = getattr(request.state, "global_channel_result", None) or {}
    handoff = response.handoff or {}
    stage = said.get("stage") or handoff.get("stage") or ""
    return ChannelChatResponse(
        session_id=payload.session_id, line="all", reply=response.reply, stage=stage, open_stage=stage or await _still_open(store, session_id, request),
        language=said.get("language") or await _language(store, session_id, payload.message),
        response_type=said.get("response_type") or (getattr(request.state, "global_medical_answer", None) or {}).get("response_type"),
        appointment_reference=said.get("appointment_reference"), provider_tenant_id=said.get("provider_tenant_id"))


async def _still_open(store, session_id: str, request: Request) -> str | None:
    try:
        return await open_stage(store, session_id, request)
    except Exception as exc:  # noqa: BLE001 - the answer itself is there
        logger.warning("ai_channel_open_step_unknown error_type=%s", type(exc).__name__)
        return None


async def _language(store, session_id: str, message: str) -> str:
    try:
        context, _ = await store.get_global_context(session_id=session_id)
    except Exception:  # noqa: BLE001
        context = None
    known = getattr(context, "conversation_language", None)
    return known or conversation_language(message)
