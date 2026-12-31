"""Folder 07C-3: the chosen time was refused by the Backend because it can no longer be booked.

Before 07C-3 a doctor booking refused with ``SLOT_UNAVAILABLE`` (HTTP 409) left the conversation at the confirmation step, so the next
"yes" sent the SAME refused time again with a NEW idempotency key (the 07C-0 characterization, ``write_refused_slot_taken``). Now:

  * only a definitive Backend refusal of the TIME counts (the codes below, read from ``app/services``); any other refusal keeps its
    existing reply;
  * the refused time is dropped from the session (slot, time, the pending confirmation and the remembered time words), the times of
    the same day are read again from the Backend and offered without the refused one, and a new time needs a NEW summary and a NEW
    "yes": nothing is re-sent by itself;
  * a first request refused this way did not book anything (the Backend said so). A REPLAY of an open request (same key, attempt 2+)
    refused this way is not taken as proof by itself: the patient's own bookings are read (read only) and the earlier request is
    reported as made when the list shows it; when the list cannot be read, the reply says that it could not be confirmed, never that
    nothing was booked;
  * the patient's verification, identity and the transaction journal are not touched here (``send_write`` already cleared the journal
    entry of a refused request).
"""
from __future__ import annotations

import logging
from typing import Any

from medmind.state.updater import apply_tool_observation
from medmind.workflows.transaction import BOOK, BOOK_LAB, RESCHEDULE, Outcome, WriteResult
from medmind.workflows.types import WorkflowResult
from medmind.workflows.when import clock_text, day_text, slot_text

logger = logging.getLogger("uvicorn.error")

# The Backend's codes for "this time cannot be booked" (app/services/appointment_service.py, lab_booking_service.py). SLOT_NOT_AVAILABLE
# is not emitted by this Backend; it is the code the earlier test doubles used and is kept so those refusals are read the same way.
SLOT_GONE: dict[str, frozenset[str]] = {
    BOOK: frozenset({"SLOT_UNAVAILABLE", "SLOT_NOT_AVAILABLE", "SLOT_NOT_FOUND", "PAST_SLOT", "BOOKING_CONFLICT", "BOOKING_NOT_ALLOWED",
                     "SLOT_SCHEDULE_CONFLICT", "SLOT_OVERLAP"}),
    RESCHEDULE: frozenset({"NEW_SLOT_UNAVAILABLE", "NEW_SLOT_NOT_FOUND", "PAST_NEW_SLOT", "SLOT_UNAVAILABLE", "SLOT_NOT_AVAILABLE", "SLOT_NOT_FOUND",
                         "PAST_SLOT", "LAB_CAPACITY_EXHAUSTED", "LAB_SLOT_UNAVAILABLE", "LAB_SLOT_NOT_FOUND", "LAB_APPOINTMENT_CONFLICT", "LAB_ALREADY_BOOKED",
                         "LAB_TEST_ALREADY_BOOKED_SAME_DAY"}),
    BOOK_LAB: frozenset({"LAB_CAPACITY_EXHAUSTED", "LAB_SLOT_UNAVAILABLE", "LAB_SLOT_NOT_FOUND", "LAB_APPOINTMENT_CONFLICT", "PAST_SLOT",
                         "LAB_BOOKING_CONFLICT", "LAB_SLOT_SCHEDULE_CONFLICT", "LAB_SLOT_OVERLAP", "BOOKING_NOT_ALLOWED"}),
}
# the time is free, but not for this service: other times are offered
NOT_FOR_THIS_TIME = frozenset({"SERVICE_LONGER_THAN_SLOT", "SERVICE_NOT_OFFERED_ONLINE", "DOCTOR_SERVICE_MISMATCH", "DOCTOR_BRANCH_MISMATCH"})
OVERLAP = "PATIENT_TIME_OVERLAP"                              # the time is free, but this patient is with another doctor then (B-14)
_ACTIVE = frozenset({"confirmed", "booked", "pending", "scheduled", "checked_in"})


def slot_gone(write: WriteResult, kind: str) -> bool:
    return write.outcome is Outcome.REJECTED and (write.code in SLOT_GONE.get(kind, frozenset()) or write.code == OVERLAP and kind in (BOOK, RESCHEDULE))


def _say(language: str, *, ar: str, en: str) -> str:
    return en if language == "en" else ar


def forget_time(state: Any) -> None:
    """The refused time leaves the session; the doctor, the day, the service and the patient stay."""
    state.awaiting_confirmation = False
    state.pending_action = None
    state.slot_id = None
    state.slot_time = None
    state.slot_consultation_mode = None
    pending = dict(getattr(state, "pending_operation_entities", None) or {})
    if "time_text" in pending:
        pending.pop("time_text", None)
        state.pending_operation_entities = pending


def keep_unresolved(state: Any, write: WriteResult) -> None:
    """The replayed request's journal entry stays, set aside: its outcome is not known, so no different write may be sent until it is
    (``send_write`` refuses one with EARLIER_REQUEST_UNRESOLVED), exactly like a request the patient set aside."""
    if write.earlier is not None and getattr(state, "pending_write", None) is None:
        write.earlier.status = "set_aside"
        state.pending_write = write.earlier


