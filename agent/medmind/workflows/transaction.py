"""The one path every booking, cancellation and reschedule write goes through.

Rules (Phase 1):
  * an operation keeps ONE idempotency key, and exactly the same request, until its outcome is known;
  * the outcome is CONFIRMED (the Backend's answer checks out), REJECTED (the Backend, or the fact that nothing was sent, says
    it did not happen) or UNKNOWN (timeout, lost connection, server error, unreadable or mismatching answer). UNKNOWN is never
    reported as "nothing was booked" and is never re-sent without the patient saying yes again;
  * a different write is NEVER sent while an earlier one is unresolved (also one set aside): the earlier journal entry and its key are
    kept until its outcome is known.

Durable recovery (Folder 06):
  * BEFORE a request leaves, its journal entry (``state.pending_write``: kind, tool, idempotency key, keyed fingerprint, the non-personal
    references) is written through a ``WriteJournal`` (the service binds the state store). If that write fails, the request is NOT sent.
    So a process that dies during the request, after the Backend committed, leaves a stored key behind; the session is not "clean".
  * The journal holds no personal data: no phone, national ID, name, credential or code. At a retry the workflow rebuilds the request
    from the (sealed) session, and it is sent only if its keyed fingerprint equals the journal's: exactly the same request, same key.
  * After a re-verification the patient is asked again, explicitly, before the same key is replayed (``recovery_prompt``).
  * SQL Server stays the authority: a repeated key is answered from the Backend's idempotency record; nothing is ever done twice here,
    and nothing is claimed that the Backend did not confirm.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import time
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any
from uuid import uuid4

from medmind.core.mcp_reconnect import MCPConnectionLostError
from medmind.core.tool_errors import classify_tool_error_text
from medmind.state.models import WRITE_REFERENCES, PendingWrite
from medmind.workflows.types import WorkflowResult

logger = logging.getLogger("uvicorn.error")

BOOK, BOOK_LAB, CANCEL, RESCHEDULE = "book", "book_lab", "cancel", "reschedule"

# Codes that mean the SAME request is still being handled, or an earlier one with this key exists: never "it did not happen".
_UNRESOLVED_CODES = frozenset({"IDEMPOTENCY_IN_PROGRESS", "IDEMPOTENCY_CONFLICT"})


class Outcome(str, Enum):
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class WriteResult:
    outcome: Outcome
    data: dict[str, Any] | None = None
    code: str | None = None               # a Backend error code or a fixed local reason; never free text
    http_status: int | None = None
    text: str = ""                        # the tool's error text, for code matching only; never logged, never shown
    attempt: int = 1                      # 07C-3: 1 for a first request, more for a replay of an open one (same key)
    earlier: Any = None                   # 07C-3: a replay's journal entry, so a caller that cannot prove the outcome can keep it


PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod", "staging"})


def _fingerprint_key() -> bytes:
    """The HMAC key of the write fingerprint, derived from STATE_ENCRYPTION_KEY (the key that seals the session). Without it (development
    only: the session itself is then stored in plain text) the derivation still runs, but protects nothing."""
    secret = (os.getenv("STATE_ENCRYPTION_KEY") or "").strip().encode("utf-8")
    return hashlib.sha256(b"medmind/write-fingerprint/v1|" + secret).digest()


def _fingerprint(kind: str, tenant_id: str, arguments: dict[str, Any]) -> str:
    """A keyed hash of the WHOLE request (personal fields included), so the journal can prove a retry is identical without holding them.
    Keyed, because a plain hash of a phone number or a national ID can be reversed by trying every value."""
    raw = json.dumps([kind, tenant_id, arguments], sort_keys=True, default=str)
    return hmac.new(_fingerprint_key(), raw.encode("utf-8"), hashlib.sha256).hexdigest()


_OPERATION = WRITE_REFERENCES - {"channel", "preferred_language"}


def _references(arguments: dict[str, Any]) -> str:
    """Which operation this is (kind aside): its slot / service / appointment references, in a stable form. The channel and the
    language are part of the request (kept, and replayed as first sent) but do not make it another operation."""
    return json.dumps({k: v for k, v in arguments.items() if k in _OPERATION}, sort_keys=True, default=str)


def same_request(pending: PendingWrite, state: Any, arguments: dict[str, Any]) -> bool:
    return hmac.compare_digest(pending.fingerprint, _fingerprint(pending.kind, str(getattr(state, "tenant_id", "")), arguments))


# ------------------------------------------------------------------------------------------------------------------ the journal
class StateStoreJournal:
    """Writes the session (and with it the journal entry) to the state store BEFORE a request leaves. With the Redis store this is a
    write-through to Redis, readable by any worker after this process dies; with the memory store it is not crash-safe (development and
    synthetic tests only), and in a production environment a write is then refused instead of sent."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.durable = getattr(store, "backend", None) == "redis"

    async def record(self, state: Any) -> None:
        await self.store.save(state)


