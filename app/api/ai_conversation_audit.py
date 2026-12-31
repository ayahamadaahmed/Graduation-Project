"""Route decorators of the AI conversation storage (feature adoption Step 2).

    @audited_ai_turn("global_ai")   on POST /api/v1/ai/global/chat
    @audited_ai_turn("ai_chat")     on POST /api/v1/ai/chat and /ai/chat-v2 (chat and voice: the request names the channel)
    @recorded_global_session        on POST /api/v1/ai/global/sessions

They never change what a route answers: when storage is off they only call the route; when it is on they collect the MCP tool
calls of the turn (medmind.core.tool_trace, name / status / time only), build one privacy-safe record from the route's own
verified context and reply codes, and hand it to the background recorder. Any failure here is logged and ignored.
"""
from __future__ import annotations

import functools
import inspect
import logging
import time
from typing import Any

from fastapi import HTTPException

from app.services.ai_conversation_recorder import (
    SessionStarted,
    ToolCallRecord,
    TurnRecord,
    channel as channel_code,
    code,
    get_recorder,
    language as language_code,
    millis,
    outcome_of,
    service_name as service_code,
    session_hash,
)

logger = logging.getLogger("uvicorn.error")


def _keep_signature(wrapper, fn) -> None:
    # FastAPI reads the endpoint's parameters from the signature. The routes use ``from __future__ import annotations``, so their
    # annotations are strings that must be resolved in THEIR module, whatever FastAPI version resolves them.
    try:
        wrapper.__signature__ = inspect.signature(fn, eval_str=True)
    except Exception:  # noqa: BLE001 - fall back to the plain wrapped signature
        pass


def _service_of(request: Any) -> str | None:
    auth = getattr(getattr(request, "state", None), "auth", None)
    service = getattr(auth, "service", None)
    return service_code(getattr(service, "service", None))


def _error_code(exc: HTTPException) -> str | None:
    detail = exc.detail
    if isinstance(detail, dict):
        return code(detail.get("code"))
    return None


def _database_id(value: Any) -> int | None:
    """Provider ids are integers in this database (the agent carries them as text)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return int(value) if isinstance(value, str) and value.isdigit() else None


async def _handoff_provider(request: Any, session_id: str) -> int | None:
    store = getattr(getattr(getattr(request, "app", None), "state", None), "medmind_global_state_store", None)
    if store is None:
        return None
    try:
        context, _ = await store.get_global_context(session_id=session_id)
    except Exception:  # noqa: BLE001
        return None
    link = getattr(context, "handoff", None)
    return _database_id(getattr(link, "provider_id", None))


async def _turn_record(*, entry_point: str, kwargs: dict, response: Any, status_code: int, error: str | None,
                       calls: list[dict], started: float) -> TurnRecord | None:
    payload = kwargs.get("payload")
    request = kwargs.get("request")
    raw_session = getattr(payload, "session_id", None)
    if not raw_session:
        return None
    fields: dict[str, Any] = {}
    if entry_point == "ai_chat":
        provider = kwargs.get("provider")
        provider_id = _database_id(getattr(provider, "id", None))
        if provider_id is None:
            return None                                   # never a provider turn without the verified provider
        fields.update(provider_id=provider_id, channel=channel_code(getattr(payload, "channel", None)), service_name=_service_of(request))
        if response is not None and hasattr(response, "stage"):
            fields.update(action=code(getattr(response, "response_type", None)), stage=code(getattr(response, "stage", None)),
                          intent=code(getattr(response, "intent", None)), error_code=code(getattr(response, "error_code", None)),
                          reply_source=code(getattr(response, "nlg_source", None), 20),
                          language=language_code(getattr(response, "language", None)))
    else:
        fields.update(provider_id=None, channel=channel_code(getattr(getattr(request, "state", None), "global_channel", None)),
                      service_name=_service_of(request))
        if response is not None and hasattr(response, "action"):
            handoff = getattr(response, "handoff", None) or {}
            active = bool(isinstance(handoff, dict) and handoff.get("active") is True)
            fields.update(action=code(getattr(response, "action", None)), stage=code(handoff.get("stage") if isinstance(handoff, dict) else None),
                          reply_source=code(getattr(response, "reply_source", None), 20), handoff_active=active)
            spoken = getattr(getattr(request, "state", None), "global_channel_result", None) or {}
            fields.update(language=language_code(spoken.get("language")))
            if active:
                fields["handoff_provider_id"] = await _handoff_provider(request, raw_session)
    if error and not fields.get("error_code"):
        fields["error_code"] = error
    return TurnRecord(
        session_hash=session_hash(raw_session),
        entry_point=entry_point,
        outcome=outcome_of(status_code),
        http_status=status_code if 100 <= status_code <= 599 else 500,
        latency_ms=millis((time.perf_counter() - started) * 1000),
        tool_calls=tuple(ToolCallRecord.from_trace(c) for c in calls),
        **fields,
    )


def audited_ai_turn(entry_point: str):
    if entry_point not in ("global_ai", "ai_chat"):
        raise ValueError(f"unknown entry point {entry_point!r}")

    def decorate(fn):
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            recorder = get_recorder()
            if not recorder.enabled:
                return await fn(*args, **kwargs)
            from medmind.core import tool_trace

            token = tool_trace.start_audit()
            started = time.perf_counter()
            response, status_code, error = None, 500, None
            try:
                response = await fn(*args, **kwargs)
                status_code = int(getattr(response, "status_code", 200) or 200)
                return response
            except HTTPException as exc:
                status_code, error = exc.status_code, _error_code(exc)
                raise
            except Exception as exc:
                error = code(type(exc).__name__)
                raise
            finally:
                calls = tool_trace.stop_audit(token)
                try:
                    record = await _turn_record(entry_point=entry_point, kwargs=kwargs, response=response, status_code=status_code,
                                                error=error, calls=calls, started=started)
                    if record is not None:
                        recorder.turn(record)
                except Exception as exc:  # noqa: BLE001 - recording never changes the answer
                    logger.warning("ai_storage_turn_skipped error_type=%s", type(exc).__name__)

        _keep_signature(wrapper, fn)
        return wrapper

    return decorate


def recorded_global_session(fn):
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        response = await fn(*args, **kwargs)
        recorder = get_recorder()
        if recorder.enabled:
            try:
                request = kwargs.get("request")
                recorder.session_started(SessionStarted(
                    session_hash=session_hash(response.session_id), provider_id=None, entry_point="global_ai",
                    channel=channel_code(getattr(getattr(request, "state", None), "global_channel", None)),
                    service_name=_service_of(request)))
            except Exception as exc:  # noqa: BLE001
                logger.warning("ai_storage_session_skipped error_type=%s", type(exc).__name__)
        return response

    _keep_signature(wrapper, fn)
    return wrapper
