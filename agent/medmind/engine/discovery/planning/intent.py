"""Stabilization increment 2: a new provider search versus a follow-up (Phase 1, Global AI).

Install as  agent\\medmind\\global_search_intent.py.

Live (Gradio, p51 audit J): after "مستشفيات في الجيزة" listed two hospitals, "طيب ايه المستشفيات اللي موجوده في MedMind؟" was answered
with the LOCATIONS of those two (the planner read "موجودة في" as "where"), and a refinement would have kept "الجيزة". This module
corrects the plan with fixed, reviewable rules (the planner is also taught them):

  * MedMind (and "the app / the platform" words) is this platform, never a place: a location naming it is dropped and the search is new;
  * "كل / جميع / all / every" with a type of place, or the platform name, in a provider search starts a NEW search: only what is said
    in this message applies (a sector said now is kept; an earlier governorate is not inherited); "forget everything" is not this;
  * a question that asks which places of a TYPE exist ("ايه المستشفيات اللي موجودة", "which hospitals do you have") is a provider
    search, not an information question about the listed places, unless it also names an information topic ("فين المستشفيات دي؟"
    stays a question about their locations); a pointer to the places just discussed ("هناك", "there") keeps the conditions (refine).
Nothing is searched here; the corrected plan goes through the normal provider search.
"""
from __future__ import annotations

from typing import Any

from medmind.entity_resolution.normalize import key

PLATFORM = frozenset({
    "medmind", "med mind", "ميدمايند", "ميد مايند", "ميدمند", "ميد مايند", "منصه", "التطبيق", "تطبيق", "ابلكيشن", "الابلكيشن",
    "ابليكيشن", "platform", "the platform", "app", "the app", "website", "the website",
})
_PLATFORM_KEYS = frozenset(key(p) for p in PLATFORM)
_EVERY = frozenset(key(w) for w in ("كل", "جميع", "كافة", "all", "every"))
_POINTERS = frozenset(key(w) for w in ("هناك", "هنا", "فيها", "فيهم", "عندهم", "دول", "دي", "there", "those", "these", "them"))
_PLURAL_TYPES = {
    "hospital": ("مستشفيات", "المستشفيات", "hospitals"),
    "clinic": ("عيادات", "العيادات", "clinics"),
    "medical_center": ("مراكز", "المراكز", "مراكز طبيه", "المراكز الطبية", "medical centers", "centers", "centres"),
    "diagnostic_lab": ("معامل", "المعامل", "مختبرات", "المختبرات", "labs", "laboratories"),
}
_PLURAL_KEYS = {t: frozenset(key(w) for w in words) for t, words in _PLURAL_TYPES.items()}
_SECTOR_WORDS = {"public": ("حكومي", "حكوميه", "حكومية", "الحكومية", "الحكوميه", "public", "government"),
                 "private": ("خاص", "خاصه", "خاصة", "الخاصة", "الخاصه", "private")}


def _words(message: str) -> list[str]:
    """key() words; a word joined to "و" ("والعيادات") is also read without it."""
    out = []
    for word in key(message).split():
        out.append(word)
        if word.startswith("و") and len(word) > 4:
            out.append(key(word[1:]))
    return out


def mentions_platform(message: str) -> bool:
    words = _words(message)
    joined = " ".join(words)
    return any(p in words or (" " in p and f" {p} " in f" {joined} ") for p in _PLATFORM_KEYS)


def is_platform(location: Any) -> bool:
    """A location value that is this platform's name (or "the app"), never a place."""
    return isinstance(location, str) and key(location) in _PLATFORM_KEYS


def asks_for_every(message: str) -> bool:
    """"all / كل" WITH a type of place ("all hospitals", "كل المستشفيات"), or the platform named: never "forget everything"."""
    words = set(_words(message))
    return bool(words & _EVERY and listed_types(message)) or mentions_platform(message)