def _journal_refusal(journal: Any) -> str | None:
    if journal is None:
        return "JOURNAL_REQUIRED"
    from medmind.environment import is_protected

    production = is_protected()          # Folder 08: one fail-closed reading (an unknown APP_ENV is protected)
    if production and not getattr(journal, "durable", False):
        return "JOURNAL_NOT_DURABLE"
    return None


def _clock(value: Any) -> str:
    return str(value or "")[:5]


def _validate(kind: str, result: Any, arguments: dict[str, Any], expected: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """(data, None) when the Backend's answer confirms exactly what was asked; else (None, fixed reason)."""
    if not isinstance(result, dict):
        return None, "RESULT_UNREADABLE"
    nested = result.get("appointment") if isinstance(result.get("appointment"), dict) else {}
    reference = result.get("appointment_reference") or nested.get("appointment_reference") or nested.get("reference")
    status = str(result.get("status") or nested.get("status") or "").strip().lower()

    if kind == CANCEL:
        if status != "cancelled":
            return None, "STATUS_NOT_CONFIRMED"
        if reference and str(reference).upper() != str(arguments.get("appointment_reference")).upper():
            return None, "RESULT_MISMATCH"
        return result, None

    if not isinstance(reference, (str, int)) or not str(reference).strip():
        return None, "REFERENCE_MISSING"
    if kind == RESCHEDULE:
        if not result.get("new_slot_id") or status != "confirmed":
            return None, "STATUS_NOT_CONFIRMED"
        if str(result.get("new_slot_id")) != str(arguments.get("new_slot_id")):
            return None, "SLOT_MISMATCH"
        return result, None
    if status and status != "confirmed":
        return None, "STATUS_NOT_CONFIRMED"
    day, start = result.get("scheduled_date"), result.get("start_time")
    if day and expected.get("slot_date") and str(day)[:10] != str(expected["slot_date"])[:10]:
        return None, "RESULT_MISMATCH"
    if start and expected.get("slot_time") and _clock(start) != _clock(expected["slot_time"]):
        return None, "RESULT_MISMATCH"
    return {**result, "appointment_reference": str(reference).strip()}, None


def _from_error_text(text: str) -> WriteResult:
    """A tool that answered with an error. Only a clear refusal, or a request that was never sent, means "not done"."""
    info = classify_tool_error_text(text)
    if info is None:
        return WriteResult(Outcome.UNKNOWN, code="RESULT_UNREADABLE", text=text)
    status, code = info.http_status, info.code
    lowered = text.casefold()
    if code in _UNRESOLVED_CODES:
        return WriteResult(Outcome.UNKNOWN, code=code, http_status=status, text=text)
    if code == "IDEMPOTENCY_UNAVAILABLE":                       # the Backend refused before writing
        return WriteResult(Outcome.REJECTED, code=code, http_status=status, text=text)
    if status is not None:
        refused = 400 <= status < 500 and status != 408
        return WriteResult(Outcome.REJECTED if refused else Outcome.UNKNOWN, code=code, http_status=status, text=text)
    if "cannot connect to backend" in lowered or ("validation error" in lowered and "backend" not in lowered):
        return WriteResult(Outcome.REJECTED, code="NOT_SENT", text=text)
    return WriteResult(Outcome.UNKNOWN, code="NO_BACKEND_ANSWER", text=text)


def _from_exception(exc: Exception) -> WriteResult:
    if isinstance(exc, MCPConnectionLostError):
        if exc.request_sent is False:
            return WriteResult(Outcome.REJECTED, code="NOT_SENT")
        return WriteResult(Outcome.UNKNOWN, code="CONNECTION_LOST")
    text = str(exc)
    if isinstance(exc, RuntimeError) and text.startswith("MCP tool not found"):
        return WriteResult(Outcome.REJECTED, code="NOT_SENT")
    if text.lstrip().lower().startswith("error"):
        return _from_error_text(text)
    return WriteResult(Outcome.UNKNOWN, code=type(exc).__name__)


def unresolved(state: Any) -> PendingWrite | None:
    pending = getattr(state, "pending_write", None)
    return pending if pending is not None and pending.status in ("sending", "unknown", "set_aside") else None


async def send_write(
    tools: Any,
    state: Any,
    *,
    kind: str,
    tool: str,
    arguments: dict[str, Any],
    credential: str | None,
    journal: Any,
    expected: dict[str, Any] | None = None,
) -> WriteResult:
    """Send one confirmed write. ``arguments`` are the tool's arguments WITHOUT the idempotency key and the credential. ``journal`` must
    record the pending write durably before anything is sent (``StateStoreJournal``); without one, nothing is sent."""
    if getattr(state, "safety_stop", False):
        return WriteResult(Outcome.REJECTED, code="SAFETY_STOP")
    refusal = _journal_refusal(journal)
    if refusal is not None:
        logger.warning("booking_write_refused kind=%s reason=%s", kind, refusal)
        if unresolved(state) is not None:
            return WriteResult(Outcome.UNKNOWN, code=refusal)
        return WriteResult(Outcome.REJECTED, code=refusal)

    pending = unresolved(state)

    # Another operation (other kind, slot or appointment) while one is unresolved (also one the patient set aside): NOT sent, however
    # often the patient says yes. The earlier entry and its key are kept untouched until its outcome is known (a replay of that same
    # request, or the appointment list); replacing it could lose the only proof that something may already have been done.
    if pending is not None and (pending.kind != kind or pending.tool != tool or _references(pending.references) != _references(arguments)):
        logger.info("booking_write_blocked kind=%s earlier_kind=%s earlier_status=%s", kind, pending.kind, pending.status)
        return WriteResult(Outcome.UNKNOWN, code="EARLIER_REQUEST_UNRESOLVED")

    if pending is not None:
        # The SAME operation: the stored non-personal values win (e.g. the language of the first request), the personal ones come from
        # the session and must give the journal's fingerprint. Otherwise the request is not the one that may have been done: not sent.
        arguments = {**arguments, **pending.references}
        if not same_request(pending, state, arguments):
            logger.info("booking_write_not_replayed kind=%s reason=request_changed", kind)
            return WriteResult(Outcome.UNKNOWN, code="REQUEST_CHANGED")
    fingerprint = _fingerprint(kind, str(getattr(state, "tenant_id", "")), arguments)

    retry = pending is not None
    previous = (pending.status, pending.attempts) if retry else None
    if pending is None:
        pending = PendingWrite(kind=kind, tool=tool, key=str(uuid4()), references=dict(arguments), fingerprint=fingerprint,
                               expected=dict(expected or {}), created_at=time.time())
        state.pending_write = pending
    pending.status = "sending"
    pending.attempts += 1

    # Durable BEFORE the request leaves: if the journal cannot be written, nothing is sent.
    try:
        await journal.record(state)
    except Exception as exc:  # noqa: BLE001
        logger.warning("booking_write_journal_failed kind=%s error=%s", kind, type(exc).__name__)
        if retry:
            pending.status, pending.attempts = previous
            return WriteResult(Outcome.UNKNOWN, code="JOURNAL_UNAVAILABLE")
        state.pending_write = None
        return WriteResult(Outcome.REJECTED, code="JOURNAL_UNAVAILABLE")

    try:
        raw = await tools.call(pending.tool, _patient_credential=credential, idempotency_key=pending.key, **arguments)
    except asyncio.CancelledError:
        pending.status = "unknown"
        raise
    except Exception as exc:  # noqa: BLE001 - every failure is classified; none is silently "not done"
        result = _from_exception(exc)
    else:
        if isinstance(raw, str) and classify_tool_error_text(raw) is not None:
            result = _from_error_text(raw)
        else:
            data, reason = _validate(kind, raw, arguments, pending.expected)
            if data is not None:
                result = WriteResult(Outcome.CONFIRMED, data=data)
            else:
                result = WriteResult(Outcome.UNKNOWN, code=reason, text=raw if isinstance(raw, str) else "")

    # A repeated request that could not even be judged (expired code, rate limit, not sent) says nothing about the first one.
    if retry and result.outcome is Outcome.REJECTED and (result.http_status in (401, 403, 429) or result.code in ("NOT_SENT", "IDENTITY_VERIFICATION_REQUIRED")):
        result = WriteResult(Outcome.UNKNOWN, code=result.code, http_status=result.http_status)

    result = replace(result, attempt=pending.attempts, earlier=pending if retry else None)
    if result.outcome is Outcome.UNKNOWN:
        pending.status = "unknown"
    else:
        state.pending_write = None
    if result.outcome is Outcome.CONFIRMED:
        state.confirmed_writes = getattr(state, "confirmed_writes", 0) + 1
    logger.info("booking_write kind=%s outcome=%s code=%s status=%s attempt=%d", kind, result.outcome.value, result.code,
                result.http_status, pending.attempts)
    try:                                                         # the outcome is stored too (the end of the turn would store it as well)
        await journal.record(state)
    except Exception as exc:  # noqa: BLE001
        logger.warning("booking_write_journal_after_failed kind=%s error=%s", kind, type(exc).__name__)
    return result


def _say(language: str, *, ar: str, en: str) -> str:
    return en if language == "en" else ar


_WHAT = {
    BOOK: ("الحجز اتعمل", "the booking was made"),
    BOOK_LAB: ("الحجز اتعمل", "the booking was made"),
    CANCEL: ("الإلغاء تم", "the cancellation was made"),
    RESCHEDULE: ("الميعاد اتغير", "the appointment was moved"),
}


def unknown_reply(language: str, kind: str, *, response_type: str, again: bool = False) -> WorkflowResult:
    """``again``: it was explained before; one short line, never "booked" and never "not booked"."""
    ar, en = _WHAT[kind]
    if again:
        return WorkflowResult(reply=_say(language, ar="لسه مفيش تأكيد. نراجعه تاني بعد لحظات؟", en="Still no confirmation. Shall I check again in a moment?"),
                              response_type=response_type)
    return WorkflowResult(
        reply=_say(language,
                   ar=f"معلش، التأكيد لسه موصلش، فمش عارف إذا كان {ar} ولا لأ. أراجعه تاني؟ مش هيتكرر، والأفضل ما يتطلبش من مكان تاني لحد ما نتأكد.",
                   en=f"Sorry, the confirmation has not arrived, so I can't tell whether {en}. Shall I check again? It will not be done twice; "
                      "please don't repeat it elsewhere until we know."),
        response_type=response_type,
    )


def not_done_reply(language: str, result: WriteResult, kind: str, *, response_type: str) -> WorkflowResult:
    """The Backend refused, or nothing was sent: it is safe to say that nothing changed."""
    if result.code == "SAFETY_STOP":
        ar, en = "وقفت الطلب ومبعتوش.", "I stopped and did not send the request."
    elif result.code in ("JOURNAL_UNAVAILABLE", "JOURNAL_REQUIRED", "JOURNAL_NOT_DURABLE"):
        ar = "معلش، فيه عطل مؤقت والطلب ما اتبعتش، فمفيش حاجة اتغيرت. ممكن نجرب تاني بعد شوية؟"
        en = "Sorry, we have a temporary problem, so the request was not sent and nothing changed. Could we try again shortly?"
    elif result.code == "NOT_SENT" and kind in (BOOK, BOOK_LAB):            # it never reached the system: not a refusal
        ar = "معلش، فيه عطل مؤقت والحجز ما اتبعتش. ممكن نجرب تاني بعد شوية؟"
        en = "Sorry, we have a temporary problem and the booking was not sent. Could we try again shortly?"
    elif result.code == "NOT_SENT":
        ar = "معلش، فيه عطل مؤقت والطلب ما اتبعتش، والحجز زي ما هو. ممكن نجرب تاني بعد شوية؟"
        en = "Sorry, we have a temporary problem, so the request was not sent and the booking is unchanged. Could we try again shortly?"
    elif result.code == "LAB_ORDER_INCONSISTENT" and kind == RESCHEDULE:
        ar = "المعمل بدأ يشتغل على التحاليل دي أو حالتها اتغيرت، فمينفعش الميعاد يتغير من هنا. الحجز زي ما هو."
        en = "The laboratory has started on these tests or their status changed, so the time cannot be changed from here. The appointment is unchanged."
    elif result.code == "INVALID_LAB_SERVICES" and kind == RESCHEDULE:
        ar = "فيه تحليل من الحجز ده مبقاش متاح في المعمل، فالميعاد ما اتغيرش. الحجز زي ما هو."
        en = "One of the tests in this booking is no longer offered by the laboratory, so the time was not changed. The appointment is unchanged."
    elif result.code == "LAB_ALREADY_BOOKED":
        ar = "حضرتك عندك حجز بالفعل في نفس ميعاد المعمل ده، فمعملتش حجز تاني."
        en = "You already have a booking at this laboratory time, so I did not make a second one."
    elif kind == CANCEL:
        ar, en = "للأسف الإلغاء ما اتقبلش، والحجز زي ما هو.", "Unfortunately the cancellation was not accepted; the booking is unchanged."
    elif kind == RESCHEDULE:
        ar, en = "للأسف تغيير الميعاد ما اتقبلش، والحجز زي ما هو.", "Unfortunately the change was not accepted; the appointment is unchanged."
    else:
        ar = "للأسف الحجز ما اتقبلش، فمفيش حاجة اتحجزت. ممكن نختار ميعاد تاني؟"
        en = "Unfortunately the booking was not accepted, so nothing was booked. Shall we pick another time?"
    return WorkflowResult(reply=_say(language, ar=ar, en=en), response_type=response_type)


def not_confirmed_reply(state: Any, result: WriteResult, kind: str, *, response_type: str) -> WorkflowResult:
    """The reply for any outcome other than CONFIRMED. After a refused credential the next step asks for a new code."""
    language = state.language
    if result.code == "REQUEST_CHANGED":
        ar, en = _WHAT[getattr(unresolved(state), "kind", None) or kind]
        return WorkflowResult(reply=_say(language, ar=f"البيانات اتغيرت من ساعة الطلب اللي مقدرتش أتأكد منه، فمش هقدر أتأكد بنفس الطلب ومبعتش حاجة. لسه مقدرتش أتأكد إذا كان {ar}، فالأفضل مراجعة الحجوزات مع المكان قبل أي طلب جديد.",
                                         en=f"The details changed since the request I could not confirm, so I cannot check it with the same request and sent nothing. I still could not confirm whether {en}; please check your bookings with the provider before asking again."),
                              response_type="write_request_changed")
    if result.code == "EARLIER_REQUEST_UNRESOLVED":
        return WorkflowResult(
            reply=_say(language,
                       ar="في طلب قبل كده مقدرتش أتأكد من نتيجته، وممكن يكون اتنفذ، فمش هبعت طلب جديد لحد ما نتيجته تبان. "
                          "مبعتش حاجة دلوقتي. الأفضل مراجعة الحجوزات مع المكان، أو نرجع للطلب الأول وأنا أتأكد منه بنفس الطلب.",
                       en="An earlier request of yours could not be confirmed and may have gone through, so I will not send a new one "
                          "until its outcome is known. Nothing was sent now. Please check your bookings with the provider, or go back to "
                          "that request and I will check it with the same request."),
            response_type="earlier_request_unresolved",
        )
    if result.outcome is Outcome.UNKNOWN:
        return unknown_reply(language, kind, response_type=response_type, again=result.attempt > 1)
    if result.http_status == 401:
        state.patient_credential = None
        state.patient_credential_expires_at = None
        state.patient_credential_operations = []
    return not_done_reply(language, result, kind, response_type=response_type)


_NO = re.compile(r"^\s*(?:لا|لأ|لاء|لا شكرا|خلاص|الغي|إلغي|سيبها|no|nope|cancel|stop|never ?mind)[\s.!،]*$", re.IGNORECASE)


def declines(message: str) -> bool:
    return bool(_NO.match(message or ""))


def set_aside_reply(state: Any, pending: PendingWrite) -> WorkflowResult:
    """The patient said no while an outcome is unknown: nothing is re-sent, and "nothing was done" is not claimed."""
    ar, en = _WHAT[pending.kind]
    pending.status = "set_aside"
    state.reset_operation(preserve_patient=True)
    return WorkflowResult(
        reply=_say(state.language,
                   ar=f"تمام، مش هبعت الطلب تاني. بس مقدرتش أتأكد إذا كان {ar}، فالأفضل مراجعة الحجوزات مع المكان قبل أي حجز جديد.",
                   en=f"Okay, I won't send it again. I still could not confirm whether {en}, so please check your bookings with "
                      "the provider before booking again."),
        response_type="write_outcome_unconfirmed",
    )


def recovery_prompt(state: Any, pending: PendingWrite, *, stage: str, pending_action: str) -> WorkflowResult:
    """After a NEW verification while an earlier write's outcome is unknown: nothing is replayed yet. The patient is asked, explicitly,
    whether to check it with the SAME request; a "yes" replays the same idempotency key, a "no" sets it aside (never "nothing happened")."""
    ar, en = _WHAT[pending.kind]
    state.stage = stage
    state.awaiting_confirmation = True
    state.pending_action = pending_action
    return WorkflowResult(
        reply=_say(state.language,
                   ar=f"تمام، الرقم اتأكد. بس لسه مقدرتش أتأكد إذا كان {ar} ولا لأ. أراجعه؟ مش هيتكرر.",
                   en=f"Thanks, the number is verified. I still could not confirm whether {en}. Shall I check? It will not be done twice."),
        response_type="confirm_unresolved_write")


def open_request_reply(state: Any, pending: PendingWrite) -> WorkflowResult:
    """07C-3 final: a change (here the visit mode) asked while the outcome of the request for the chosen time is still unknown. The
    chosen time is NOT dropped and nothing is sent; the step stays where it is, so a "yes" checks the same request (same key) and a
    "no" sets it aside, as before."""
    ar, en = _WHAT[pending.kind]
    return WorkflowResult(
        reply=_say(state.language,
                   ar=f"لسه مقدرتش أتأكد إذا كان {ar} ولا لأ، فمش هغير الميعاد ولا نوع الكشف دلوقتي. أراجعه الأول؟ مش هيتكرر.",
                   en=f"I still could not confirm whether {en}, so I will not change the time or the visit type now. Shall I check it first? "
                      "It will not be done twice."),
        response_type="write_outcome_open")


def awaiting_recovery(state: Any) -> PendingWrite | None:
    """An earlier write whose outcome is unknown and that the patient has not set aside."""
    pending = unresolved(state)
    return pending if pending is not None and pending.status in ("sending", "unknown") else None


def stop_workflow(state: Any) -> bool:
    """Stop whatever booking step is open (an emergency outranks it), so a later "yes" confirms nothing. An unresolved write is
    kept. True when there was a step to stop."""
    active = bool(state.awaiting_confirmation or state.operation_type or state.stage.startswith("awaiting_"))
    if active:
        state.reset_operation(preserve_patient=True)
        state.verification_intent = None
        state.verification_return_stage = None
        state.verification_challenge_id = None
    return active


async def reconcile_by_list(tools: Any, state: Any, *, credential: str | None) -> bool | None:
    """Cancel and reschedule only (their code may read appointments). True: the list shows it happened; False: it does not show
    it (which does not prove it will not); None: the list could not be read, or the session's phone is not the phone of the write
    (the journal holds no phone: the session's is checked against its keyed fingerprint). Read only."""
    pending = unresolved(state)
    if pending is None or pending.kind not in (CANCEL, RESCHEDULE) or not credential or not getattr(state, "phone", None):
        return None
    request = {"phone": state.phone, **pending.references}
    if not same_request(pending, state, request):
        logger.info("booking_reconcile_skipped kind=%s reason=not_the_same_request", pending.kind)
        return None
    try:
        listing = await tools.call("list_my_bookings", _patient_credential=credential, phone=state.phone, limit=20)
    except Exception as exc:  # noqa: BLE001
        logger.warning("booking_reconcile_read_failed error=%s", type(exc).__name__)
        return None
    items = listing.get("appointments") if isinstance(listing, dict) else None
    if not isinstance(items, list):
        return None
    wanted = str(pending.references.get("appointment_reference") or "").upper()
    found = next((i for i in items if isinstance(i, dict) and str(i.get("appointment_reference") or "").upper() == wanted), None)
    if pending.kind == CANCEL:
        # Folder 08 (WP5): the list holds UPCOMING ACTIVE appointments only (and at most 20), so an appointment missing from it may
        # be cancelled, past, completed or beyond the limit: absence proves nothing. A cancellation is settled only by the Backend
        # itself: the same request sent again with its original idempotency key (the Backend stores the change and its idempotency
        # record in one commit and replays the stored answer; app/services/appointment_service.py, idempotency_service.py).
        done = False
    else:
        done = found is not None and str(found.get("slot_id")) == str(pending.references.get("new_slot_id"))
    if done:
        state.pending_write = None
    logger.info("booking_reconcile_read kind=%s done=%s", pending.kind, done)
    return done
