"""Stabilization increment 3: appointment availability for the place being talked about (Phase 1, Global AI).

Install as  agent\\medmind\\global_focus.py.

Live (Gradio, p51 audit N1): inside a dermatology booking for tomorrow, "ايه مواعيد عياده الرحمه" was answered as opening hours ("not
published") and nothing was chosen; then "عايز مواعيدهم بكره" listed every place again. Rules (fixed and reviewable):

  * "مواعيد" (times) is APPOINTMENT TIMES unless the message says opening / working hours ("مواعيد العمل", "بيفتحوا", "opening hours").
    Inside an active doctor or lab booking, or with a day said, it is answered by the existing availability path for the place named;
    with neither, it is genuinely unclear and asked once ("opening hours, or appointment times?").
  * an availability question ("مين متاح بكرة؟", "عايز مواعيدهم بكره", "عندهم مواعيد؟") while ONE doctor place is being talked about
    (the conversation subject, or the place chosen) is kept to that place: the existing Stage 3C choice scopes the search, so the
    backend applies provider_id in SQL and the agent checks every row is of that provider; the specialty the conversation established
    is kept unless the patient names another; the day and visit mode already given stay. Another specialty or place named without a
    pointer ("هناك", "عندهم", "-هم") is a new subject and is not scoped.
  * nothing here books, holds or reserves: times are shown numbered by Stage 3F and a booking needs the explicit pick and yes of 3G.
"""
from __future__ import annotations

from typing import Any

from medmind.entity_resolution.normalize import key

DOCTOR_TYPES = ["clinic", "hospital", "medical_center"]
_HOURS = ({"مواعيد", "عمل"}, {"مواعيد", "شغل"}, {"ساعات", "عمل"}, {"opening", "hours"}, {"working", "hours"}, {"opening", "times"})
_HOURS_WORDS = frozenset({"بتفتحوا", "بتقفلوا", "فاتحين", "قافلين", "بيفتحوا", "بيفتح", "بتفتح", "بيقفلوا", "بيقفل", "بتقفل", "يفتحوا", "يقفلوا", "open", "opens", "close", "closes"})
_TIMES = frozenset(key(w) for w in ("مواعيد", "مواعيدهم", "مواعيدها", "مواعيده", "ميعاد", "المواعيد", "appointments", "appointment",
                                    "slots", "times", "available", "متاح", "متاحين", "متاحه", "فاضي", "فاضيه", "فاضين"))
_POINTERS = frozenset(key(w) for w in ("هناك", "عندهم", "عندها", "فيها", "فيهم", "دول", "نفس", "there", "them", "their", "same"))


def _words(message: str) -> set[str]:
    words = set()
    for w in key(message).split():
        words.add(w)
        if w.startswith("و") and len(w) > 4:
            words.add(key(w[1:]))
    return words


def explicit_hours(message: str) -> bool:
    words = _words(message)
    return any(pair <= words for pair in _HOURS) or bool(words & _HOURS_WORDS)


def asks_times(message: str) -> bool:
    return bool(_words(message) & _TIMES)


def points_back(message: str) -> bool:
    words = _words(message)
    return bool(words & _POINTERS) or any(w.endswith("هم") and len(w) > 4 for w in words)


def booking_context(context: Any) -> str | None:
    """The booking already under way ("doctor" / "lab") when it has something to search with, else None."""
    criteria = getattr(context, "criteria", None) if context is not None else None
    kind = getattr(criteria, "booking_type", None)
    if kind == "doctor" and (getattr(criteria, "specialty", None) or getattr(criteria, "doctor_name", None)
                             or getattr(criteria, "service_query", None)):
        return "doctor"
    if kind == "lab" and getattr(criteria, "lab_tests", None):
        return "lab"
    return None


