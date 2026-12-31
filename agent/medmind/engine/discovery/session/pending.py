"""The question a Global search is waiting on (which day? in person or online?), kept and read by code.

The planner is a model: a bare "بكرة" or "أونلاين" needs none, and a message that is no answer (a place's name, "ok") must
not make the assistant forget what it was asking. Nothing here chooses a value the patient did not write, and nothing here
searches, books or saves.
"""
from __future__ import annotations

import re
from datetime import date

from medmind.consultation_policy import explicit_consultation_mode, get_consultation_mode_question
from medmind.engine.discovery.session.answers import pending_is_current, read_booking_answer
from medmind.engine.discovery.planning.readiness import evaluate_search_readiness
from medmind.entity_resolution.normalize import to_ascii_digits
from medmind.resolvers.date import means_soonest, resolve_date_reply
from medmind.resolvers.time import time_text_for

SOONEST = "أقرب ميعاد"                                      # read by the date step as "the first day that has a time"

_BEFORE = r"(?:(?:ممكن|خليها|خليه|يا ريت|for|make it|maybe)\s+)*"
_AFTER = r"(?:\s+(?:لو سمحت|من فضلك|please))?"
_COURTESY = re.compile(rf"^{_BEFORE}|{_AFTER}$", re.IGNORECASE)          # around a day; the day itself: medmind.resolvers.date
_MODE_ONLY = re.compile(
    r"^(?:(?:ممكن|خليها|خليه|يكون|كشف|استشارة|make it|a|an|the)\s+)*"
    r"(?:في العيادة|فى العيادة|في العياده|بالعيادة|العيادة|حضوري|in[ -]person|at the clinic|أونلاين|اونلاين|أون لاين|اون لاين|online)"
    r"(?:\s+(?:لو سمحت|من فضلك|please|consultation|visit))?$", re.IGNORECASE)
# Folder 07B: both answers in one short message ("<day> <mode>" or "<mode> <day>", "و" / "and" / a comma between them), nothing else
_MODE_WORDS = (r"(?:في العيادة|فى العيادة|في العياده|بالعيادة|حضوري|in[ -]person|at the clinic|أونلاين|اونلاين|أون لاين|اون لاين|"
               r"online)")
_WITH_MODE = re.compile(rf"^(?P<before>.*?)(?<!\w)(?:و|and\s+)?(?P<mode>{_MODE_WORDS})(?!\w)(?P<after>.*)$", re.IGNORECASE)
_JOINED = re.compile(r"^(?:\s|[,،]|(?:و|and)(?=\s))+|(?:\s|[,،]|(?<=\s)(?:و|and))+$", re.IGNORECASE)


def _day(text: str, context, today: date) -> str | None:
    """The day words when the text is only a day (with "ممكن" / "please" around it), else None."""
    said = _COURTESY.sub("", _COURTESY.sub("", _JOINED.sub("", text))).strip()
    return said if resolve_date_reply(said, today=today, previous=context.criteria.target_date) is not None else None


def _asked(context, today: date) -> set[str]:
    """Which of "day" / "mode" the last reply of THIS search asked for and is still missing."""
    pending = getattr(context, "pending_question", None) if context is not None else None
    if pending is None or not pending_is_current(context, pending.kind):
        return set()
    criteria = context.criteria
    if criteria.booking_type not in ("doctor", "lab"):
        return set()
    asked: set[str] = set()
    if pending.kind == "clarify":
        # still missing, or refused because it had passed
        if "target_date" in pending.about and (criteria.target_date is None or criteria.target_date < today):
            asked.add("day")
        if "consultation_mode" in pending.about and criteria.consultation_mode is None:
            asked.add("mode")
        if "time_clarification" in pending.about and criteria.time_constraint is not None and criteria.time_constraint.ambiguous:
            asked.add("time")
        if "another_day" in pending.about:                                 # "نشوف يوم تاني؟": the day asked for had nothing
            asked.add("day")
    # inside a chosen laboratory the day is asked under the list of its tests
    if pending.kind == "services" and criteria.booking_type == "lab" and criteria.target_date is None:
        asked.add("day")
    return asked


