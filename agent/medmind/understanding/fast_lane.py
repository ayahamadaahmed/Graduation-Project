"""Turns that code reads, with no model: the patient's WHOLE message is what the step asked for, a yes or a no, a correction of one
value, a pick among the options just shown, or a plain request for one operation. Anything longer, mixed, negated or unclear is
left to the planner. A lane never invents a value: it returns the patient's own words (or one of the offered option strings), and the
validator, the entity engine and the workflows check them again.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from medmind.entity_resolution import Entity, choose, normalize
from medmind.resolvers.date import resolve_date_reply
from medmind.resolvers.time import resolve_time_reply_candidates

from .expected_input import (
    CONFIRMATION_STAGES,
    calendar_date,
    clock_time,
    explicit_confirmation,
    list_choice,
    mobile_number,
    offered_name,
    only_digits,
    read_patient_name,
)
from .operation_change import detect_operations
from .tool_planner import ToolPlan

def _s(text: str) -> frozenset[str]:
    """A word set written in plain letters, folded the way messages are (hamza, ta marbuta, alef maqsura, diacritics)."""
    return frozenset(normalize(text).split())


_PHONE_STAGES = frozenset({"awaiting_phone", "awaiting_phone_confirmation", "awaiting_cancel_national_id", "awaiting_reschedule_national_id"})
_SELECTION_STAGES = frozenset({"awaiting_cancel_booking_selection", "awaiting_reschedule_booking_selection"})
_OFFERED = {"awaiting_doctor": ("offered_doctors", "doctor_name", "doctor"), "awaiting_service": ("offered_services", "service_name", "service"),
            "awaiting_specialty": ("offered_specialties", "specialty_name", "specialty")}
_NEGATION = _s("لا لأ لاء مش موش ما مفيش غير بدل بدلا الا no not dont don't never instead without except but")
MAX_PICK_WORDS = 6


def _plan(capability: str, reason: str, arguments: dict[str, str] | None = None, confirmation: str = "unknown") -> ToolPlan:
    return ToolPlan(status="selected", capability=capability, arguments=arguments or {}, confirmation=confirmation,
                    ambiguity_kind=None, correction_target=None, reason=reason)


def _words(message: str) -> list[str]:
    return normalize(message).split()


def _asks_something_else(message: str, words: list[str]) -> bool:
    """A question, a negation or another operation in the message: not a plain answer to the step."""
    return "?" in message or "؟" in message or any(w in _NEGATION for w in words) or bool(
        detect_operations(" ".join(words)) & {"appointment.cancel", "appointment.reschedule"})


# ------------------------------------------------------------------ what the step asked for
def _pick_offered(message: str, context: dict[str, Any], stage: str) -> str | None:
    """The offered option the patient points at: its exact name, number ("2", "التاني", "the last one") or one name that the entity
    engine resolves without approximation. Always one of the offered strings."""
    key, _, kind = _OFFERED[stage]
    offered = [str(n) for n in context.get(key) or [] if n]
    if not offered:
        return None
    exact = offered_name(message, offered)
    if exact is not None:
        return exact
    words = _words(message)
    if not 0 < len(words) <= MAX_PICK_WORDS or _asks_something_else(message, words):
        return None
    shown = [Entity(kind, str(i), (name,), data=name) for i, name in enumerate(offered, 1)]
    picked = choose(message, shown, kind=kind).selectable
    return None if picked is None else picked.data


def _read_expected(message: str, stage: str, context: dict[str, Any]) -> tuple[dict[str, str], str] | None:
    """(arguments, reason) when the whole message is what this step asked for. No arguments means the workflow step reads the
    message itself (a code, a list choice)."""
    if stage == "awaiting_verification_code":
        if mobile_number(message) is not None:
            return {}, "stage_fast_lane_code_step_phone"
        digits = only_digits(message)
        return ({}, "stage_fast_lane_code") if digits is not None and 4 <= len(digits) <= 8 else None
    if stage == "awaiting_national_id":
        digits = only_digits(message)
        return ({"national_id": digits}, "stage_fast_lane_national_id") if digits is not None and len(digits) == 14 else None
    if stage in _PHONE_STAGES and (phone := mobile_number(message)) is not None:
        return {"phone": phone}, "stage_fast_lane_phone"
    if stage in _SELECTION_STAGES and list_choice(message):
        return {}, "stage_fast_lane_choice"
    if stage in ("awaiting_time", "awaiting_reschedule_time"):
        found = clock_time(message) or _plain_time(message)
        if found is not None:
            return {"time_text": found}, "stage_fast_lane_time"
    if stage in ("awaiting_date", "awaiting_reschedule_date"):
        both = _date_and_time(message)                 # 07C-3: first, so "tomorrow at 11" keeps its time
        if both is not None:
            return both, "stage_fast_lane_date_time"
        found = calendar_date(message) or _plain_date(message)
        if found is not None:
            return {"date_text": found}, "stage_fast_lane_date"
    if stage in ("awaiting_patient_name", "awaiting_patient_name_correction"):
        name = read_patient_name(message)                    # the name never goes to a model, and no model can change it
        if name is not None:
            return {"patient_name": name}, "stage_fast_lane_patient_name"
    if stage in _OFFERED:
        name = _pick_offered(message, context, stage)
        if name is not None:
            return {_OFFERED[stage][1]: name}, "stage_fast_lane_offered"
    return None


def _plain_time(text: str) -> str | None:
    """A short message that is a time of day in the patient's words ("5 العصر", "سبعة الا ربع", "noon"): the message itself, which
    the workflow's own resolver reads. A bare number is a time only here, where a time was asked for."""
    words = _words(text)
    if not 0 < len(words) <= 5 or "?" in text or "؟" in text or any(w in _NEGATION - {"الا", "غير"} for w in words):
        return None
    return text.strip() if resolve_time_reply_candidates(text) else None


