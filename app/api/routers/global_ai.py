"""
POST /ai/global/sessions and POST /ai/global/chat: the HTTP and authorization adapter of the Global engine.

Folder 07B-2: the Global conversation (planning, search, choices, the handover, the replies) moved to medmind.engine.discovery. What stays
here is the web side only: the routes, the per-address rate limits, the X-Tenant-ID refusal of a new session, the conversation audit
records, the start-up models given to the engine, the test-only trace switches, and how an engine outcome becomes an HTTP answer:

* TurnRefused (a status and a fixed detail)          -> HTTPException with the same status, detail and headers
* POST /ai/global/chat/images: images in the same conversation, explained by agent/ai_diagnostics (app/api/global_diagnostics.py)
* DegradedAnswer (a 503 with a patient-safe reply)   -> JSON {detail, reply, retryable[, tool_trace]} with 503 and Retry-After

Every answer is the same as before the move (tests/folder07/test_global_characterization.py).
"""
from __future__ import annotations

import logging
import os
from types import SimpleNamespace
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from app.api import global_diagnostics, global_handoff_bridge
from app.api.ai_conversation_audit import audited_ai_turn, recorded_global_session
from app.security.rate_limit import (
    BUCKET_CHAT,
    BUCKET_IMAGES,
    BUCKET_SESSIONS,
    enforce_global_ai_rate_limit,
)
from medmind.engine.discovery.turn.api import GlobalChatRequest, GlobalChatResponse, GlobalSessionResponse
from medmind.engine.discovery.turn.catalog import LazyGlobalDiscoveryService, discovery_service
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.engine.discovery.turn.pipeline import DegradedAnswer, run_turn
from medmind.engine.discovery.turn.ports import use_handoff_bridge
from medmind.state.store import GlobalSessionLimitError

logger = logging.getLogger(__name__)

# the engine reaches the provider booking agents only through this application's bridge
use_handoff_bridge(global_handoff_bridge)

router = APIRouter(
    prefix="/ai/global",
    tags=["global-ai"],
)


def state_trace_enabled() -> bool:
    """P1-E: attach this session's state to the response only when asked for AND in the test environment (never in production)."""
    if os.getenv("GLOBAL_AI_STATE_TRACE", "off").strip().lower() != "on":
        return False
    try:
        from app.core.config import get_settings

        return get_settings().app_env.strip().lower() == "test"
    except Exception:
        return False


def tool_trace_enabled() -> bool:
    """Phase 3: record this turn's MCP calls only when asked for AND in the test environment (never in production)."""
    if os.getenv("GLOBAL_AI_TOOL_TRACE", "off").strip().lower() != "on":
        return False
    try:
        from app.core.config import get_settings

        return get_settings().app_env.strip().lower() == "test"
    except Exception:
        return False


def http_error(exc: TurnRefused) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail, headers=exc.headers)


async def get_global_discovery_service(
    request: Request,
) -> LazyGlobalDiscoveryService:
    """The engine's catalog and planner for this request, built from the models created at start-up (Qwen; GPT fallback)."""
    try:
        return discovery_service(
            getattr(request.app.state, "medmind_qwen_planner", None),
            getattr(request.app.state, "medmind_planner_model", None),
        )
    except TurnRefused as exc:
        raise http_error(exc) from exc


GlobalServiceDependency = Annotated[
    LazyGlobalDiscoveryService,
    Depends(get_global_discovery_service),
]


@router.post(
    "/sessions",
    response_model=GlobalSessionResponse,
    status_code=201,
)
@recorded_global_session   # Step 2: records the new Global conversation (hash of the id only), when storage is on
async def create_global_session(
    request: Request,
    x_tenant_id: Annotated[
        str | None,
        Header(alias="X-Tenant-ID"),
    ] = None,
) -> GlobalSessionResponse:
    """
    Create a server-issued global conversation session.

    Global discovery does not require selecting
    a healthcare provider first.
    """

    enforce_global_ai_rate_limit(request, BUCKET_SESSIONS)

    if x_tenant_id is not None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Global sessions do not accept "
                "X-Tenant-ID."
            ),
        )

    store = getattr(
        request.app.state,
        "medmind_global_state_store",
        None,
    )

    if store is None:
        raise HTTPException(
            status_code=503,
            detail="Global sessions are unavailable.",
        )

    try:
        session_id = await store.create_global_session()
    except GlobalSessionLimitError as exc:
        raise HTTPException(
            status_code=503,
            detail="Global sessions are temporarily unavailable.",
            headers={"Retry-After": "60"},
        ) from exc

    return GlobalSessionResponse(
        session_id=session_id,
    )


