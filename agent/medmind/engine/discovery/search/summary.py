"""
Global AI Search, Stage 2: a verified summary of every provider a doctor search found.

Pure functions, no I/O. Everything in a summary comes from this turn's real results:

  * name, sector and areas come from the doctor catalog rows;
  * the provider type comes from the public provider list (None when that list could not be read);
  * the nearest date comes from real slot lookups. It is never estimated.

What a summary says about the nearest opening (``nearest.scope``):

  requested_date   there are openings on the day the patient asked for; ``date`` and ``time`` are the earliest one
  later_date       none on that day, but the first later day searched that has one is ``date`` (``time`` is its earliest)
  none_found       every schedule of the provider was read, on the requested day and on each later day searched, and none has an opening
  not_verified     some schedule could not be read (or was not reached), so nothing may be said about this provider's openings
  not_checked      no date was asked for yet, so no schedule was looked at

A later-date opening is information about a provider. It is never a selectable slot: choosing one needs the patient to accept a
different day first (the session's filters stay as they are until then).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

NEAREST_SCOPES = ("requested_date", "later_date", "none_found", "not_verified", "not_checked")

# Providers listed in a summary are ordered by how soon their first opening is; the ones without a date follow, in this order.
_SCOPE_ORDER = {"requested_date": 0, "later_date": 1, "none_found": 2, "not_verified": 3, "not_checked": 4}


def offering_key(item: Mapping[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(item["provider_id"]),
        str(item["doctor_id"]),
        str(item["branch_id"]),
        str(item["service_id"]),
    )


def provider_types(records: Iterable[Any]) -> dict[str, str]:
    """provider id -> provider type, from public provider records. Anything that is not a clean record is ignored."""
    types: dict[str, str] = {}

    for item in records:
        if not isinstance(item, Mapping):
            continue

        provider_id = item.get("id")
        org_type = item.get("org_type")

        if isinstance(provider_id, str) and provider_id.strip() and isinstance(org_type, str) and org_type.strip():
            types[provider_id] = org_type

    return types


def provider_arabic_names(records: Iterable[Any]) -> dict[str, str]:
    """provider id -> its official Arabic name (providers.name_ar), only where one is set. Never translated or generated."""
    names: dict[str, str] = {}

    for item in records:
        if not isinstance(item, Mapping):
            continue

        provider_id = item.get("id")
        name_ar = item.get("name_ar")

        if isinstance(provider_id, str) and provider_id.strip() and isinstance(name_ar, str) and name_ar.strip():
            names[provider_id] = " ".join(name_ar.split())

    return names


def earliest_per_provider(slots: Iterable[Mapping[str, Any]]) -> dict[str, tuple[str, str, int]]:
    """provider id -> (date, time, openings on that earliest date), from slot records."""
    found: dict[str, tuple[str, str]] = {}
    per_day: dict[tuple[str, str], int] = {}

    for slot in slots:
        provider_id = str(slot.get("provider_id", ""))
        day = str(slot.get("slot_date", ""))
        start = str(slot.get("start_time", ""))[:5]

        if not provider_id or not day or not start:
            continue

        per_day[(provider_id, day)] = per_day.get((provider_id, day), 0) + 1

        if provider_id not in found or (day, start) < found[provider_id]:
            found[provider_id] = (day, start)

    return {
        provider_id: (day, start, per_day[(provider_id, day)])
        for provider_id, (day, start) in found.items()
    }


def build_provider_summaries(
    *,
    doctors: Sequence[Mapping[str, Any]],
    on_date: Mapping[str, tuple[str, str, int]],
    types: Mapping[str, str],
    checked: Iterable[tuple[str, str, str, str]] | None,
    later: Mapping[str, tuple[str, str, int]] | None = None,
    later_incomplete: Iterable[str] = (),
    days_searched: int = 0,
    arabic_names: Mapping[str, str] | None = None,
    looked_up: Iterable[tuple[str, str, str, str]] | None = None,
    unclear: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """
    One summary per provider that has at least one doctor in the results.

    ``on_date``: provider -> (date, time, openings) of its earliest opening on the requested day (see ``earliest_per_provider``).
    ``checked``: keys (provider, doctor, branch, service) of the offerings whose schedule was READ on the requested day;
    None when no schedule was looked at. ``later``: provider -> (date, time, openings) of its first opening after the requested
    day. ``later_incomplete``: providers for whom some lookup on a later day failed or was skipped.

    ``looked_up``: the offerings whose times were wanted, one service per doctor (None: every offering). A doctor's other services
    (a follow-up, a scan) share the same schedule and are not looked up: they do not make the answer uncertain. ``unclear``: places
    with a doctor whose service is not clear, so not looked up at all.

    ``nearest.certain`` is True only when every schedule of the provider was read (on the requested day and on each later day
    before the one reported), so that no earlier opening can be hiding in a schedule that was not read.
    """

    checked_keys = set(checked) if checked is not None else None
    after = dict(later or {})
    unsure, unclear = set(later_incomplete), set(unclear)
    wanted = set(looked_up) if looked_up is not None else None

    summaries: dict[str, dict[str, Any]] = {}
    offering_keys: dict[str, list[tuple[str, str, str, str]]] = {}

    for doctor in doctors:
        provider_id = str(doctor.get("provider_id", ""))

        if not provider_id:
            continue

        entry = summaries.get(provider_id)

        if entry is None:
            official_ar = doctor.get("provider_name_ar") or (arabic_names or {}).get(provider_id)
            entry = summaries[provider_id] = {
                "provider_id": provider_id,
                # the official name, and the provider's own Arabic name when it has one (None otherwise: never translated)
                "provider_name": str(doctor.get("provider_name", "")),
                "provider_name_ar": str(official_ar) if isinstance(official_ar, str) and official_ar.strip() else None,
                "org_type": types.get(provider_id),
                "sector_type": doctor.get("sector_type") or None,
                "areas": [],
                "doctors": 0,
                "offerings": 0,
            }
            offering_keys[provider_id] = []

        entry["doctors"] += 1

        for branch in doctor.get("branches") or []:
            area = branch.get("branch_governorate") if isinstance(branch, Mapping) else None
            if area and area not in entry["areas"]:
                entry["areas"].append(area)

        for offering in doctor.get("offerings") or []:
            key = offering_key(offering)
            if key not in offering_keys[provider_id]:
                offering_keys[provider_id].append(key)

    for provider_id, entry in summaries.items():
        keys = offering_keys[provider_id]
        entry["areas"] = sorted(entry["areas"])
        entry["offerings"] = len(keys)

        if checked_keys is None:
            entry["checked_offerings"] = 0
            entry["nearest"] = {
                "scope": "not_checked", "date": None, "time": None, "openings": 0, "certain": False, "days_searched": 0,
            }
            continue

        entry["checked_offerings"] = sum(1 for key in keys if key in checked_keys)
        expected = keys if wanted is None else [key for key in keys if key in wanted]
        all_read = bool(expected) and provider_id not in unclear and all(key in checked_keys for key in expected)
        certain = all_read and provider_id not in unsure

        if provider_id in on_date:
            day, start, count = on_date[provider_id]
            nearest = {"scope": "requested_date", "date": day, "time": start, "openings": count, "certain": all_read}

        elif provider_id in after:
            day, start, count = after[provider_id]
            nearest = {"scope": "later_date", "date": day, "time": start, "openings": count, "certain": certain}

        elif certain:
            nearest = {"scope": "none_found", "date": None, "time": None, "openings": 0, "certain": True}

        else:
            nearest = {"scope": "not_verified", "date": None, "time": None, "openings": 0, "certain": False}

        # Only "nothing found" needs it: how many later days were searched without finding anything.
        nearest["days_searched"] = days_searched if nearest["scope"] == "none_found" else 0
        entry["nearest"] = nearest

    ordered = sorted(
        summaries.values(),
        key=lambda item: (
            _SCOPE_ORDER[item["nearest"]["scope"]],
            item["nearest"]["date"] or "",
            item["nearest"]["time"] or "",
            item["provider_name"].casefold(),
            item["provider_id"],
        ),
    )

    return ordered