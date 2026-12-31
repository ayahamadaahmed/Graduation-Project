"""Privacy-safe recording of AI conversations, turns and MCP tool calls (feature adoption Step 2).

What is recorded
  * a conversation: scope (global / provider), provider (never for a Global conversation), entry point, channel, calling service,
    turn count, times, and the provider a Global conversation was handed over to;
  * every turn: outcome, HTTP status, latency, and short machine codes the reply already carries (action, stage, intent, error
    code, reply source, language), whether a booking handoff is active, and how many tool calls failed;
  * every MCP tool call of the turn: tool name, status, milliseconds, HTTP status and error kind.

What is NEVER recorded: the session id itself (only HMAC-SHA256 with the patient secret, domain ``ai-session``), message or reply
text, tool arguments or results, national ID, phone, name, code, token, slot or patient id. Every code passes ``code()``: anything
that is not a short ``[A-Za-z0-9_.:-]`` token becomes ``other`` (the database repeats the rule in a CHECK).

How
  * OFF unless ``AI_CONVERSATION_STORAGE_ENABLED=true`` (set it only after the p120 SQL package created the tables);
  * never on the request path: records go to a bounded in-memory queue drained by one background thread with its own database
    session. A full queue or a failed write drops the record and counts it; the AI reply is never delayed or changed by this module.
"""
from __future__ import annotations

import atexit
import logging
import queue
import re
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.models.ai_conversation import CHANNELS, ENTRY_POINTS, TOOL_STATUSES, TURN_OUTCOMES
from app.repositories.ai_conversation_repository import AIConversationRepository

logger = logging.getLogger("uvicorn.error")

SESSION_HASH_DOMAIN = "ai-session"
_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,60}$")
_TOOL = re.compile(r"^[a-z0-9_]{1,80}$")
_LANGUAGE = re.compile(r"^[a-z]{2}(-[A-Za-z]{2})?$")
_SERVICE = re.compile(r"^[A-Za-z0-9_.:-]{1,50}$")
MAX_TOOL_CALLS_PER_TURN = 200
MAX_LATENCY_MS = 24 * 3600 * 1000


_LONG_NUMBER = re.compile(r"\d{7,}")


def code(value: Any, max_len: int = 60) -> str | None:
    """A short machine code, or ``other``; never free text, never a long number (a national ID, a phone, a code)."""
    if value is None or value == "":
        return None
    text = str(value)
    if len(text) <= max_len and _CODE.match(text) and not _LONG_NUMBER.search(text):
        return text
    return "other"


def tool_name(value: Any) -> str:
    text = str(value or "")
    return text if _TOOL.match(text) and not _LONG_NUMBER.search(text) else "other"