def _plain_date(text: str, today: date | None = None) -> str | None:
    words = _words(text)
    if not 0 < len(words) <= 5 or "?" in text or "؟" in text or any(w in _NEGATION for w in words):
        return None
    if resolve_date_reply(text, today=today) is None:
        return None
    # 07C-3: a number beside a day word ("بكرة 5", "tomorrow at 11") is not part of that day: the message is not only a date
    without_numbers = re.sub(r"[0-9\u0660-\u0669]+", " ", text)
    if without_numbers.strip() != text.strip() and re.search(r"[^\W\d_]", without_numbers) and \
            resolve_date_reply(without_numbers, today=today) is not None:
        return None
    return text.strip()


_CLOCK_CUES = _s("الساعه ساعه at الصبح الضهر العصر المغرب بالليل صباحا مساء am pm morning noon afternoon evening night")


def _date_and_time(text: str) -> dict[str, str] | None:
    """07C-3: "بكرة الساعة 5" / "tomorrow at 11" / "bokra el sa3a 5": the WHOLE message is one day and one time, in this order or the
    other, the time with a clock word or a colon (a bare number next to a day may be a date). Both are the patient's own words; anything
    left over (a doctor, a question, a negation) is not read here."""
    if "?" in text or "؟" in text:
        return None
    tokens = [t for t in re.split(r"[\s،,]+", text.strip()) if t]
    if not 2 <= len(tokens) <= 7 or any(w in _NEGATION - {"الا", "غير"} for w in _words(text)):
        return None
    for cut in range(1, len(tokens)):
        for day, clock in ((tokens[:cut], tokens[cut:]), (tokens[cut:], tokens[:cut])):
            day_text, clock_text = " ".join(day), " ".join(clock)
            from medmind.resolvers.franco import franco_to_arabic

            cued = ":" in clock_text or bool(_CLOCK_CUES & set(_words(franco_to_arabic(clock_text))))
            clock_text = re.sub(r"(?i)^(?:at|@)\s+", "", clock_text)            # "at 11": the workflow reads "11" against the day's times
            if cued and clock_text and _plain_date(day_text) is not None and (clock_time(clock_text) or _plain_time(clock_text)):
                return {"date_text": day_text, "time_text": clock_text}
    return None


