"""Which model handled each step of a turn, and why.

Every event is one log line (``llm_trace ...``) and, inside ``capture()``, one entry in a list a test can print. It holds names,
codes and numbers only: never a message, a plan, a reply or anything about a patient.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import re
from typing import Any, Iterator

logger = logging.getLogger("uvicorn.error")

_EVENTS: contextvars.ContextVar[list | None] = contextvars.ContextVar("medmind_llm_trace", default=None)
_UNSAFE = re.compile(r"[^A-Za-z0-9_./:=\-]+")
_NUMBERS = ("latency_ms", "prompt_tokens", "completion_tokens", "count", "attempt", "started_ms", "hedge_ms", "remaining_ms",
            "budget_ms", "elapsed_ms")          # Folder 07C-1: the gateway's timing fields


@contextlib.contextmanager
def capture() -> Iterator[list[dict[str, Any]]]:
    """Collects the events of everything run inside it (tasks started inside share the list)."""
    events: list[dict[str, Any]] = []
    token = _EVENTS.set(events)
    try:
        yield events
    finally:
        _EVENTS.reset(token)


def record(component: str, **fields: Any) -> None:
    """``fields``: role, model, status, reason, finish_reason, outcome, winner (codes) and the numbers in ``_NUMBERS``."""
    try:
        event: dict[str, Any] = {"component": _UNSAFE.sub("_", str(component))[:40]}
        for key, value in fields.items():
            if value is None:
                continue
            if key in _NUMBERS:
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    event[key] = round(value, 1) if isinstance(value, float) else value
            else:
                event[key] = _UNSAFE.sub("_", str(value))[:80]
        events = _EVENTS.get()
        if events is not None:
            events.append(event)
        logger.info("llm_trace %s", describe(event))
    except Exception:  # noqa: BLE001 - tracing never breaks a turn
        pass


def describe(event: dict[str, Any]) -> str:
    return " ".join(f"{key}={value}" for key, value in event.items())


def usage_of(response: Any) -> dict[str, Any]:
    """Token counts and the finish reason of an OpenAI-shaped response (Groq), when it has them."""
    found: dict[str, Any] = {}
    usage = getattr(response, "usage", None)
    for name in ("prompt_tokens", "completion_tokens"):
        value = getattr(usage, name, None)
        if isinstance(value, int):
            found[name] = value
    try:
        reason = response.choices[0].finish_reason
    except (AttributeError, IndexError, TypeError):
        reason = None
    if isinstance(reason, str):
        found["finish_reason"] = reason
    return found