async def own_booking_at(tools: Any, state: Any, *, slot_id: Any, lab: bool = False) -> dict | bool | None:
    """Read only. The patient's active booking at this slot (a dict), False when the list was read and shows none, None when it could
    not be read or may be incomplete."""
    if not getattr(state, "patient_credential", None) or not getattr(state, "phone", None) or slot_id is None:
        return None
    try:
        listing = await tools.call("list_my_bookings", _patient_credential=state.patient_credential, phone=state.phone, limit=20)
    except Exception as exc:  # noqa: BLE001 - a read that fails proves nothing
        logger.info("slot_refusal_list_unreadable error=%s", type(exc).__name__)
        return None
    items = listing.get("appointments") if isinstance(listing, dict) else None
    if not isinstance(items, list):
        return None
    key = "lab_slot_id" if lab else "slot_id"
    for item in items:
        if isinstance(item, dict) and str(item.get(key)) == str(slot_id) and str(item.get("status") or "").lower() in _ACTIVE:
            return item
    return False if len(items) < 20 else None


async def earlier_request_outcome(tools: Any, state: Any, write: WriteResult, *, kind: str, slot_id: Any) -> WorkflowResult | None:
    """For a REPLAY refused as "time gone": the earlier request may be the one that took the time. None when this is a first request,
    or when the patient's bookings show that nothing was booked at that time (the caller then goes on as for a first request)."""
    if write.attempt <= 1:
        return None
    found = await own_booking_at(tools, state, slot_id=slot_id, lab=kind == BOOK_LAB)
    logger.info("slot_refusal_replay kind=%s list=%s", kind, "booked" if isinstance(found, dict) else found)
    language = state.language
    if isinstance(found, dict):
        reference = str(found.get("appointment_reference") or "").strip()
        forget_time(state)
        state.slot_id = str(slot_id)
        state.appointment_reference = reference or None
        state.stage = "booking_completed"
        return WorkflowResult(
            reply=_say(language, ar=f"الطلب اللي فات اتنفذ فعلاً، والحجز موجود في حجوزات حضرتك. رقم الحجز: {reference}",
                       en=f"The earlier request did go through, and the booking is in your bookings. Booking reference: {reference}"),
            response_type="booking_created", data={"appointment_reference": reference, "confirmed_by": "bookings_list"})
    if found is None:
        keep_unresolved(state, write)
        state.reset_operation(preserve_patient=True)              # as for a request the patient set aside: the entry is kept
        return WorkflowResult(
            reply=_say(language,
                       ar="الميعاد ده مبقاش متاح، ومقدرتش أتأكد إذا كان الطلب اللي فات هو اللي حجزه. الأفضل مراجعة الحجوزات مع المكان قبل "
                          "أي حجز جديد.",
                       en="That time is no longer available, and I could not confirm whether your earlier request is the one that took it. "
                          "Please check your bookings with the provider before booking again."),
            response_type="write_outcome_unconfirmed")
    return None


