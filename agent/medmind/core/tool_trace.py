"""
Test-only evidence of the MCP tools a Global AI turn really called (Phase 3: "verify actual tool calls, not mocks").

The Global AI route switches it on for ONE turn (GLOBAL_AI_TOOL_TRACE=on AND APP_ENV=test, decided by the route, never by the
patient), and MCPToolExecutor.call records every call made in that turn: tool name, status, milliseconds, the HTTP status / reason of
a tool error and, ONLY for the read-only public Global tools, the arguments (public catalog ids, dates, search words). A
patient-bound tool of the provider's booking agent (a Stage 3G / 3H handoff) is recorded by name and status only: no national ID,
phone, code, credential or name ever enters the trace. Off (the default) it costs one context-variable read per call.
"""
from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from medmind.core.tool_catalog import PUBLIC_ARGUMENT_TOOLS

TOOL_TRACE: ContextVar[list[dict[str, Any]] | None] = ContextVar("medmind_tool_trace", default=None)
# Step 2 AI conversation storage (2026-11-22): the same calls, for the privacy-safe audit of a turn (any environment, when storage is
# on). Name, status, milliseconds, HTTP status and error kind ONLY: never arguments or results, whatever the tool.
AUDIT_CALLS: ContextVar[list[dict[str, Any]] | None] = ContextVar("medmind_tool_audit", default=None)

# the read-only public tools whose arguments are catalog data: core.tool_catalog.PUBLIC_ARGUMENT_TOOLS
MAX_ENTRIES = 200
MAX_VALUE = 120


def start() -> object:
    """Start recording for this turn; returns the token for stop()."""
    return TOOL_TRACE.set([])


def stop(token: object) -> list[dict[str, Any]]:
    """Stop recording and return what was recorded."""
    calls = TOOL_TRACE.get() or []
    TOOL_TRACE.reset(token)
    return list(calls)


def _value(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (list, tuple)):
        return [_value(item) for item in list(value)[:10]]
    return str(value)[:MAX_VALUE]


def start_audit() -> object:
    """Start collecting the audit entries of this turn; returns the token for stop_audit()."""
    return AUDIT_CALLS.set([])


def stop_audit(token: object) -> list[dict[str, Any]]:
    calls = AUDIT_CALLS.get() or []
    AUDIT_CALLS.reset(token)
    return list(calls)


def _audit(name: str, *, status: str, ms: float, reason: str | None, http_status: int | None) -> None:
    calls = AUDIT_CALLS.get()
    if calls is None or len(calls) >= MAX_ENTRIES:
        return
    calls.append({"tool": str(name)[:80], "status": status, "ms": round(float(ms), 1),
                  "reason": str(reason)[:60] if reason else None, "http_status": int(http_status) if http_status is not None else None})


def record(name: str, *, status: str, ms: float, arguments: dict[str, Any] | None = None, reason: str | None = None,
           http_status: int | None = None) -> None:
    """One call (no-op unless a turn is being traced or audited)."""
    _audit(name, status=status, ms=ms, reason=reason, http_status=http_status)
    calls = TOOL_TRACE.get()
    if calls is None or len(calls) >= MAX_ENTRIES:
        return
    entry: dict[str, Any] = {"tool": str(name), "status": status, "ms": round(float(ms), 1)}
    if name in PUBLIC_ARGUMENT_TOOLS and arguments:
        entry["arguments"] = {str(k): _value(v) for k, v in arguments.items() if not str(k).startswith("_")}
    if reason:
        entry["reason"] = str(reason)[:60]
    if http_status is not None:
        entry["http_status"] = int(http_status)
    calls.append(entry)
