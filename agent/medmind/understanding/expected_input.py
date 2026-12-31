"""Readers for the inputs a step is expecting, and the rules a model-made value must pass.

The conversation state says what the agent asked for. When the patient's WHOLE message is that thing (a phone, a national ID, a
code, a list choice, a time, a yes or a no), code reads it and no model is asked. Anything longer or mixed goes to the models as
before. Booking, cancellation and rescheduling are confirmed only by words read here, never by a model's judgement alone.

No new component: the existing confirmation and stage fast lanes use these functions.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from medmind.entity_resolution.normalize import ASCII_DIGITS as _DIGITS            # the one digit table
from medmind.entity_resolution.normalize import normalize as normalize_words      # the one text normalization
from medmind.entity_resolution.normalize import to_ascii_digits


def _set(words: str) -> frozenset[str]:
    return frozenset(normalize_words(words).split())


# ------------------------------------------------------------------ confirmation
CONFIRMATION_STAGES = frozenset({
    "awaiting_confirmation", "awaiting_phone_confirmation", "awaiting_cancel_confirmation", "awaiting_reschedule_confirmation",
})
_YES_CORE = _set("ايوه ايوا ايوة اه آه نعم اكد أكد اكدي أكدي اكده أكده اكدلي أكدلي تاكيد تأكيد موافق موافقة تمام ماشي اوك اوكي "
                 "اكيد طبعا yes yeah yep confirm confirmed sure ok okay aywa ayowa aiwa ayoa a7 akid akeed tamam tmam mashy mashi "
                 "يلا اوكيه ah aah aywah ayoh ewa akked yalla ahead proceed")                       # 07C-3: Egyptian / Franco / English
_FILLER = _set("يا ريت لو سمحت من فضلك كده بس بقي ده دي كل حاجه حاجة و الله فندم دكتور please thanks thank you it that the is "
               "this go ahead do i my me for now شكرا مرسي")
_STAGE_WORDS = {   # words that mean "yes, do it" only at that step
    "awaiting_confirmation": _set("احجز أحجز احجزه احجزي احجزلي حجز الحجز المعاد الميعاد ثبت ثبته book booking appointment"),
    "awaiting_phone_confirmation": _set("صح صحيح مظبوط مضبوط الرقم رقمي correct right number"),
    "awaiting_cancel_confirmation": _set("الغي ألغي الغيه ألغيه الغيها الغاء إلغاء الالغاء الإلغاء الحجز المعاد الميعاد "
                                         "cancel cancellation booking appointment"),
    "awaiting_reschedule_confirmation": _set("غير غيّر غيره غيريه التغيير التأجيل أجله المعاد الميعاد الحجز change move "
                                             "reschedule booking appointment"),
}
_NO_CORE = _set("لا لأ لاء no nope nah la laa la2")
_NO_FILLER = _set("shukran شكرا مرسي مش عايز عايزه عاوز عاوزه محتاج دلوقتي خلاص thanks thank you not now don't dont please") | _FILLER


def explicit_confirmation(message: str | None, stage: str | None) -> str | None:
    """"yes" or "no" when the whole message says so for this step, else None. A question is never a yes."""
    text = str(message or "")
    if "?" in text or "؟" in text:
        return None
    words = normalize_words(text).split()
    if not words or len(words) > 8:
        return None
    if words[0] in _NO_CORE:
        return "no" if all(w in _NO_CORE or w in _NO_FILLER for w in words) else None
    stage_words = _STAGE_WORDS.get(str(stage or ""), frozenset())
    action = {"awaiting_confirmation": _set("احجز أحجز احجزه احجزي احجزلي ثبت ثبته book"),
              "awaiting_phone_confirmation": _set("صح صحيح مظبوط مضبوط correct right"),
              "awaiting_cancel_confirmation": _set("الغي ألغي الغيه ألغيه الغيها cancel"),
              "awaiting_reschedule_confirmation": _set("غير غيّر غيره غيريه أجله change move reschedule")}.get(str(stage or ""), frozenset())
    if not any(w in _YES_CORE or w in action for w in words):
        return None
    return "yes" if all(w in _YES_CORE or w in _FILLER or w in stage_words for w in words) else None


# ------------------------------------------------------------------ identifiers and choices
_NUMERIC = re.compile(r"^[\s\-+().]*\d[\d\s\-+().]*$")
_EGYPT_MOBILE = re.compile(r"^01[0125]\d{8}$")


def only_digits(message: str | None) -> str | None:
    """The digits of a message that is nothing but a number (spaces, hyphens, +, brackets allowed), else None."""
    text = str(message or "").translate(_DIGITS).strip().rstrip(".")
    return re.sub(r"\D", "", text) if _NUMERIC.fullmatch(text) else None


def mobile_number(message: str | None) -> str | None:
    digits = only_digits(message)
    if digits is None:
        return None
    if digits.startswith("0020"):
        digits = "0" + digits[4:]
    elif digits.startswith("20") and len(digits) == 12:
        digits = "0" + digits[2:]
    return digits if _EGYPT_MOBILE.fullmatch(digits) else None


_CHOICE_WORDS = _set("اول الاول الاولي تاني التاني ثاني الثاني تالت التالت ثالث الثالث رابع الرابع خامس الخامس "
                     "first second third fourth fifth 1 2 3 4 5 1st 2nd 3rd 4th 5th")
_CHOICE_FILLER = _set("رقم الحجز المعاد الميعاد واحد the one appointment booking number")


def list_choice(message: str | None) -> bool:
    words = normalize_words(message).split()
    return (0 < len(words) <= 4 and sum(w in _CHOICE_WORDS for w in words) == 1
            and all(w in _CHOICE_WORDS or w in _CHOICE_FILLER for w in words))


_CLOCK = re.compile(r"^\s*(?:(?:الساعة|الساعه|at)\s+)?(\d{1,2}:\d{2})\s*(?:am|pm|a\.m\.|p\.m\.|ص|م|صباحا|مساء|الصبح|بالليل)?\s*\.?\s*$",
                    re.IGNORECASE)
_DATE = re.compile(r"^\s*(?:(?:يوم|on)\s+)?(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}(?:/\d{4})?)\s*\.?\s*$", re.IGNORECASE)


def clock_time(message: str | None) -> str | None:
    """The message itself when it is only a clock time (the workflow's own resolver reads it)."""
    text = str(message or "").translate(_DIGITS).strip()
    return text if _CLOCK.fullmatch(text) else None


def calendar_date(message: str | None) -> str | None:
    found = _DATE.fullmatch(str(message or "").translate(_DIGITS))
    return found.group(1) if found else None


def offered_name(message: str | None, offered: Any) -> str | None:
    """The offered option whose name is exactly the message (a doctor title in front is allowed), if exactly one."""
    def key(value: str) -> str:
        words = normalize_words(value).split()
        while words and words[0] in _set("دكتور دكتوره الدكتور الدكتوره د dr doctor"):
            words = words[1:]
        return " ".join(words)

    wanted = key(str(message or ""))
    if not wanted:
        return None
    found = {str(name) for name in (offered or []) if key(str(name)) == wanted}
    return found.pop() if len(found) == 1 else None


# ------------------------------------------------------------------ values a model proposes
_STAND_IN_NAMES = ("patient alpha", "patient bravo", "patient charlie", "patient delta", "patient echo", "patient foxtrot",
                   "patient golf", "المريض الف", "المريض باء", "المريض جيم", "المريض دال", "المريض هاء", "المريض واو", "المريض زين")


def number_is_from_message(value: Any, message: str | None) -> bool:
    """A phone or national ID is accepted only if its digits are in what the patient wrote (a model cannot supply or alter one)."""
    digits = re.sub(r"\D", "", str(value or "").translate(_DIGITS))
    if digits.startswith("0020"):
        digits = "0" + digits[4:]
    elif digits.startswith("20") and len(digits) == 12:
        digits = "0" + digits[2:]
    said = re.sub(r"\D", "", str(message or "").translate(_DIGITS))
    if not digits:
        return False
    return digits in said or (digits.startswith("0") and ("20" + digits[1:]) in said)


def is_privacy_stand_in(value: Any, message: str | None) -> bool:
    """A placeholder name of the privacy filter that came back changed, so it was not swapped back to the real name."""
    name = normalize_words(value)
    return any(s in name for s in _STAND_IN_NAMES) and not any(s in normalize_words(message) for s in _STAND_IN_NAMES)


def name_is_from_message(value: Any, message: str | None) -> bool:
    """A patient name is accepted only when the patient wrote it in this message (a model cannot supply, complete or
    transliterate one). Ta marbuta and ha count as one letter; "و" or "ل" may be attached to a word the patient wrote."""
    def fold(text: Any) -> list[str]:
        return normalize_words(text).replace("ة", "ه").split()

    wanted, said = fold(value), fold(message)
    if not wanted or not said:
        return False
    words = set(said)
    words.update(w[1:] for w in said if len(w) > 3 and w[0] in "ولبف")
    if all(token in words for token in wanted):
        return True
    joined = "".join(wanted)                                       # "عبد الله" and "عبدالله"
    return len(joined) >= 6 and joined in "".join(said)


# ------------------------------------------------------------------ the patient's name, read from the patient's own words
_NAME_INTRO = _set("اسمي اسمه اسمها انا الاسم اسم المريض المريضه المريضة باسم بإسم هو هي الكامل بالكامل كامل "
                   "my name is the patient patients patient's its it im i am this for full")
_NAME_STOP = _set("و and")
_NOT_NAME_WORDS = _set(
    "ايوه ايوا ايوة اه آه نعم لا لأ لاء مش لأه yes no nope yeah yep ok okay تمام ماشي اوك اوكي اكد أكد تاكيد تأكيد موافق "
    "مرحبا اهلا أهلا اهلين سلام السلام عليكم صباح مساء الخير النور hello hi hey good morning evening "
    "احجز احجزلي حجز الحجز عايز عايزة عاوز عاوزة محتاج محتاجة ميعاد موعد كشف دكتور دكتورة الدكتور الدكتوره طبيب عيادة "
    "book booking appointment want need doctor clinic cancel الغي ألغي الغاء الغ ولا بدل غير عدل عدلي "
    "شكرا مرسي شكراً thanks thank please من فضلك لو سمحت "
    "ايه إيه ازاي امتى فين ليه مين كام what how when where why who which "
    "رقم رقمي الرقم تليفون موبايل كود phone number code mobile id")
_NAME_CHARS = re.compile(r"^[^\W\d_]+(?:['\u2019\-][^\W\d_]+)*$")


def read_patient_name(message: Any) -> str | None:
    """The patient's name when the whole message is a name (``منى أحمد علي``, ``اسمي منى أحمد``, ``my name is Mona Ahmed``).

    Nothing else produces a name here: no model, no stand-in, no completion. The words returned are the ones written, in the
    order written, so the grounded-name check accepts them by construction. ``None`` when the message is anything else (a yes,
    a greeting, a question, a request, digits), when it is too long to be a name, or when it holds a privacy stand-in."""
    text = str(message or "").strip()
    if not text or len(text) > 120 or any(c.isdigit() for c in text) or "@" in text:
        return None
    if any(s in normalize_words(text) for s in _STAND_IN_NAMES):
        return None
    # punctuation between words is a separator; a mark inside a word ("O'Brien", "عبد-الله") stays
    tokens = [t for t in re.sub(r"[،,.;:!?؟()\[\]{}\"“”]+", " ", text).split() if t]
    folded = [normalize_words(t.replace("'", "").replace("\u2019", "")).replace("ة", "ه").split() for t in tokens]
    start = 0
    while start < len(tokens) - 1 and folded[start] and all(w in _NAME_INTRO for w in folded[start]):
        start += 1
    kept: list[str] = []
    for token, words in zip(tokens[start:], folded[start:]):
        if not words or all(w in _NAME_STOP for w in words):
            break                                      # "منى أحمد و عايزة احجز": the name ends where the rest begins
        if any(w in _NOT_NAME_WORDS for w in words):
            return None
        if not _NAME_CHARS.match("".join(c for c in token if not unicodedata.combining(c))):
            return None
        kept.append(token)
    if not 1 <= len(kept) <= 6 or any(len(t) < 2 for t in kept):
        return None
    if len(kept) == 1 and len(kept[0]) < 3:
        return None
    return " ".join(kept)


def invented_identifier(arguments: dict[str, Any], message: str | None) -> str | None:
    """The first argument whose value cannot have come from the patient's message, else None."""
    for key in ("phone", "national_id"):
        if arguments.get(key) and not number_is_from_message(arguments[key], message):
            return key
    if arguments.get("patient_name") and is_privacy_stand_in(arguments["patient_name"], message):
        return "patient_name"
    reference = re.sub(r"[\W_]+", "", str(arguments.get("appointment_reference") or "")).casefold()
    if reference and reference not in re.sub(r"[\W_]+", "", to_ascii_digits(message)).casefold():
        return "appointment_reference"                      # Component 7: only a reference the patient typed can name an appointment
    return None


def guard_model_values(nlu: Any, *, message: str | None, stage: str | None) -> tuple[Any, list[str]]:
    """The turn's reading with anything removed that a model may not decide: a "yes" the patient's words do not say at a
    confirmation step, and identifiers that are not in the message. Returns (reading, codes of what was removed)."""
    removed: list[str] = []
    update: dict[str, Any] = {}
    values: dict[str, Any] = {}
    if (str(stage or "") in CONFIRMATION_STAGES and (nlu.confirmation == "yes" or nlu.intent == "confirm_action")
            and explicit_confirmation(message, stage) != "yes"):
        removed.append("confirmation_not_in_words")
        update["confirmation"] = "unknown"
        if nlu.intent == "confirm_action":
            update["intent"] = "unknown"
    for key in ("phone", "national_id", "patient_name"):
        value = getattr(nlu.entities, key, None)
        ungrounded_name = key == "patient_name" and bool(value) and not name_is_from_message(value, message)
        if ungrounded_name or invented_identifier({key: value}, message):
            values[key] = None
            removed.append(f"{key}_not_in_message")
            if nlu.intent == f"provide_{key}":
                update["intent"] = "unknown"
    if values:
        update["entities"] = nlu.entities.model_copy(update=values)
    return (nlu.model_copy(update=update) if update else nlu), removed


# ------------------------------------------------------------------ saying what the step needs, instead of asking the same thing again
_HINTS = {
    "phone": ("محتاج رقم الموبايل: 11 رقم، زي 01XXXXXXXXX.", "Please send the mobile number: 11 digits, like 01XXXXXXXXX."),
    "national_id": ("محتاج الرقم القومي: 14 رقم.", "Please send the national ID: 14 digits."),
    "yes_no": ("للتأكيد الرد بـ «أيوه»، أو «لا».", "Please answer yes to confirm, or no."),
    "date": ("محتاج اليوم، مثلا «بكرة» أو «يوم الخميس».", "Please tell me the day, for example tomorrow or Thursday."),
    "time": ("محتاج ميعاد من المواعيد المعروضة، مثلا 10:00.", "Please pick one of the offered times, for example 10:00."),
    "choice": ("محتاج رقم الحجز في القايمة، مثلا 1.", "Please reply with the number of the appointment in the list, for example 1."),
    "doctor": ("محتاج اسم الدكتور من فضلك.", "Please type the doctor's name."),
    "specialty": ("محتاج التخصص من فضلك.", "Please type the specialty."),
    "service": ("محتاج اسم الخدمة من فضلك.", "Please type the service you want."),
    "name": ("محتاج اسم المريض بالكامل.", "Please type the patient's full name."),
}
_STAGE_HINT = {
    "awaiting_phone": "phone", "awaiting_cancel_national_id": "phone", "awaiting_reschedule_national_id": "phone",
    "awaiting_national_id": "national_id", **{stage: "yes_no" for stage in CONFIRMATION_STAGES},
    "awaiting_date": "date", "awaiting_reschedule_date": "date", "awaiting_time": "time", "awaiting_reschedule_time": "time",
    "awaiting_cancel_booking_selection": "choice", "awaiting_reschedule_booking_selection": "choice",
    "awaiting_doctor": "doctor", "awaiting_specialty": "specialty", "awaiting_service": "service",
    "awaiting_patient_name": "name",
}


def stage_hint(stage: str | None, language: str) -> str | None:
    """What to send at this step, for a message that could not be understood."""
    pair = _HINTS.get(_STAGE_HINT.get(str(stage or ""), ""))
    return None if pair is None else pair[1 if language == "en" else 0]


def no_progress_help(language: str) -> str:
    return ("If we are still stuck, please contact the clinic directly." if language == "en"
            else "ولو لسه مش ماشية، ممكن التواصل مع المكان مباشرة.")
