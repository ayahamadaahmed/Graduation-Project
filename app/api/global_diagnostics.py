"""The diagnostic conversation inside the Global patient chat: no place is chosen before images are sent.

    POST /api/v1/ai/global/chat/images     images, with or without a message        -> ``images_turn``
    POST /api/v1/ai/global/chat            the rest of the same conversation        -> ``text_turn``, then the Global engine

Who it belongs to: the session the server issued (POST /ai/global/sessions), which must still be alive; nothing else opens it. There is no
tenant: none is read from the request, none is invented, and no tenant credential is used.

What it may do: read images and talk about them. Nothing is stored for a clinic here, whatever DIAGNOSTIC_CHAT_STORE says, because a stored report
belongs to a verified provider and patient; that stays with the authenticated diagnostic routes. A lab image leaves this computer only with the
operator's permission and this patient's agreement (``app.services.diagnostic_chat_service``).

Booking: a message that is not about the results goes to the Global engine in the same session, and what the engine is told is the wanted doctor,
never a result. The engine offers verified places; the one place that is booked is resolved by the server from a single-use ticket of this session
(``app.api.global_handoff_bridge``), with that place's own credentials.
"""
from __future__ import annotations

import logging
import os
from typing import Any

from fastapi import HTTPException, Request

from app.api import global_handoff_bridge
from app.api.diagnostic_turn import read_images, shown_images, technical_details
from app.core.config import get_settings
from app.services.diagnostic_chat_service import AgentReader, build_assistant
from ai_diagnostics.assistant import Reply
from ai_diagnostics.records import ConversationStore
from medmind.engine.discovery.turn.api import GlobalChatRequest, GlobalChatResponse
from medmind.engine.discovery.turn.operation import explained_beside_a_step
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.engine.discovery.turn.pipeline import emergency_answer, safety_turn
from medmind.safety.guard import EMERGENCY, SafetyAlert

logger = logging.getLogger("uvicorn.error")

MAX_FILES = 20                                              # in one form; more than DIAGNOSTIC_CHAT_MAX_IMAGES are counted, not read
_WAIT_SECONDS = 40.0
_reading = 0                                                # image messages of anonymous patients being read by this process


def switched_on() -> bool:
    return os.getenv("GLOBAL_DIAGNOSTIC_CHAT", "on").strip().lower() not in ("off", "0", "false", "no")


def _at_once() -> int:
    try:
        return min(max(int(os.getenv("GLOBAL_DIAGNOSTIC_AT_ONCE") or 4), 1), 50)
    except ValueError:
        return 4


def key_of(session_id: str) -> str:
    return ConversationStore.key("global-patient-chat", session_id)


def _assistant(request: Request):
    client = getattr(request.app.state, "medmind_diagnostic_agent_client", None)
    if client is None:
        return None
    return build_assistant(request.app.state, AgentReader(client), max_bytes=get_settings().diagnostic_max_upload_bytes)


async def _context(request: Request, session_id: str) -> Any:
    """The live session's own context; 404 for a session this server did not issue or that has ended."""
    store = getattr(request.app.state, "medmind_global_state_store", None)
    if store is None:
        raise TurnRefused(status_code=503, detail="Global session service unavailable.")
    try:
        return (await store.get_global_context(session_id=session_id))[0]
    except PermissionError as exc:
        raise TurnRefused(status_code=404, detail="Global session not found.") from exc


async def _turn(request: Request, assistant: Any, session_id: str, message: str, images=()) -> Reply | None:
    """One message of this conversation at a time, in every worker (the session store's lock). None: the one before is still running."""
    async with request.app.state.medmind_global_state_store.turn("global-diagnostic:" + session_id, timeout=_WAIT_SECONDS) as owned:
        return await assistant.turn(key_of(session_id), message, images) if owned else None


def _busy(session_id: str, language: str) -> GlobalChatResponse:
    return GlobalChatResponse(session_id=session_id, action="clarify", providers=[], applied_filters=[], pending_filters=[],
                              reply="I am still working on your previous message. Please wait a few seconds and send it again." if language == "en" else "لسه بشتغل على الرسالة اللي فاتت. ممكن الرسالة تاني بعد ثواني؟")


