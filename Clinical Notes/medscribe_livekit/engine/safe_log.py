"""Logging that can only carry opaque ids, counts, times and short codes (design rule: no audio, token, secret, transcript text or MedMind id).

Use ``log_event(logger, "event_name", field=value, ...)``. Anything else that reaches a logger with ``SafeFilter`` is replaced by a fixed
"[refused: free text]" line, and exception tracebacks are reduced to the exception's type name (a traceback can quote PHI).
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any, Dict

ALLOWED_FIELDS = frozenset({
    "session", "epoch", "utterance_seq", "participant_seq", "track_seq", "count", "dropped", "committed", "pending", "reason", "status",
    "code", "at_ms", "cut_ms", "start_ms", "end_ms", "ms", "state", "scenario", "test", "old_epoch", "new_epoch",
})
_SAFE_STR = re.compile(r"^[A-Za-z0-9_:\-.]{1,64}$")
_TOKEN_LIKE = re.compile(r"eyJ[A-Za-z0-9_\-]{5,}|[A-Za-z0-9_\-]{40,}")
REFUSED = "[refused]"
FREE_TEXT = "[refused: free text]"

_sensitive_lock = threading.Lock()
_sensitive: set[str] = set()


def register_sensitive(*values: str) -> None:
    """Values that must never appear in a log even though they look like ids (MedMind refs, room tokens, secrets)."""
    with _sensitive_lock:
        _sensitive.update(v for v in values if v)


def clear_sensitive() -> None:
    with _sensitive_lock:
        _sensitive.clear()


def _contains_sensitive(text: str) -> bool:
    with _sensitive_lock:
        return any(v in text for v in _sensitive)


def safe_value(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str) and _SAFE_STR.fullmatch(value) and not _TOKEN_LIKE.search(value) and not _contains_sensitive(value):
        return value
    return REFUSED


def render(event: str, fields: Dict[str, Any]) -> str:
    name = event if _SAFE_STR.fullmatch(event) else REFUSED
    parts = [f"event={name}"]
    for key in sorted(fields):
        shown = safe_value(fields[key]) if key in ALLOWED_FIELDS else REFUSED
        parts.append(f"{key if key in ALLOWED_FIELDS else 'field'}={shown}")
    return " ".join(parts)


class SafeFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        safe = getattr(record, "poc_safe", None)
        record.msg = safe if isinstance(safe, str) else FREE_TEXT
        record.args = ()
        if record.exc_info:
            exc_type = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
            record.msg = f"{record.msg} exc_type={exc_type if _SAFE_STR.fullmatch(exc_type) else REFUSED}"
            record.exc_info = None
            record.exc_text = None
        record.stack_info = None
        return True


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    if not any(isinstance(f, SafeFilter) for f in logger.filters):
        logger.addFilter(SafeFilter())
    return logger


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields: Any) -> None:
    logger.log(level, "poc_event", extra={"poc_safe": render(event, fields)})
