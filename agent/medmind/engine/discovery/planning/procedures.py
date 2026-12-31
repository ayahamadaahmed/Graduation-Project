"""A request for a medical service ("عايز أعمل رسم قلب", "I need an X-ray"): what it is, is decided by the catalog and not by the model's field.

A planner may write such a service as a specialty ("قلب"), as a laboratory test or as a service. The words are taken from the message, looked up
in the public catalog (search/procedures.py), and the plan becomes what the catalog says: a visit to a doctor who does it, a laboratory test,
or an honest answer when it cannot be booked from here. A service done at the place is never asked about "online".
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from medmind.consultation_policy import explicit_consultation_mode
from medmind.engine.discovery.search.procedures import LAB, VISIT, Procedure
from medmind.entity_resolution.lexicon import concept_terms
from medmind.entity_resolution.normalize import key

logger = logging.getLogger(__name__)

DOCTOR_PLACES = ["clinic", "hospital", "medical_center"]
_DEVICES = ("mri", "ct", "xray", "ultrasound", "echo", "ecg", "eeg")        # concepts of the shared lexicon that no laboratory does
# the first word of a procedure's name, when the lexicon does not know the whole name
_HEADS = frozenset(key(w) for w in ("رسم", "أشعة", "اشعه", "سونار", "ايكو", "منظار", "جلسة", "جلسات", "حقن", "غسيل", "قياس", "اختبار", "غيار", "كي",
                                    "xray", "x-ray", "scan", "ultrasound", "endoscopy", "ash3a", "ashe3a", "sonar", "rasm", "eko"))
_CARE = re.compile(r"(?<!\w)(?:دكتور\w*|دكاتره|طبيب\w*|استشار\w*|كشف|doctors?|dr|specialist|kashf|doktor\w*)(?!\w)")
_STOPS = frozenset(key(w) for w in ("بكرة", "بكره", "النهارده", "بعد", "يوم", "الصبح", "بالليل", "في", "عند", "لو", "سمحت", "من", "فضلك", "أونلاين", "دلوقتي", "امتى",
                                    "الساعة", "tomorrow", "today", "on", "at", "in", "please", "bokra", "yom", "fel", "fi", "emta"))


@dataclass
class Unbookable:
    """Asked for, and not bookable from here: ``places`` offer it (their ids and catalog names), or nobody does."""
    said: str
    service: Procedure | None = None


@dataclass
class WhichOne:
    """The words fit several different services."""
    said: str
    options: list[Procedure]


def service_said(plan: Any, message: str) -> str | None:
    """The service the message names, in the patient's words; None when it names none."""
    asked = getattr(plan, "service_query", None)
    if asked and str(asked).strip():
        return " ".join(str(asked).split())
    text = " ".join(re.sub(r"[؟?!.،,؛;:]", " ", message).split())
    words, keys = text.split(), [key(w) for w in text.split()]
    for name in _DEVICES:
        for form in concept_terms("service").get(name, ()):
            for start in range(len(keys) - len(form) + 1):
                if tuple(k.removeprefix("ال") for k in keys[start:start + len(form)]) == tuple(f.removeprefix("ال") for f in form):
                    if not _CARE.search(key(text)):
                        return _to_the_end(words, keys, start, len(form))
    if _CARE.search(key(text)):
        return None
    start = next((i for i, k in enumerate(keys) if k.removeprefix("ال") in _HEADS), None)
    return _to_the_end(words, keys, start, 1) if start is not None else None


def _to_the_end(words: list[str], keys: list[str], start: int, size: int) -> str:
    """The name from its first word to the first day, place or courtesy word ("سونار على المسالك بكرة" -> "سونار على المسالك")."""
    end = start + size
    while end < len(words) and keys[end] not in _STOPS and not keys[end].isdigit():
        end += 1
    return " ".join(words[start:end])