def listed_types(message: str) -> list[str]:
    """The provider types the message asks for in the plural ("المستشفيات", "clinics"), in a fixed order."""
    words = _words(message)
    joined = f" {' '.join(words)} "
    return [t for t, forms in _PLURAL_KEYS.items() if any(f" {f} " in joined for f in forms)]


def said_sector(message: str) -> str | None:
    words = set(_words(message))
    found = [s for s, forms in _SECTOR_WORDS.items() if words & {key(f) for f in forms}]
    return found[0] if len(found) == 1 else None


def adjust_search_plan(plan: Any, message: str) -> tuple[Any, str | None]:
    """
    The plan with the rules above applied, and why (None: unchanged). Only provider searches and information questions that are
    really type-list questions are touched; a doctor or lab booking, a day, a time or a specialty search is returned as it is.
    """
    from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan
    from medmind.engine.discovery.search.info import question_words

    booking = getattr(plan, "booking_type", None)
    if booking == "lab" and listed_types(message) == ["diagnostic_lab"] and hasattr(plan, "model_copy"):
        booking = None                          # "ايه المعامل الموجودة؟": which laboratories there are, when nothing below names a test or a day
        plan = plan.model_copy(update={"booking_type": None})
    if booking in ("doctor", "lab") or any(getattr(plan, f, None) for f in (
            "specialty", "doctor_name", "date_text", "time_text", "service_query", "lab_tests", "consultation_mode")):
        return plan, None
    location = getattr(plan, "location", None)
    platform_place = is_platform(location)
    types = listed_types(message)
    every = asks_for_every(message)
    pointer = bool(set(_words(message)) & _POINTERS)

    # an information question (or a clarification) that is really "which places of this type exist?"
    if types and question_words(message) is None and (
            getattr(plan, "action", None) == "clarify" or getattr(plan, "info_topic", None) is not None):
        scope = "refine" if pointer and not every else "new"
        data = {"action": "search", "org_types": types, "search_scope": scope,
                "sector_type": getattr(plan, "sector_type", None) or said_sector(message),
                "location": None if platform_place else location}
        return GlobalDiscoveryPlan.model_validate({k: v for k, v in data.items() if v is not None}), "type_list_question"

    if getattr(plan, "action", None) == "search" and booking is None and (every or platform_place):
        changes = {"search_scope": "new"}
        if platform_place:
            changes["location"] = None
        if not getattr(plan, "org_types", None) and types:
            changes["org_types"] = types
        return plan.model_copy(update=changes), "platform" if platform_place or mentions_platform(message) else "every"
    return plan, None


# ------------------------------------------------------------------------------------------------ Folder 07B-2: the kind of place named
# The shared lexicon's kind-of-place words (medmind.entity_resolution.lexicon.TYPE_WORDS), read after the visit-mode phrases are taken
# out (consultation_policy.without_visit_mode: "في العيادة" is how the visit happens). "طبي" / "medical" alone name no kind of place.
_KINDS = {"hospital": "hospital", "clinic": "clinic", "center": "medical_center", "lab": "diagnostic_lab"}
_PREFIXES = ("وبال", "فال", "بال", "وال", "لل", "و", "ب", "ف", "ل")


def stated_provider_types(message: str) -> set[str]:
    """The provider types (clinic, hospital, medical_center, diagnostic_lab) the message itself names as kinds of place."""
    from medmind.consultation_policy import without_visit_mode
    from medmind.entity_resolution.lexicon import TYPE_WORDS

    general = {key("طبي"), "medical"}
    found: set[str] = set()
    for word in key(without_visit_mode(message)).split():
        candidates = [word] + [key(word[len(p):]) for p in _PREFIXES if word.startswith(p) and len(word) > len(p) + 2]
        kind = next((TYPE_WORDS[c] for c in candidates if c in TYPE_WORDS and c not in general), None)
        if kind is not None:
            found.add(_KINDS[kind])
    return found
