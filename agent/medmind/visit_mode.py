"""In-person and online appointments in the provider's Booking and Reschedule workflows.

The backend keeps the visit mode on every slot. The patient's words decide the mode only when they state it (the same phrases Global
AI reads, medmind.consultation_policy); otherwise both modes are listed and online times are marked. A slot without a mode is an
in-person slot (the backend's rule). The mode is never chosen for the patient, and the slot id that is booked carries it.
"""
from __future__ import annotations

from typing import Any

from medmind.consultation_policy import refused_modes, stated_modes_and_rest

ONLINE = "online"
IN_PERSON = "in_person"


def mode_of(slot: Any) -> str:
    return getattr(slot, "consultation_mode", None) or IN_PERSON


def note_stated_mode(state: Any, message: str) -> bool:
    """Keep the mode the message states. True when it differs from the mode of the time already chosen.

    A refused mode ("مش عايز أونلاين") is never kept: when it was the stored one it is forgotten, and both kinds of times are listed again."""
    # 07C-3 final: "online instead of in person" / "أونلاين بدل العيادة" state ONE mode (the replaced one is not stated); the same
    # reading as the deterministic reader, so both agree on what the patient asked for
    modes, _ = stated_modes_and_rest(message)
    if len(modes) != 1:
        if not modes and state.consultation_mode in refused_modes(message):
            state.consultation_mode = None
        return False
    stated = next(iter(modes))
    state.consultation_mode = stated
    chosen = state.slot_consultation_mode
    return chosen is not None and chosen != stated


def stated_mode_differs(state: Any, message: str) -> bool:
    """The message states one mode, different from the chosen time's mode; nothing is changed in the session."""
    modes, _ = stated_modes_and_rest(message)
    chosen = state.slot_consultation_mode
    return len(modes) == 1 and chosen is not None and chosen not in modes


def time_label(slot: Any, language: str) -> str:
    """'13:00', or '13:00 (أونلاين)' for an online time."""
    text = slot.start_time[:5]
    if mode_of(slot) != ONLINE:
        return text
    return f"{text} (online)" if language == "en" else f"{text} (أونلاين)"


def keep_requested_mode(state: Any, slots: list[Any]) -> list[Any]:
    """The loaded times of the mode the patient asked for (all of them when no mode was stated)."""
    wanted = state.consultation_mode
    if wanted is None or not filters_apply(state):
        return slots
    return [slot for slot in slots if mode_of(slot) == wanted]


def slot_mode(state: Any, slot_id: str | None) -> str | None:
    """The backend's mode of a loaded slot, or None when that slot is not among the loaded ones."""
    for slot in state.recent_slots:
        if slot.id == slot_id:
            return mode_of(slot)
    return None


def online_notice(language: str) -> str:
    return "Note: this is an online consultation." if language == "en" else "ملحوظة: ده كشف أونلاين."


def no_slots_hint(state: Any) -> str | None:
    """Said under "no times that day" when the patient asked for one mode: the other mode can still be asked for."""
    if state.consultation_mode == ONLINE:
        return ("I only looked for online times; say \"in person\" to see clinic times."
                if state.language == "en" else "أنا دورت على مواعيد الأونلاين بس؛ ولو المطلوب مواعيد العيادة، كفاية كلمة \"في العيادة\".")
    if state.consultation_mode == IN_PERSON:
        return ("I only looked for in-person times; say \"online\" to see online times."
                if state.language == "en" else "أنا دورت على مواعيد العيادة بس؛ ولو المطلوب الأونلاين، كفاية كلمة \"أونلاين\".")
    return None


def switched_text(state: Any, times: list[str]) -> str:
    """The mode was changed after a time was chosen: the chosen time is dropped and the times of the new mode are offered."""
    online = state.consultation_mode == ONLINE
    if state.language == "en":
        kind = "online" if online else "in-person"
        if times:
            return f"Okay, {kind}. The {kind} times are: {', '.join(times)}. Which time would you like?"
        return f"Okay, {kind}. There are no {kind} times that day. Which other date would you like?"
    kind = "أونلاين" if online else "في العيادة"
    if times:
        return f"تمام، {kind}. المواعيد المتاحة: {'، '.join(times)}. أنهي ساعة تناسب حضرتك؟"
    return f"تمام، {kind}. مفيش مواعيد {kind} في اليوم ده. نشوف يوم تاني؟"


_FINISHED = frozenset({"booking_completed", "booking_cancelled_before_create", "reschedule_completed"})
_NO_TIMES = frozenset({"no_slots", "no_reschedule_slots", "slot_unavailable_no_alternatives",      # 07C-3: a refused time
                       "reschedule_slot_unavailable_no_alternatives"})
_CONFIRMATIONS = frozenset({"booking_confirmation", "ask_confirmation", "phone_confirmation", "reschedule_confirmation",
                            "ask_reschedule_confirmation"})


def filters_apply(state: Any) -> bool:
    """The stated mode narrows loaded times only while the operation it was said in is still running."""
    return state.operation_type is not None and state.stage not in _FINISHED


def with_mode_notes(state: Any, result: Any, *, slot_id: str | None) -> Any:
    """
    Keep the chosen time's mode in the session and add what the patient must know to the workflow's reply: an online visit is said
    before it is confirmed, and "no times" says which mode was looked for.
    """
    if not result.handled:
        return result
    if slot_id is None:
        state.slot_consultation_mode = None
    else:
        state.slot_consultation_mode = slot_mode(state, slot_id) or state.slot_consultation_mode
    if result.response_type in _NO_TIMES:
        hint = no_slots_hint(state)
        if hint:
            return result.model_copy(update={"reply": f"{result.reply}\n{hint}"})
    if result.response_type in _CONFIRMATIONS and state.slot_consultation_mode == ONLINE:
        return result.model_copy(update={"reply": f"{online_notice(state.language)}\n{result.reply}"})
    return result