def _is_device_test(plan: Any) -> str | None:
    """A laboratory plan whose one test is an ECG, a scan or an ultrasound."""
    tests = [t for t in getattr(plan, "lab_tests", None) or [] if str(t).strip()]
    if len(tests) != 1:
        return None
    said = tuple(key(tests[0]).split())
    return tests[0] if any(said in concept_terms("service").get(name, ()) for name in _DEVICES) or (said and said[0].removeprefix("ال") in _HEADS) else None


def may_name_a_service(plan: Any) -> bool:
    if getattr(plan, "manage", None) or getattr(plan, "info_topic", None) or getattr(plan, "doctor_name", None):
        return False
    return getattr(plan, "action", None) in ("search", "clarify")


async def read_service_request(plan: Any, message: str, *, service: Any, context: Any, language: str) -> Any:
    """The plan as the catalog reads it, or ``Unbookable`` / ``WhichOne``. The plan is returned unchanged when no service is named, when it is a
    visit, or when the catalog cannot be read."""
    if not may_name_a_service(plan) or not callable(getattr(service, "procedures", None)):
        return plan
    lab = getattr(plan, "booking_type", None) == "lab"
    said = _is_device_test(plan) if lab else service_said(plan, message)
    if said is None or len(said) < 2:
        return plan
    criteria = getattr(context, "criteria", None)
    fresh = getattr(plan, "search_scope", None) == "new" or criteria is None
    scope = {name: getattr(plan, name, None) or (None if fresh or name in (getattr(plan, "clear_filters", None) or ()) else getattr(criteria, name, None))
             for name in ("sector_type", "location")}
    inside = None if fresh or getattr(plan, "provider_reference", None) or getattr(context, "only_place", False) else getattr(criteria, "provider_id", None)
    try:
        found = await service.procedures(said, provider_id=inside, **scope)
        if not found and inside is not None:
            return plan                                            # not in the chosen place: the service answer of that place says so
        if not found and any(scope.values()):
            found = await service.procedures(said)
    except Exception as exc:  # noqa: BLE001 - the ordinary search goes on, and reports its own failure
        logger.warning("global_service_request_not_read reason=%s", type(exc).__name__)
        return plan
    return _decided(plan, message, said, found, language, had_specialty=bool(getattr(plan, "specialty", None)))


def _decided(plan: Any, message: str, said: str, found: list[Procedure], language: str, *, had_specialty: bool) -> Any:
    from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan

    visits = [p for p in found if p.types <= {VISIT}]
    others = [p for p in found if p not in visits]
    if not found:
        logger.info("global_service_request kind=none")
        return Unbookable(said)
    if not others:
        return plan                                                # a visit ("كشف قلب"): the ordinary doctor search
    data = plan.model_dump(exclude_none=True)
    if all(p.kinds == {LAB} for p in others):
        logger.info("global_service_request kind=laboratory")
        data.update(action="search", booking_type="lab", org_types=[LAB], lab_tests=[said])
        data.pop("service_query", None)
        data.pop("specialty", None)
        return GlobalDiscoveryPlan.model_validate(data)
    others = [p for p in others if p.kinds != {LAB}]
    exact = [p for p in others if key(said) in {key(n) for n in p.names}]
    if len(others) > 1 and not exact:
        logger.info("global_service_request kind=several count=%d", len(others))
        return WhichOne(said, others)
    chosen = (exact or others)[0]
    if not chosen.bookable:
        logger.info("global_service_request kind=not_bookable places=%d", len(chosen.places))
        return Unbookable(said, chosen)
    logger.info("global_service_request kind=doctor types=%s", ",".join(sorted(chosen.types)))
    data.update(action="search", booking_type="doctor", service_query=chosen.name(language), lab_tests=[],
                org_types=[t for t in data.get("org_types") or [] if t in DOCTOR_PLACES] or DOCTOR_PLACES)
    data.pop("specialty", None)
    if VISIT not in chosen.types and explicit_consultation_mode(message) is None:
        data["consultation_mode"] = "in_person"                    # the catalog says it is done at the place
    return GlobalDiscoveryPlan.model_validate(data)
