"""The provider chat API (POST /api/v1/ai/chat, and line = "provider" of the channel route) on the Global Booking Agent.

The route has already verified the caller's service credential and the provider it names; this module opens that provider's line
(medmind.engine.discovery.session.line), runs one Global turn and answers in the API's own shape, which does not change.

  * the conversation belongs to (provider, channel, the caller's session id): the same id at another provider is another conversation;
  * the turn may search, book, move and cancel at this provider only;
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from app.schemas.ai_chat import AIChatRequest, AIChatResponse
from medmind.engine.discovery.replies.doctor import conversation_language
from medmind.engine.discovery.session.context import DisplayedProvider
from medmind.engine.discovery.session.line import ProviderLine
from medmind.engine.discovery.turn.pipeline import emergency_answer
from medmind.engine.knowledge import answer_provider_knowledge       # the provider's own published texts, kept per tenant; loaded at start-up
from medmind.state.store import StateUnavailable

logger = logging.getLogger("uvicorn.error")

_OPERATION = {"book": "book_appointment", "cancel": "cancel_appointment", "reschedule": "reschedule_appointment"}


# ------------------------------------------------------------------ the caller's session -> the Global session (server side only)
class ChannelSessions:
    """Which conversation a call or a message thread belongs to. Component 3: kept with the conversations, so the next message of a call
    may arrive at another worker, or after a restart, and still continue it."""

    def __init__(self, records=None) -> None:
        from medmind.state.records import MemoryRecords

        self._records = records if records is not None else MemoryRecords()

    @property
    def records(self):
        return self._records

    async def get(self, key: tuple[str, str, str], store, *, fresh: bool = False) -> tuple[str, bool]:
        """(Global session id, whether it was created now). Kept as long as an idle Global session lives."""
        ttl = float(os.getenv("GLOBAL_SESSION_TTL_SECONDS", "7200") or 7200)
        name = json.dumps(key)
        found = None if fresh else await self._records.get("channel", name)
        if found is None:
            session_id = await store.create_global_session()
            if fresh:
                await self._records.put("channel", name, session_id, int(ttl))
                return session_id, True
            if await self._records.put_once("channel", name, session_id, int(ttl)):
                return session_id, True
            found = await self._records.get("channel", name)      # another worker opened this call's conversation a moment ago
            await store.clear_global_session(session_id=session_id)
            if found is None:
                raise StateUnavailable("the conversation of this call could not be kept")
        await self._records.put("channel", name, found, int(ttl))
        return found, False


def channel_sessions(request: Request) -> ChannelSessions:
    kept = getattr(request.app.state, "medmind_channel_sessions", None)
    if kept is None:
        from medmind.state.records import build_records

        kept = ChannelSessions(build_records())
        request.app.state.medmind_channel_sessions = kept
    return kept


# ------------------------------------------------------------------ one turn of a provider's line
def _knowledge_of(tenant_key: str):
    async def published(message: str, language: str) -> str | None:
        found = await answer_provider_knowledge(tenant_id=tenant_key, query=message, language=language)
        return found.answer if found.supported and found.answer else None

    return published


def line_for(provider: Any) -> ProviderLine:
    """From the verified provider row, never from the request."""
    return ProviderLine(tenant_key=provider.tenant_key, knowledge=_knowledge_of(provider.tenant_key), entry=DisplayedProvider(
        position=1, shown_number=1, provider_id=str(provider.id), provider_name=provider.name, provider_name_ar=getattr(provider, "name_ar", None),
        org_type=provider.org_type, sector_type=getattr(provider, "sector_type", None)))


def _unavailable(reply: str | None = None) -> HTTPException:
    return HTTPException(status_code=503, detail={"code": "AI_AGENT_UNAVAILABLE", "message": "The booking assistant could not process the request right now.",
                                                  **({"reply": reply} if reply else {})})


async def provider_line_turn(*, payload: AIChatRequest, request: Request, provider: Any) -> AIChatResponse:
    from app.api.routers import global_ai

    store = getattr(request.app.state, "medmind_global_state_store", None)
    if store is None:
        raise _unavailable()
    request.state.global_line = line_for(provider)
    request.state.global_channel = payload.channel
    request.state.global_allowed_tenants = frozenset({provider.tenant_key})       # the bridge books, moves and cancels only there
    service = await global_ai.get_global_discovery_service(request)
    service.line = request.state.global_line

    key = (f"line:{provider.tenant_key}", payload.channel, payload.session_id)
    answer, session_id = None, None
    for fresh in (False, True):
        try:
            session_id, _ = await channel_sessions(request).get(key, store, fresh=fresh)
        except Exception as exc:  # noqa: BLE001 - whatever stops the conversation from opening, an emergency is still answered
            urgent = emergency_answer(payload.message)
            if urgent is not None:
                logger.warning("ai_line_safety_without_session error_type=%s", type(exc).__name__)
                return AIChatResponse(session_id=payload.session_id, stage="new", intent="safety", route="safety_guard", **urgent)
            raise _unavailable() from exc
        try:
            answer = await global_ai.global_chat_body(payload=global_ai.GlobalChatRequest(session_id=session_id, message=payload.message),
                                                      service=service, request=request, x_tenant_id=None)
            break
        except HTTPException as exc:
            if exc.status_code == 404 and not fresh:                              # it expired: the conversation goes on in a new one
                continue
            if exc.status_code in (404, 500, 503):
                raise _unavailable() from exc
            raise
    if isinstance(answer, JSONResponse):
        raise _unavailable(json.loads(bytes(answer.body)).get("reply"))
    return await _in_the_api_shape(answer, payload=payload, request=request, store=store, session_id=session_id)


async def _in_the_api_shape(answer: Any, *, payload: AIChatRequest, request: Request, store: Any, session_id: str) -> AIChatResponse:
    said = getattr(request.state, "global_channel_result", None) or {}
    try:
        context, _ = await store.get_global_context(session_id=session_id)
    except Exception:  # noqa: BLE001 - the answer is ready; only its description is shorter
        context = None
    handoff = answer.handoff or {}
    stage = said.get("stage") or handoff.get("stage") or "new"
    link = getattr(context, "handoff", None)
    operation = _OPERATION.get(link.operation) if link is not None else None
    urgent = str(said.get("response_type") or "").startswith("safety_")
    return AIChatResponse(
        session_id=payload.session_id, reply=answer.reply, stage=stage, intent="safety" if urgent else operation or ("medical_information" if answer.agent != "booking" else None),
        language=said.get("language") or getattr(context, "conversation_language", None) or conversation_language(payload.message),
        awaiting_confirmation=bool(link is not None and stage.endswith("_confirmation")), appointment_reference=said.get("appointment_reference"),
        operation_type=operation, response_type=said.get("response_type") or answer.response_type, route="safety_guard" if urgent else "global",
        agent=answer.agent, sources=answer.sources, suggested_actions=answer.suggested_actions, booking_progress=answer.booking_progress)
