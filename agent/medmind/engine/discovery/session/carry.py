"""Folder 21, Gate 1: which conditions of the search so far still apply to what the patient says now.

One conversation goes on from one doctor to another, to a hospital, to a laboratory. Three kinds of condition behave differently:

  WHO / WHAT  the doctor, the specialty, the service, the tests       replaced when the patient names another one
  WHERE       the chosen place, the area, the sector, the kind of place
  WHEN / HOW  the day, the time, in person or online                  the patient's own constraints: kept until the patient changes them

  * an explicitly new search drops WHO / WHAT and WHERE; "start over" drops everything;
  * a service of its own ("إيكو", "أشعة") drops the specialty and the doctor of before: the catalog says who does it;
  * another specialty drops the doctor chosen before (unless it is that doctor's own specialty) and the old service;
  * another doctor drops the old service, and, when the named doctor is known, the old specialty, area, sector and kind of place
    (the doctor decides them; a place the patient chose stays, and "not here, but there" is offered as before);
  * another place, named by the patient, drops the area, sector and kind of place, and a doctor who does not work there.

What the message itself says always wins over a drop. Pure functions, no I/O.
"""
from __future__ import annotations

from typing import Any, Iterable, Sequence

from medmind.engine.discovery.search.names import doctors_named, specialty_fits
from medmind.entity_resolution.normalize import key, normalize

WHO_WHAT = ("doctor_name", "doctor_id", "specialty", "service_query", "lab_tests")
WHERE = ("location", "sector_type", "org_types")
WHEN_HOW = ("target_date", "not_before", "time_constraint", "consultation_mode", "date_only")
_EMPTY: dict[str, Any] = {"lab_tests": (), "org_types": (), "date_only": False}


def starts_over(message: str) -> bool:
    """"من الأول", "بحث جديد", "start over": the whole search is forgotten."""
    from medmind.engine.discovery.choice.identity import _START_OVER

    said = f" {normalize(message)} "
    return any(f" {phrase} " in said for phrase in _START_OVER)


def _same(a: Any, b: Any) -> bool:
    return bool(a) and bool(b) and key(str(a)) == key(str(b))


def known_records(known: Iterable[Any]) -> list[dict[str, Any]]:
    return [k.model_dump(mode="json") for k in known]


def stale_filters(
    plan: Any,
    criteria: Any,
    *,
    message: str,
    known: Sequence[Any] = (),
    doctor: Any = None,
    other_place: Any = None,
) -> dict[str, Any]:
    """
    {field: empty value} for the stored conditions this message replaces. ``known``: the doctors this conversation found
    (KnownDoctor); ``doctor``: the ONE doctor this message names, when he is known; ``other_place``: the provider id of a place the
    patient named by itself (not picked from the list of the current search).
    """
    drop: list[str] = []
    records = known_records(known)

    if starts_over(message):
        drop += [*WHO_WHAT, *WHERE, *WHEN_HOW]
    elif getattr(plan, "search_scope", None) == "new":
        drop += [*WHO_WHAT, *WHERE]

    specialty = getattr(plan, "specialty", None)
    if specialty and not getattr(plan, "doctor_name", None) and not _same(specialty, criteria.specialty):
        before = [d for d in records if str(d["doctor_id"]) == str(criteria.doctor_id)] if criteria.doctor_id else (
            doctors_named(criteria.doctor_name, records) if criteria.doctor_name else [])
        if not any(specialty_fits(specialty, (d.get("specialty_name_ar"), d.get("specialty_name_en"))) for d in before):
            drop += ["doctor_name", "doctor_id"]
        if criteria.specialty or criteria.doctor_name:
            drop.append("service_query")

    service = getattr(plan, "service_query", None)
    if service and not _same(service, criteria.service_query):              # a service of its own is not looked for under the specialty of before
        drop += [name for name in ("specialty", "doctor_name", "doctor_id") if not getattr(plan, name, None)]

    if getattr(plan, "doctor_name", None) and not _same(plan.doctor_name, criteria.doctor_name):
        drop += ["doctor_id", "service_query"]
        if doctor is not None:
            drop += ["specialty", *WHERE]

    if other_place is not None and str(other_place) != str(criteria.provider_id):
        drop += [*WHERE]
        working = [d for d in records if str(d["provider_id"]) == str(other_place)]
        stays = any(str(d["doctor_id"]) == str(criteria.doctor_id) for d in working) if criteria.doctor_id else bool(
            doctors_named(criteria.doctor_name, working))
        if criteria.doctor_name and not stays:
            drop += ["doctor_name", "doctor_id"]

    stale: dict[str, Any] = {}
    for name in dict.fromkeys(drop):
        empty = _EMPTY.get(name)
        # a doctor plan always lists its kinds of place; a restriction the message names is set after this (doctor_type_restriction)
        said = name != "org_types" and getattr(plan, name, None)
        if getattr(criteria, name) != empty and not said:
            stale[name] = empty
    if "doctor_name" not in stale and getattr(plan, "doctor_name", None) and criteria.doctor_id is not None:
        stale["doctor_id"] = None
    return stale