def times_question(plan: Any, message: str, context: Any) -> str | None:
    """
    For a plan the planner (or the p50 words) would answer as OPENING HOURS: "availability" when it is about appointment times in a
    booking (or with a day), "unclear" when nothing tells which, None when the message really asks opening hours.
    """
    if explicit_hours(message):
        return None
    if booking_context(context) or getattr(plan, "date_text", None):
        return "availability"
    return "unclear"


def as_availability_plan(plan: Any, context: Any):
    """The plan of an appointment-times question inside the booking under way: the same booking searched again (refine)."""
    kind = booking_context(context) or "doctor"
    org_types = DOCTOR_TYPES if kind == "doctor" else ["diagnostic_lab"]
    return plan.model_copy(update={"action": "search", "booking_type": kind, "org_types": list(org_types), "info_topic": None,
                                   "info_target": None, "search_scope": "refine"})


def focus_place(context: Any):
    """The ONE doctor place being talked about: a single-place subject, else the place chosen; None when there is no single one."""
    subject = getattr(context, "subject", None) if context is not None else None
    if subject is not None and len(subject.entries) == 1 and not subject.awaiting_choice:
        entry = subject.entries[0]
        if entry.org_type in DOCTOR_TYPES:
            return entry, subject
    chosen = getattr(context, "selected_provider", None) if context is not None else None
    if chosen is not None and getattr(chosen, "org_type", None) in DOCTOR_TYPES:
        return chosen, subject
    return None, subject


def availability_for_focus(plan: Any, message: str, context: Any):
    """
    (entry, plan) when an availability question is to be kept to the place being talked about (see the module docstring), else None.
    ``entry`` is a DisplayedProvider (the list's own entry when the place is in it) for the existing Stage 3C choice.
    """
    from medmind.engine.discovery.session.context import DisplayedProvider

    if context is None or getattr(plan, "search_scope", None) == "new":
        return None
    if getattr(plan, "provider_reference", None) or getattr(plan, "location", None):
        return None                                        # a place named: Stage 3C reads it
    asks = asks_times(message) or getattr(plan, "date_text", None) or getattr(plan, "time_text", None)
    if not asks:
        return None
    if getattr(plan, "booking_type", None) == "lab" or booking_context(context) == "lab":
        return None
    entry, subject = focus_place(context)
    if entry is None:
        return None
    if getattr(context, "selected_provider", None) is not None and str(context.selected_provider.provider_id) == str(entry.provider_id):
        return None                                        # already chosen: the booking flow keeps it (Stage 3C)
    said = getattr(plan, "specialty", None)
    known = getattr(subject, "specialty", None) if subject is not None else None
    if said and known and key(said) != key(known) and not points_back(message):
        return None                                        # another specialty, no pointer: a new subject
    if not points_back(message) and not (subject is not None and subject.topic in ("doctors", "specialties", "locations")):
        return None
    displayed = getattr(context, "displayed_providers", None)
    listed = next((e for e in (displayed.entries if displayed else ()) if str(e.provider_id) == str(entry.provider_id)), None)
    chosen = listed or DisplayedProvider(position=1, provider_id=entry.provider_id, provider_name=entry.provider_name,
                                         provider_name_ar=entry.provider_name_ar, org_type=entry.org_type, sector_type=entry.sector_type)
    updates = {"action": "search", "booking_type": "doctor", "org_types": list(DOCTOR_TYPES), "info_topic": None, "info_target": None}
    if not said and known:
        updates["specialty"] = known
    if getattr(plan, "search_scope", None) is None:
        updates["search_scope"] = "refine"
    return chosen, plan.model_copy(update=updates)


def unclear_times_text(place: str | None, language: str) -> str:
    if language == "ar":
        where = f" لـ{place}" if place else ""
        return (f"تقصد مواعيد العمل{where}، ولا المواعيد المتاحة للحجز مع دكتور؟ "
                "لو حجز، قولي التخصص واليوم اللي يناسبك.")
    where = f" of {place}" if place else ""
    return f"Do you mean the opening hours{where}, or appointment times with a doctor? For an appointment, tell me the specialty and the day."
