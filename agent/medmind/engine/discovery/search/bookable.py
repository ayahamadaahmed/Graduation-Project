"""Which doctors, branches and places can really be booked on the day asked for: decided here, from the times that were READ.

A doctor is offered only with a verified free time on that day, in the visit mode asked for, inside the time asked for, and for the service
or branch already chosen. A schedule that could not be read is never counted as free. When nobody has a time that day, the nearest days that
do are offered separately, as days, never as doctors of the day asked for.

Pure functions over the records of the search; no I/O.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

Place = tuple[str, str, str]                                 # (provider, doctor, branch)


def openings_of(slots: Iterable[Mapping[str, Any]]) -> dict[Place, dict[str, Any]]:
    """(provider, doctor, branch) -> {"date", "time": the first one, "count"}, from the free times of ONE day."""
    found: dict[Place, dict[str, Any]] = {}
    for slot in slots:
        key = (str(slot["provider_id"]), str(slot["doctor_id"]), str(slot["branch_id"]))
        start = str(slot["start_time"])[:5]
        entry = found.setdefault(key, {"date": str(slot["slot_date"]), "time": start, "count": 0})
        entry["time"], entry["count"] = min(entry["time"], start), entry["count"] + 1
    return found


def keep_bookable(doctors: Iterable[Mapping[str, Any]], openings: Mapping[Place, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The doctors with a free time, each with only the branches where the time is, the earliest first."""
    kept = []
    for doctor in doctors:
        offerings = [o for o in doctor.get("offerings", []) if _place(o) in openings]
        if not offerings:
            continue
        branches, services = {str(o["branch_id"]) for o in offerings}, {str(o["service_id"]) for o in offerings}
        first = min((openings[_place(o)] for o in offerings), key=lambda o: (o["date"], o["time"]))
        kept.append({**doctor, "offerings": offerings, "first_opening": {"date": first["date"], "time": first["time"]},
                     "branches": [b for b in doctor.get("branches", []) if str(b.get("branch_id")) in branches],
                     "services": [s for s in doctor.get("services", []) if str(s.get("service_id")) in services]})
    return sorted(kept, key=lambda d: (d["first_opening"]["date"], d["first_opening"]["time"], str(d.get("doctor_name_en") or "").casefold()))


def _place(offering: Mapping[str, Any]) -> Place:
    return str(offering["provider_id"]), str(offering["doctor_id"]), str(offering["branch_id"])


def alternative_days(by_day: Mapping[str, Mapping[Place, Mapping[str, Any]]], doctors: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The later days with a free time, the nearest first: {"date", "time", "provider_ids", "doctors": [names]}. Only days that were read."""
    names = {(str(d["provider_id"]), str(d["doctor_id"])): {"doctor_id": str(d["doctor_id"]), "name_ar": d.get("doctor_name_ar"), "name_en": d.get("doctor_name_en")}
             for d in doctors}
    days = []
    for day in sorted(by_day):
        openings = by_day[day]
        if openings:
            who = {key[:2]: names[key[:2]] for key in openings if key[:2] in names}
            days.append({"date": day, "time": min(o["time"] for o in openings.values()),
                         "provider_ids": sorted({key[0] for key in openings}), "doctors": list(who.values())})
    return days