def language(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if _LANGUAGE.match(text) else "other"


def service_name(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if _SERVICE.match(text) and not _LONG_NUMBER.search(text) else "other"


def channel(value: Any) -> str:
    return value if value in CHANNELS else "web"


def millis(value: Any) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return 0
    return min(max(number, 0), MAX_LATENCY_MS)


def http_status(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 100 <= number <= 599 else None


def session_hash(raw_session_id: str, *, settings=None) -> str:
    """Keyed hash of a session id: a client-chosen id (it could be a phone or a call id) cannot be recovered from it."""
    from app.core.config import get_settings
    from app.security.patient_auth import keyed_hash

    return keyed_hash(settings or get_settings(), SESSION_HASH_DOMAIN, str(raw_session_id))


@dataclass(frozen=True)
class ToolCallRecord:
    tool_name: str
    status: str
    latency_ms: int
    http_status: int | None = None
    reason: str | None = None

    @classmethod
    def from_trace(cls, entry: dict) -> "ToolCallRecord":
        status = entry.get("status")
        return cls(
            tool_name=tool_name(entry.get("tool")),
            status=status if status in TOOL_STATUSES else "error",
            latency_ms=millis(entry.get("ms")),
            http_status=http_status(entry.get("http_status")),
            reason=code(entry.get("reason")),
        )

    def values(self) -> dict:
        return {"tool_name": self.tool_name, "status": self.status, "latency_ms": self.latency_ms,
                "http_status": self.http_status, "reason": self.reason}


@dataclass(frozen=True)
class SessionStarted:
    session_hash: str
    provider_id: int | None
    entry_point: str
    channel: str
    service_name: str | None


@dataclass(frozen=True)
class TurnRecord:
    session_hash: str
    provider_id: int | None
    entry_point: str
    channel: str
    service_name: str | None
    outcome: str
    http_status: int
    latency_ms: int
    action: str | None = None
    stage: str | None = None
    intent: str | None = None
    error_code: str | None = None
    reply_source: str | None = None
    language: str | None = None
    handoff_active: bool = False
    handoff_provider_id: int | None = None
    tool_calls: tuple[ToolCallRecord, ...] = field(default_factory=tuple)

    def values(self) -> dict:
        errors = sum(1 for c in self.tool_calls if c.status != "ok")
        return {
            "entry_point": self.entry_point, "channel": self.channel, "outcome": self.outcome, "http_status": self.http_status,
            "action": self.action, "stage": self.stage, "intent": self.intent, "error_code": self.error_code,
            "reply_source": self.reply_source, "language": self.language, "handoff_active": bool(self.handoff_active),
            "tool_call_count": len(self.tool_calls), "tool_error_count": errors, "latency_ms": self.latency_ms,
        }


def outcome_of(status_code: int) -> str:
    if status_code < 400:
        return "ok"
    if status_code == 503:
        return "unavailable"
    if status_code < 500:
        return "client_error"
    return "error"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AIConversationRecorder:
    def __init__(
        self,
        *,
        sessions: Callable[[], Any] | None,
        enabled: bool,
        synchronous: bool = False,
        max_queue: int = 1000,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self._sessions = sessions
        self.enabled = bool(enabled and sessions is not None)
        self.synchronous = synchronous
        self.stats: Counter = Counter()
        self._clock = clock
        self._queue: queue.Queue = queue.Queue(maxsize=max_queue)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ public, never raises
    def session_started(self, record: SessionStarted) -> None:
        self._submit(("session", record))

    def turn(self, record: TurnRecord) -> None:
        self._submit(("turn", record))

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait until every queued record was written (tests, shutdown)."""
        if self.synchronous or self._thread is None:
            return True
        done = threading.Event()
        try:
            self._queue.put(("flush", done), timeout=timeout)
        except queue.Full:
            return False
        return done.wait(timeout)

    # ------------------------------------------------------------ internals
    def _submit(self, item: tuple) -> None:
        if not self.enabled:
            return
        try:
            if self.synchronous:
                self._write(item)
                return
            self._ensure_thread()
            self._queue.put_nowait(item)
            self.stats["queued"] += 1
        except queue.Full:
            self.stats["dropped_queue_full"] += 1
            if self.stats["dropped_queue_full"] in (1, 100, 1000):
                logger.warning("ai_storage_dropped reason=queue_full count=%s", self.stats["dropped_queue_full"])
        except Exception as exc:  # noqa: BLE001 - recording must never break the AI turn
            self.stats["submit_failed"] += 1
            logger.warning("ai_storage_submit_failed error_type=%s", type(exc).__name__)

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="ai-conversation-recorder", daemon=True)
                self._thread.start()
                atexit.register(self.flush, 2.0)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item[0] == "flush":
                    item[1].set()
                    continue
                self._write(item)
            except Exception:  # noqa: BLE001 - the worker never dies
                pass
            finally:
                self._queue.task_done()

    def _write(self, item: tuple) -> None:
        kind, record = item
        session = self._sessions()
        repo = AIConversationRepository(session)
        try:
            if kind == "session":
                self._write_session(repo, record)
            else:
                self._write_turn(repo, record)
            repo.commit()
            self.stats[f"written_{kind}"] += 1
        except Exception as exc:  # noqa: BLE001
            repo.rollback()
            self.stats["write_failed"] += 1
            logger.warning("ai_storage_write_failed kind=%s error_type=%s", kind, type(exc).__name__)
        finally:
            session.close()

    def _conversation(self, repo: AIConversationRepository, record, *, create: bool):
        found = repo.find_conversation(provider_id=record.provider_id, session_hash=record.session_hash)
        if found is not None or not create:
            return found
        try:
            # the first write of this transaction: if it loses a race, rolling back loses nothing else
            return repo.add_conversation(
                provider_id=record.provider_id, session_hash=record.session_hash, entry_point=record.entry_point,
                channel=record.channel, service_name=record.service_name, now=self._clock())
        except IntegrityError:
            # created meanwhile by another process (same provider and session): use that row
            repo.rollback()
            return repo.find_conversation(provider_id=record.provider_id, session_hash=record.session_hash)

    def _write_session(self, repo: AIConversationRepository, record: SessionStarted) -> None:
        self._conversation(repo, record, create=True)

    def _write_turn(self, repo: AIConversationRepository, record: TurnRecord) -> None:
        # a Global turn is stored only for a Global session this server issued and recorded (no rows for made-up session ids);
        # a provider turn comes from a verified service of that provider and creates its conversation on the first turn
        conversation = self._conversation(repo, record, create=record.provider_id is not None)
        if conversation is None:
            self.stats["dropped_unknown_session"] += 1
            return
        now = self._clock()
        if record.provider_id is None and record.handoff_provider_id is not None and conversation.handoff_provider_id != record.handoff_provider_id:
            conversation.handoff_provider_id = record.handoff_provider_id
            conversation.handed_off_at = now
        repo.add_turn(conversation=conversation, values=record.values(),
                      tool_calls=[c.values() for c in record.tool_calls[:MAX_TOOL_CALLS_PER_TURN]], now=now)


_RECORDER: AIConversationRecorder | None = None
_RECORDER_LOCK = threading.Lock()


def get_recorder() -> AIConversationRecorder:
    """The process-wide recorder, built on first use from the settings (off unless AI_CONVERSATION_STORAGE_ENABLED=true)."""
    global _RECORDER
    if _RECORDER is None:
        with _RECORDER_LOCK:
            if _RECORDER is None:
                from app.core.config import get_settings

                settings = get_settings()
                enabled = bool(getattr(settings, "ai_conversation_storage_enabled", False))
                sessions = None
                if enabled:
                    try:
                        session_hash("probe", settings=settings)          # the patient secret must be configured
                        from app.db.session import SessionLocal

                        sessions = SessionLocal
                    except Exception as exc:  # noqa: BLE001
                        logger.error("ai_storage_disabled reason=%s", type(exc).__name__)
                        enabled = False
                _RECORDER = AIConversationRecorder(sessions=sessions, enabled=enabled)
                logger.info("ai_conversation_storage enabled=%s", _RECORDER.enabled)
    return _RECORDER


def set_recorder(recorder: AIConversationRecorder | None) -> None:
    """Tests: replace (or reset with None) the process-wide recorder."""
    global _RECORDER
    _RECORDER = recorder


__all__ = [
    "AIConversationRecorder", "SessionStarted", "ToolCallRecord", "TurnRecord", "code", "get_recorder", "outcome_of", "session_hash",
    "set_recorder", "ENTRY_POINTS", "TURN_OUTCOMES",
]
