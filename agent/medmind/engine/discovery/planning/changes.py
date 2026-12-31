"""Stateful provider discovery for Global AI Search (Phase 1, Global AI).

Install as  agent\\medmind\\global_discovery_turn.py.

Pure helpers, no I/O. They keep one conversation's provider search (type, sector, place, service) in the same session context the
doctor and lab flows already use, so that a follow-up such as "and private ones" or "any location" refines THAT search instead of
starting a new one.

Rules:
  * a filter the patient SETS replaces the old value;
  * a filter the patient CLEARS ("any location", "public or private, either is fine") is removed, and only that one;
  * everything else is kept.
"""
from __future__ import annotations

from typing import Any, Iterable

from medmind.engine.discovery.session.context import (
    GlobalDiscoveryContext,
    GlobalSearchCriteria,
)
from medmind.engine.discovery.replies.discovery import language_of  # noqa: F401  (re-exported for the router)

ALL_PROVIDER_TYPES = ("clinic", "hospital", "medical_center", "diagnostic_lab")

# What a patient can ask to have removed. consultation_mode and the date are not search filters: they are answered, not cleared.
CLEARABLE = ("location", "sector_type", "service_query", "specialty", "doctor_name", "org_types", "time_constraint")

# What it means for the search, in plain words.
_CLEARED_AR = {
    "location": "في أي منطقة",
    "sector_type": "حكومي أو خاص",
    "service_query": "من غير خدمة محددة",
    "specialty": "في أي تخصص",
    "doctor_name": "مع أي دكتور",
    "org_types": "في أي مكان",
    "time_constraint": "في أي وقت",
}
_CLEARED_EN = {
    "location": "in any area",
    "sector_type": "public or private",
    "service_query": "without a set service",
    "specialty": "any specialty",
    "doctor_name": "with any doctor",
    "org_types": "any kind of place",
    "time_constraint": "at any time",
}


def clear_names(plan: Any) -> tuple[str, ...]:
    """Filters the patient asked to remove that the same message did not set again (a value set in the message wins)."""
    cleared = getattr(plan, "clear_filters", None) or ()
    return tuple(
        name
        for name in cleared
        if name in CLEARABLE and not getattr(plan, "time_text" if name == "time_constraint" else name, None)
    )


def clearing_changes(plan: Any, *, skip: Iterable[str] = ("org_types",)) -> dict[str, None]:
    """{filter: None} for GlobalSearchPatch (an explicit None clears the stored value)."""
    skipped = set(skip)
    return {name: None for name in clear_names(plan) if name not in skipped}


def cleared_note(language: str, names: Iterable[str]) -> str:
    said = [(_CLEARED_AR if language == "ar" else _CLEARED_EN)[n] for n in names if n in _CLEARED_AR]
    if not said:
        return ""
    return f"تمام، {'، و'.join(said)}. " if language == "ar" else f"Okay, {' and '.join(said)}. "


def starts_new_search(plan: Any, stored: GlobalDiscoveryContext | None) -> bool:
    """
    Is this message a NEW search, or a refinement of the one in the session?

    The planner says so when it can (search_scope "new" / "refine"). When it does not, a message that names a different
    provider type AND a different place is a new search ("medical center in New Cairo" after "private clinic in Maadi"): nothing
    from the old search - above all not its public/private condition - may leak into it. Anything else refines the active search.
    """
    if stored is None:
        return False

    scope = getattr(plan, "search_scope", None)

    if scope == "new":
        return True

    if scope == "refine":
        return False

    criteria = stored.criteria

    if criteria.booking_type != "discovery":
        return False

    types = tuple(getattr(plan, "org_types", None) or ())
    place = " ".join((getattr(plan, "location", None) or "").split()).casefold()

    return (
        bool(types)
        and set(types) != set(criteria.org_types)
        and bool(place)
        and place != " ".join((criteria.location or "").split()).casefold()
    )


def prepare_discovery_context(
    session_id: str,
    stored: GlobalDiscoveryContext | None,
    *,
    reset: bool = False,
) -> GlobalDiscoveryContext:
    """The stored provider-discovery context (unless this is a new search), or a new one. Never mutates what is stored."""
    if not reset and stored is not None and stored.criteria.booking_type == "discovery":
        return stored.model_copy(deep=True)

    return GlobalDiscoveryContext(
        session_id=session_id,
        criteria=GlobalSearchCriteria(booking_type="discovery"),
        booked=stored.booked if stored is not None else (),
    )


def discovery_changes(plan: Any) -> dict[str, Any]:
    """What this message changes in a provider search: values it sets, then filters it clears."""
    changes: dict[str, Any] = {}

    for name in ("service_query", "location", "sector_type"):
        value = getattr(plan, name, None)
        if value is not None:
            changes[name] = value

    if getattr(plan, "org_types", None):
        changes["org_types"] = tuple(plan.org_types)

    cleared = clear_names(plan)

    for name in cleared:
        if name == "org_types":
            # No type left means every type.
            if "org_types" not in changes:
                changes["org_types"] = ALL_PROVIDER_TYPES
        elif name in ("service_query", "location", "sector_type"):
            changes.setdefault(name, None)
        # specialty / doctor_name do not exist in a provider search.

    return changes


def effective_plan(plan: Any, criteria: GlobalSearchCriteria):
    """The plan the search runs: the message's plan completed with the remembered filters (no model call, no validation bypass for
    anything the patient typed: every value comes from the validated criteria)."""
    return plan.model_copy(
        update={
            "org_types": list(criteria.org_types) or list(plan.org_types),
            "service_query": criteria.service_query,
            "location": criteria.location,
            "sector_type": criteria.sector_type,
        }
    )

# ------------------------------------------------------------------------------------------------ Folder 07B-2: doctor provider types
DOCTOR_TYPES = ("clinic", "hospital", "medical_center")


def doctor_type_restriction(plan: Any, message: str) -> tuple[str, ...] | None:
    """
    What this message does to the provider types of a DOCTOR search: None (nothing: the restriction already stored stays), () (cleared:
    every kind of place again, "أي نوع مكان"), or the kinds of place it is now restricted to ("hospitals only").

    The plan alone never narrows a doctor search: the restriction must be named in the message itself (stated_provider_types: "في
    العيادة" is the visit mode, not "clinics only"). A plan with all three doctor kinds, or none, says nothing about the kind of place.
    """
    from medmind.engine.discovery.planning.intent import stated_provider_types

    wanted = [kind for kind in (getattr(plan, "org_types", None) or ()) if kind in DOCTOR_TYPES]
    every_kind = not wanted or set(wanted) == set(DOCTOR_TYPES)
    # a search plan always carries its types (all three doctor kinds when none is meant), so "cleared" is read from clear_filters
    if "org_types" in (getattr(plan, "clear_filters", None) or ()) and every_kind:
        return ()
    if every_kind:
        return None
    named = stated_provider_types(message)
    grounded = tuple(kind for kind in DOCTOR_TYPES if kind in wanted and kind in named)
    return grounded or None


def carried_doctor_types(criteria: Any) -> tuple[str, ...]:
    """The kinds of place a provider search was restricted to that still apply to a doctor search started from it (() when none)."""
    kinds = tuple(kind for kind in DOCTOR_TYPES if kind in (getattr(criteria, "org_types", None) or ()))
    return kinds if kinds and set(kinds) != set(DOCTOR_TYPES) else ()