async def _answer(request: Request, session_id: str, context: Any, said: Reply, *, technical: bool = False) -> GlobalChatResponse:
    """The reply in the Global chat's own shape. An open booking stays as it is: ``handoff`` and ``booking_progress`` say so,
    not the text."""
    link, pending = getattr(context, "handoff", None), getattr(context, "pending_question", None)
    request.state.global_channel_result = {"language": said.language, "stage": None, "response_type": f"diagnostic_{said.kind}"}
    logger.info("global_diagnostic_chat kind=%s images=%d explained=%d writer=%s total_ms=%s", said.kind, len(said.images), sum(s.status == "explained" for s in said.images), said.writer,
                said.timings_ms.get("total"))
    answer = GlobalChatResponse(
        session_id=session_id, action="answer", reply=said.text, providers=[], applied_filters=[], pending_filters=[], agent="diagnostics", response_type=f"diagnostic_{said.kind}",
        sources=[{"title": name, "reviewed": bool(said.sources_reviewed)} for name in said.sources], booking_progress={"in_progress": link is not None or pending is not None},
        diagnostic={"images": [i.model_dump(exclude={"attachment_id", "report_id"}) for i in shown_images(said)], "waiting_for": said.waiting_for, "technical": technical_details(said, technical)})
    if link is not None:
        await explained_beside_a_step(request.app.state.medmind_global_state_store, session_id)
        return answer.model_copy(update={"handoff": {"active": True, "stage": await _stage_of(request, link)}})
    return answer


async def _stage_of(request: Request, link: Any) -> str | None:
    try:
        operations = await global_handoff_bridge.operations(request, link)
        state = await operations.state_store.get(link.provider_session_id) if operations is not None else None
        return getattr(state, "stage", None)
    except Exception as exc:  # noqa: BLE001 - the answer is ready; the step itself is untouched
        logger.warning("global_diagnostic_step_unread error_type=%s", type(exc).__name__)
        return None


async def _emergency(request: Request, session_id: str, message: str) -> GlobalChatResponse:
    """An emergency only the image conversation's own rules see: the Global chat's one answer to it, which also stops an open booking step, so that a later
    "yes" confirms nothing."""
    return await safety_turn(alert=SafetyAlert(EMERGENCY, "diagnostic_guard"), payload=GlobalChatRequest(session_id=session_id, message=message), request=request, x_tenant_id=None)


# ------------------------------------------------------------------------------------------------ the two turns
async def text_turn(payload: GlobalChatRequest, request: Request, x_tenant_id: str | None) -> tuple[GlobalChatResponse | None, GlobalChatRequest]:
    """(the answer, or None when the message is the Global engine's; the message the engine gets). A session that never had an image is not touched, and
    whatever goes wrong here never stops the booking conversation."""
    if x_tenant_id is not None or not switched_on():
        return None, payload
    session_id = payload.session_id
    try:
        assistant = _assistant(request)
        if assistant is None or not await assistant.store.known(key_of(session_id)):
            return None, payload
        context = await _context(request, session_id)
        if emergency_answer(payload.message) is not None:
            await assistant.left(key_of(session_id))
            return None, payload                                            # the engine's own safety answer
        said = await _turn(request, assistant, session_id, payload.message)
        if said is None:
            return _busy(session_id, getattr(context, "conversation_language", None) or "ar"), payload
        if said.kind == "handover":
            return None, payload.model_copy(update={"message": said.handed})
        if said.urgent:
            await assistant.left(key_of(session_id))
            return await _emergency(request, session_id, payload.message), payload
        return await _answer(request, session_id, context, said), payload
    except TurnRefused:
        return None, payload                                                # an ended session: the engine says so
    except Exception as exc:  # noqa: BLE001
        logger.warning("global_diagnostic_text_skipped error_type=%s", type(exc).__name__)
        return None, payload


async def images_turn(*, session_id: str, message: str, uploads: list, technical: bool, request: Request) -> tuple[GlobalChatResponse | None, str]:
    """(the answer, or None with the message for the Global engine: an emergency)."""
    global _reading
    context = await _context(request, session_id)
    assistant = _assistant(request)
    if message and emergency_answer(message) is not None:                   # the engine's own safety answer, before any image is read
        if assistant is not None:
            await assistant.left(key_of(session_id))
        return None, message
    if assistant is None or not switched_on():
        raise HTTPException(503, {"code": "DIAGNOSTIC_AGENT_UNAVAILABLE", "message": "Images cannot be read here right now."})
    if _reading >= _at_once():
        raise HTTPException(503, {"code": "DIAGNOSTICS_BUSY", "message": "Too many images are being read. Please try again shortly."}, headers={"Retry-After": "10"})
    _reading += 1
    try:
        images = await read_images(uploads, get_settings().diagnostic_max_upload_bytes)
        said = await _turn(request, assistant, session_id, message, images)
    finally:
        _reading -= 1
    if said is None:
        return _busy(session_id, getattr(context, "conversation_language", None) or "ar"), message
    if said.kind == "handover":
        return None, said.handed or message
    if said.urgent:
        await assistant.left(key_of(session_id))
        return await _emergency(request, session_id, message), message
    return await _answer(request, session_id, context, said, technical=technical), message