@router.post(
    "/chat",
    response_model=GlobalChatResponse,
)
@audited_ai_turn("global_ai")   # Step 2: one privacy-safe turn record and its MCP tool calls, when storage is on
async def global_chat(
    payload: GlobalChatRequest,
    service: GlobalServiceDependency,
    request: Request,
    x_tenant_id: Annotated[
        str | None,
        Header(alias="X-Tenant-ID"),
    ] = None,
) -> GlobalChatResponse:

    # The rate limit is the FIRST statement, before anything is read or computed (tests\security checks it).
    enforce_global_ai_rate_limit(request, BUCKET_CHAT)

    # a question about images this session sent is answered from their results; every other message is the engine's, as before
    answered, payload = await global_diagnostics.text_turn(payload, request, x_tenant_id)
    if answered is not None:
        return answered

    return await global_chat_body(payload=payload, service=service, request=request, x_tenant_id=x_tenant_id)


_IMAGES_FORM = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["session_id"], "properties": {
        "session_id": {"type": "string", "maxLength": 128}, "message": {"type": "string", "maxLength": 4000},
        "files": {"type": "array", "items": {"type": "string", "format": "binary"}}, "technical": {"type": "boolean"}}}}}}}


@router.post(
    "/chat/images",
    response_model=GlobalChatResponse,
    openapi_extra=_IMAGES_FORM,
)
async def global_chat_images(
    service: GlobalServiceDependency,
    request: Request,
    x_tenant_id: Annotated[
        str | None,
        Header(alias="X-Tenant-ID"),
    ] = None,
) -> GlobalChatResponse:
    """Scans and lab reports sent in the Global chat (app/api/global_diagnostics.py). No provider is chosen and none is accepted; the next messages
    go to /chat. The form is read here and not by the framework, so that the rate limit comes before the body."""

    enforce_global_ai_rate_limit(request, BUCKET_IMAGES)

    if x_tenant_id is not None:
        raise HTTPException(status_code=400, detail="Global chat does not accept X-Tenant-ID.")
    async with request.form(max_files=global_diagnostics.MAX_FILES, max_fields=8) as form:
        session_id, message = (value.strip() if isinstance(value := form.get(name), str) else "" for name in ("session_id", "message"))
        if not 1 <= len(session_id) <= 128 or len(message) > 4000:
            raise HTTPException(status_code=422, detail={"code": "INVALID_FORM", "message": "session_id is required and a message has at most 4000 characters."})
        uploads = [part for part in form.getlist("files") if not isinstance(part, str)]
        if not uploads:
            raise HTTPException(status_code=422, detail={"code": "NO_IMAGES", "message": "Send at least one image, or use /ai/global/chat for text."})
        return await _images_turn(payload=SimpleNamespace(session_id=session_id, message=message), uploads=uploads, technical=form.get("technical") in ("true", "1"),
                                  request=request, service=service)


@audited_ai_turn("global_ai")
async def _images_turn(*, payload, uploads, technical: bool, request: Request, service):
    try:
        answered, message = await global_diagnostics.images_turn(session_id=payload.session_id, message=payload.message, uploads=uploads, technical=technical, request=request)
    except TurnRefused as exc:
        raise http_error(exc) from exc
    if answered is not None:
        return answered
    return await global_chat_body(payload=GlobalChatRequest(session_id=payload.session_id, message=message), service=service, request=request, x_tenant_id=None)


@audited_ai_turn("global_ai")
async def channel_turn(*, payload: GlobalChatRequest, service, request: Request):
    """
    The same Global turn for an AUTHENTICATED channel (app/api/routers/ai_channel.py): the caller was verified by its service
    credential there, so the anonymous per-address limit (one gateway = one address for every caller) does not apply.
    """
    return await global_chat_body(payload=payload, service=service, request=request, x_tenant_id=None)


async def global_chat_body(*, payload: GlobalChatRequest, service, request: Request, x_tenant_id: str | None):
    """One engine turn, and its outcome as the HTTP answer (the engine itself knows nothing about HTTP)."""
    try:
        outcome = await run_turn(payload=payload, service=service, request=request, x_tenant_id=x_tenant_id,
                                 trace_tools=tool_trace_enabled(), trace_state=state_trace_enabled())
    except TurnRefused as exc:
        raise http_error(exc) from exc

    if isinstance(outcome, DegradedAnswer):
        content = {"detail": outcome.detail, "reply": outcome.reply, "retryable": True}
        if outcome.tool_trace is not None:
            content["tool_trace"] = outcome.tool_trace
        return JSONResponse(status_code=503, content=content, headers=outcome.headers)

    return outcome