# ------------------------------------------------------------------ a correction: marker + one value
_MARKERS = _s("لا لأ لاء غلط قصدي اقصد اقصدي بالاصح تصحيح معلش اسف no sorry actually correction oops wait "
               "خليها خليه خلي خليهولي خليهالي غيرها غيره خليني make change switch la2 laa")          # 07C-3: "خليها الساعة 6", "make it 6 pm"
_CORRECTION_FILLER = _s("هو هي هيه الساعه ساعه الرقم رقمي رقم اليوم يوم it is its to be at on make the my number time date day was i meant mean "
                        "خليها خليه خلي خليهولي خليهالي غيرها غيره خليني بدل change switch instead")
_CORRECTION_WORDS = _s("مش ما كده كدا that not no")
_CORRECTABLE = {"awaiting_confirmation": ("time_text", "date_text"), "awaiting_reschedule_confirmation": ("time_text", "date_text"),
                "awaiting_phone_confirmation": ("phone",)}


_TIME_CUES = _s("الساعه ساعه at time")


def _correction(message: str, stage: str) -> dict[str, str] | None:
    """"لا مش كده، الساعة 6" / "sorry, I meant tomorrow" / "no, 01012345678": a marker and ONE new value of a field this step shows."""
    fields = _CORRECTABLE.get(stage)
    words = _words(message)
    if not fields or len(words) < 2 or len(words) > 8 or "?" in message or "؟" in message:
        return None
    if words[0] not in _MARKERS and not (words[0] == "i" and words[1] in ("meant", "mean")):
        return None
    dropped = _MARKERS | _CORRECTION_FILLER | _CORRECTION_WORDS
    value = " ".join(t for t in re.split(r"[\s،,.;:!]+", message) if t and not set(normalize(t).split()) <= dropped)   # the patient's own spelling
    if not value:
        return None
    if "phone" in fields:
        phone = mobile_number(value)
        return {"phone": phone} if phone else None
    cue = bool(_TIME_CUES & set(words)) or ":" in message
    has_time = bool(resolve_time_reply_candidates(value)) and (cue or not value.replace(" ", "").isdigit())    # a bare number is no time
    has_date = resolve_date_reply(value) is not None
    if has_time and not has_date and "time_text" in fields:
        return {"time_text": value}
    if has_date and not has_time and "date_text" in fields:
        return {"date_text": value}
    return None


# ------------------------------------------------------------------ a plain request for one operation
_WANT = _s("عايز عايزه عاوز عاوزه نفسي محتاج محتاجه ممكن لو سمحت من فضلك انا ا i want to need would like can could please a an new the my make "
           "3ayez 3ayza 3awez 3awza momken mmkn ana law sama7t lw el")                                   # 07C-3: Franco
_NOUNS = _s("حجز الحجز ميعاد الميعاد موعد الموعد ميعادي موعدي حجزي حجوزاتي مواعيدي كشف appointment appointments booking bookings reservation "
            "7agz el7agz 7agzy ma3ad mi3ad ma3ady mi3ady kashf")
_INTENTS = (
    ("appointment.create", _s("احجز احجزلي احجزي حجز book reserve schedule a7gez a7gezly e7gez"), _s("جديد new gedid")),
    ("appointment.cancel", _s("الغي الغيلي الغاء الغيه ألغي cancel alghi elghi alghy elghy"), frozenset()),
    ("appointment.reschedule", _s("غير غيّر اغير غيره اغيره اجل أجل اأجل reschedule postpone move change ghayar aghayar a2agel"), _s("time")),
    ("appointment.search", _s("مواعيدي حجوزاتي appointments bookings"), _s("show list view see check شوف اشوف عرض اعرض")),
)


def _intent(message: str, allowed: frozenset[str] | None) -> str | None:
    """The message is only a request for one operation ("عايز احجز", "I want to cancel my appointment"): no doctor, date or other
    detail in it that a model would have to read. Nothing is returned for a negated, questioning or mixed message."""
    words = _words(message)
    if not 0 < len(words) <= 7 or any(w in _NEGATION - {"غير"} for w in words):
        return None
    found = None
    for capability, verbs, extras in _INTENTS:
        if not any(w in verbs for w in words):
            continue
        if found is not None:
            return None                                       # two operations: a model decides
        if capability == "appointment.search" and not ({"my", "مواعيدي", "حجوزاتي"} & set(words)):
            continue
        if all(w in _WANT or w in _NOUNS or w in verbs or w in extras for w in words):
            found = capability
        else:
            return None
    if found is not None and (allowed is None or found in allowed):
        return found
    return None