_ANY_TIME = re.compile(r"^(?:(?:لا|خلاص|طب|طيب|تمام|ok|okay|no|then)\s+)*(?:(?:في\s+)?[اأ]ي\s+(?:وقت|ساعة|ساعه)|(?:ال)?وقت\s+مش\s+فارق|مش\s+فارق(?:\s+معايا)?\s+(?:ال)?وقت|"
                       r"any\s*time|(?:the\s+)?time\s+doesn'?t\s+matter|a[iy]\s+wa2t)(?:\s+(?:مناسب|ينفع|يناسبني|معايا|works|is\s+(?:fine|ok)))?$", re.IGNORECASE)


def any_time_wanted(context, message: str) -> bool:
    """"أي وقت" while only some hours of the day are looked at: the hours are dropped, and nothing is chosen."""
    return context.criteria.time_constraint is not None and bool(_ANY_TIME.match(" ".join(message.split()).strip(" .،,!؟?")))


def another_day_wanted(context, message: str) -> bool:
    """A plain yes to "نشوف يوم تاني؟"."""
    pending = getattr(context, "pending_question", None)
    if pending is None or pending.kind != "clarify" or "another_day" not in pending.about or not pending_is_current(context, "clarify"):
        return False
    said = read_booking_answer(message)
    return said is not None and said.kind == "yes"


def search_again_wanted(context, message: str) -> bool:
    """A plain yes to "نجرب تاني بعد شوية؟" (some times could not be read) or "نعيد البحث؟" (the list was an older one)."""
    pending = getattr(context, "pending_question", None)
    if pending is None or pending.kind != "clarify" or "search_again" not in pending.about or not pending_is_current(context, "clarify"):
        return False
    said = read_booking_answer(message)
    return said is not None and said.kind == "yes"


def widening_accepted(context, message: str) -> str | None:
    """The condition to drop, when the message is a plain yes to "نشوف المناطق التانية؟"."""
    pending = getattr(context, "pending_question", None)
    field = next((f[6:] for f in pending.about if f.startswith("widen:")), None) if pending is not None and pending.kind == "clarify" else None
    if field is None or not pending_is_current(context, "clarify"):
        return None
    said = read_booking_answer(message)
    return field if said is not None and said.kind == "yes" else None


def read_value_answer(context, message: str, *, today: date) -> dict[str, str]:
    """{"date_text": ...} or {"consultation_mode": ...} (or both, for a doctor visit) when the WHOLE message answers the question
    asked; else {}."""
    asked = _asked(context, today)
    if not asked:
        return {}
    text = " ".join(to_ascii_digits(message).split()).strip(" .،,!؟?")
    if "time" in asked and (hours := time_text_for(context.criteria.time_constraint, text)) is not None:        # "الضهر" to "الصبح ولا بالليل؟"
        return {"time_text": hours}
    if "day" in asked and means_soonest(text, asked=True):                     # "أي يوم مناسب", "أي وقت", "مش فارقة"
        return {"date_text": SOONEST}
    if context.criteria.booking_type == "doctor" and (both := _WITH_MODE.match(text)):
        day = _day(f"{both['before']} {both['after']}", context, today)
        mode = explicit_consultation_mode(both["mode"])
        if day is not None and mode is not None:
            return {"date_text": day, "consultation_mode": mode}
    if "day" in asked and (day := _day(text, context, today)) is not None:
        return {"date_text": day}
    if "mode" in asked and _MODE_ONLY.match(text):
        mode = explicit_consultation_mode(text)
        if mode is not None:
            return {"consultation_mode": mode}
    return {}


def question_still_open(context, *, today: date, language: str) -> tuple[str, str] | None:
    """(question, pending filter) of the day or visit-mode question the search is still waiting on, else None."""
    asked = _asked(context, today)
    pending = getattr(context, "pending_question", None) if context is not None else None
    if not asked or pending.kind != "clarify":
        return None
    decision = evaluate_search_readiness(context.criteria, today=today, language=language)
    if not decision.ready:
        return (decision.question, decision.missing_field) if decision.missing_field == "target_date" else None
    question = get_consultation_mode_question(context.criteria, language=language)
    return (question, "consultation_mode") if question else None