async def offer_other_times(load: Any, state: Any, *, day: Any, refused_slot: Any, refused_time: str | None,
                            kind: str, time_stage: str, date_stage: str, code: str | None = None) -> WorkflowResult:
    """The same day's times, read again from the Backend, without the refused one. The patient picks one, sees a new summary and says
    yes again before anything is sent."""
    language = state.language
    when, said = f"{clock_text(state, refused_time)} " if refused_time else "", day_text(state, day)
    unchanged_ar = "والحجز زي ما هو" if kind == RESCHEDULE else "والحجز ما اتعملش"
    unchanged_en = "your appointment is unchanged" if kind == RESCHEDULE else "nothing was booked"
    lead_ar = f"للأسف ميعاد {when}يوم {said} مبقاش متاح، {unchanged_ar}."
    lead_en = f"Sorry, the {when}time on {said} is no longer available, so {unchanged_en}."
    if code == OVERLAP:
        lead_ar = f"فيه ميعاد تاني مع دكتور متداخل مع {when}يوم {said}، {unchanged_ar}."
        lead_en = f"You already have another doctor's appointment that overlaps {when}on {said}, so {unchanged_en}."
    elif code == "LAB_ALREADY_BOOKED":
        lead_ar = f"فيه حجز تاني لحضرتك في المعمل في نفس ميعاد {when}يوم {said}، {unchanged_ar}."
        lead_en = f"You already have another booking at this laboratory at {when}on {said}, so {unchanged_en}."
    elif code == "LAB_TEST_ALREADY_BOOKED_SAME_DAY":          # no other time of that day would do
        state.stage, state.recent_slots, state.new_slot_date = date_stage, [], None
        return WorkflowResult(
            reply=_say(language, ar=f"المعمل ما بيقبلش نفس التحليل مرتين في يوم واحد، فمينفعش يوم {said}، {unchanged_ar}. أنهي يوم تاني يناسب حضرتك؟",
                       en=f"The laboratory does not take the same test twice on one day, so {said} is not possible and {unchanged_en}. Which other day would suit you?"),
            response_type="reschedule_same_day_test")
    read = False
    state.recent_slots = []                            # the old list is never offered again
    if day:
        try:
            read = await load(state, str(day)) is not False
        except Exception as exc:  # noqa: BLE001 - the times could not be read: the patient is asked for a day instead
            logger.info("slot_refusal_times_unreadable error=%s", type(exc).__name__)
    prefix = "reschedule_slot_unavailable" if kind == RESCHEDULE else "slot_unavailable"
    if not read:
        state.stage = date_stage
        return WorkflowResult(
            reply=_say(language, ar=f"{lead_ar} مقدرتش أجيب المواعيد المتاحة دلوقتي. أنهي يوم يناسب حضرتك؟",
                       en=f"{lead_en} I could not read the available times right now. Which day would suit you?"),
            response_type=prefix)
    state.recent_slots = [slot for slot in state.recent_slots if str(getattr(slot, "id", "")) != str(refused_slot)]
    times = [slot_text(state, slot) for slot in state.recent_slots]
    if not times:
        state.stage = date_stage
        return WorkflowResult(
            reply=_say(language, ar=f"{lead_ar} ومفيش مواعيد تانية متاحة في اليوم ده. نشوف يوم تاني؟",
                       en=f"{lead_en} There are no other available times that day. Shall we look at another day?"),
            response_type=f"{prefix}_no_alternatives", data={"date": str(day)})
    state.stage = time_stage
    return WorkflowResult(
        reply=_say(language, ar=f"{lead_ar} المواعيد المتاحة دلوقتي يوم {said}: {'، '.join(times)}. أنهي ساعة تناسب حضرتك؟",
                   en=f"{lead_en} The times available now on {said} are: {', '.join(times)}. Which time would you like?"),
        response_type=f"{prefix}_alternatives", data={"date": str(day), "available_times": times})


async def booking_slot_refused(tools: Any, state: Any, write: WriteResult) -> WorkflowResult:
    """A doctor booking whose time the Backend refused (``slot_gone``)."""
    refused_slot, refused_time = state.slot_id, (str(state.slot_time)[:5] if state.slot_time else None)
    logger.info("booking_slot_refused code=%s attempt=%d", write.code, write.attempt)
    earlier = await earlier_request_outcome(tools, state, write, kind=BOOK, slot_id=refused_slot)
    if earlier is not None:
        return earlier
    forget_time(state)

    async def load(state: Any, day: str) -> bool:
        slots = await tools.call("list_available_slots", doctor_id=state.doctor_id, slot_date=day, limit=100) if state.doctor_id else "no doctor"
        if isinstance(slots, str):                     # a tool error answered as text: not a list
            return False
        apply_tool_observation(state=state, tool_name="list_available_slots", data=slots)
        return True

    return await offer_other_times(load, state, day=state.slot_date, refused_slot=refused_slot,
                                   refused_time=refused_time, kind=BOOK, time_stage="awaiting_time", date_stage="awaiting_date",
                                   code=write.code)


async def reschedule_slot_refused(load: Any, state: Any, write: WriteResult, *, time_stage: str, date_stage: str) -> WorkflowResult:
    """A move whose NEW time the Backend refused. ``load(state, day)`` reads that day's times again (a doctor's or a laboratory's). The current appointment is unchanged (the Backend refused the move)."""
    refused_slot, refused_time = state.new_slot_id, (str(state.new_slot_time)[:5] if state.new_slot_time else None)
    logger.info("reschedule_slot_refused code=%s attempt=%d", write.code, write.attempt)
    state.awaiting_confirmation = False
    state.pending_action = None
    state.new_slot_id = None
    state.new_slot_time = None
    if write.attempt > 1 and write.code != OVERLAP and state.booking_kind != "lab":      # a laboratory move that was done is replayed, never refused
        # a replay of an open move refused because the new time is taken: the earlier move may be what took it
        keep_unresolved(state, write)
        state.reset_operation(preserve_patient=True)
        return WorkflowResult(
            reply=_say(state.language,
                       ar="الميعاد الجديد مبقاش متاح، ومقدرتش أتأكد إذا كان طلب التغيير اللي فات هو اللي اتنفذ. الأفضل مراجعة الحجوزات مع المكان.",
                       en="The new time is no longer available, and I could not confirm whether your earlier change request went through. "
                          "Please check your bookings with the provider."),
            response_type="write_outcome_unconfirmed")
    pending = dict(getattr(state, "pending_operation_entities", None) or {})
    if pending.pop("time_text", None) is not None:
        state.pending_operation_entities = pending
    return await offer_other_times(load, state, day=state.new_slot_date, refused_slot=refused_slot,
                                   refused_time=refused_time, kind=RESCHEDULE, time_stage=time_stage, date_stage=date_stage, code=write.code)