# ------------------------------------------------------------------ the entry point
# ------------------------------------------------------------------ 07C-3 final: a change of visit mode after a time was chosen
# The message must be ONLY that change: one mode stated positively (the other may be named after "instead of" / "بدل" / "not"), no
# question, and every other word from this closed list (folded like consultation_policy: hamza -> ا, ة -> ه, ى -> ي, lower case).
# "I paid online", "is the online visit cheaper", "online?", "online or in person", "not online" are never read here.
_MODE_CHANGE_WORDS = frozenset((
    "actually make it change switch to please pls plz i want would like prefer d rather let s lets go with an a the one "
    "appointment visit consultation booking sorry ok okay then can we could just oh wait so better be should its that need my me "
    "for as instead of than "
    "لا خليها خليه خلي خليني خليهولي خليهالي خليهلي غيرها غيره اغيرها اغيره نخليها اخليها عايز عايزه عاوز عاوزه محتاج محتاجه "
    "ممكن لو سمحت من فضلك كده كدا يكون تكون يبقي تبقي الكشف كشف الحجز حجز الميعاد ميعاد بقي طيب معلش اسف انا احسن افضل بدل "
    "khaliha 5aliha khalih 5alih khaleeha 5aleeha khalliha 3ayez 3ayza 3awez 3awza momken mmkn law lw sama7t el kashf 7agz ma3ad "
    "mi3ad yeb2a teb2a ykon tkon yekon tekon ana tayeb tyb b2a ba2a keda kda ahsan a7san badal bdal"
).split())
_OLD_PLACE_WORDS = frozenset("العياده عياده clinic 3eyada 3yada".split())   # "بدل العيادة": the in-person visit being replaced


def _mode_change(message: str, context: dict[str, Any]) -> bool:
    """True when the message only changes the visit mode of the time already chosen (context ``switchable_slot_mode``: set by the
    understanding context only where the workflow can switch it). The workflow itself reads the mode again from the message."""
    from medmind.consultation_policy import stated_modes_and_rest

    chosen = context.get("switchable_slot_mode")
    if chosen not in ("online", "in_person") or "?" in message or "؟" in message:
        return False
    modes, rest = stated_modes_and_rest(message)
    if len(modes) != 1 or next(iter(modes)) == chosen or len(rest) > 10:
        return False
    allowed = _MODE_CHANGE_WORDS | (_OLD_PLACE_WORDS if modes == {"online"} else frozenset())
    return all(word in allowed for word in rest)


def read_by_code(message: str, context: dict[str, Any] | None = None, allowed_capabilities: frozenset[str] | None = None) -> ToolPlan | None:
    """The plan for a turn that needs no model, or None."""
    context = context or {}
    stage = str(context.get("stage") or "")
    active = str(context.get("active_capability") or "")
    if active and allowed_capabilities is not None and active not in allowed_capabilities:
        return None                       # a workflow this tenant may not run reads nothing here: the planner path decides what the turn means
    if active and stage in CONFIRMATION_STAGES:
        answer = explicit_confirmation(message, stage)
        if answer is not None:
            return _plan(active, "confirmation_fast_lane", confirmation=answer)
    if active in ("appointment.create", "appointment.reschedule") and _mode_change(message, context):
        return _plan(active, "fast_lane_mode_change")       # no argument: the workflow reads the mode from the message (note_stated_mode)
    if active.startswith("appointment."):
        read = _read_expected(message, stage, context)
        if read is not None:
            return _plan(active, read[1], read[0])
        corrected = _correction(message, stage)
        if corrected is not None:
            return _plan(active, "fast_lane_correction", corrected)
    if not active or stage in ("", "new"):
        capability = _intent(message, allowed_capabilities)
        if capability is not None:
            return _plan(capability, "fast_lane_intent")
    return None
