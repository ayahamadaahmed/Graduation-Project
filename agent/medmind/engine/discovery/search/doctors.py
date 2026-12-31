"""The doctor search of the public catalog (Component 6; before, one 500-line step inside search/service.py).

  1. the rows     Doctor x Branch x Service from ``search_global_doctors``, the conditions applied by the database. The tool gives at most 50
                  rows: when that many come back the search is made again place by place, so no place and no doctor is cut off silently.
  2. the doctors  the rows of the specialty and the doctor really meant, grouped
  3. the service  whose times are looked up for each doctor: the one asked for or chosen, else the doctor's first visit
  4. the times    availability.py: the day asked for; later days only when nobody has a time on it
  5. the offer    bookable.py: only doctors, branches and places with a verified free time that day
  6. the summary  summary.py: one entry per place offered
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from medmind.engine.discovery.search.availability import _NOT_FAILURES, Availability, as_records
from medmind.engine.discovery.search.bookable import alternative_days, keep_bookable
from medmind.engine.discovery.search.names import find_doctors, rows_of_specialty, without_title
from medmind.engine.discovery.search.summary import build_provider_summaries, offering_key, provider_arabic_names, provider_types
from medmind.entity_resolution.normalize import normalize

logger = logging.getLogger("uvicorn.error")

# The public doctor search returns at most this many rows, ordered by the name of the place.
DOCTOR_SEARCH_LIMIT = 50
PROVIDER_LIST_LIMIT = 50
PLACES_AT_ONCE = 5
ALTERNATIVE_DAYS = 3                      # inside one place, or for one doctor: this many later days are offered when the day asked for has none

# The provider types that have doctors (laboratories do not).
DOCTOR_PROVIDER_TYPES = ("clinic", "hospital", "medical_center")

_REQUIRED = ("provider_id", "provider_name", "doctor_id", "doctor_name_ar", "doctor_name_en", "specialty_name_ar", "specialty_name_en",
             "branch_id", "branch_name_en", "service_id", "service_name_ar", "service_name_en")


class StaleSelection(RuntimeError):
    """Stage 3E: the chosen doctor, branch and service are no longer joined in the provider's catalog."""


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


def _background(coroutine) -> asyncio.Task:
    """A read-only lookup that runs alongside other work; its failure is read where it is awaited, never lost or logged twice."""
    task = asyncio.ensure_future(coroutine)
    task.add_done_callback(lambda done: done.cancelled() or done.exception())
    return task


async def _ready(value):
    return value


def _optional_name(row: Mapping[str, Any], key: str) -> dict[str, str]:
    """An official localized name from the catalog, kept only when it is a real non-empty string (never generated)."""
    value = row.get(key)
    return {key: " ".join(value.split())[:400]} if isinstance(value, str) and value.strip() else {}


def doctor_place_restriction(criteria: Any) -> frozenset[str]:
    """Folder 07B-2: the kinds of place a doctor search is kept to (empty: every kind of doctor place)."""
    if criteria is None or getattr(criteria, "booking_type", None) != "doctor":
        return frozenset()
    kinds = frozenset(kind for kind in (getattr(criteria, "org_types", None) or ()) if kind in DOCTOR_PROVIDER_TYPES)
    return kinds if kinds != frozenset(DOCTOR_PROVIDER_TYPES) else frozenset()


# ------------------------------------------------------------------------------------------------ rows -> doctors
def _row_key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return str(row.get("doctor_id")), str(row.get("branch_id")), str(row.get("service_id"))


def group_doctors(rows: Iterable[Any]) -> dict[tuple[str, str], dict[str, Any]]:
    """(provider, doctor) -> the doctor with its branches, services and the exact doctor + branch + service combinations of the catalog.
    An incomplete row is a broken contract: the search fails."""
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise RuntimeError("Invalid doctor record.")
        if any(not isinstance(row.get(key), str) or not row[key].strip() for key in _REQUIRED):
            raise RuntimeError("Incomplete doctor record.")
        doctor = grouped.setdefault((row["provider_id"], row["doctor_id"]), {
            "provider_id": row["provider_id"], "provider_name": row["provider_name"], **_optional_name(row, "provider_name_ar"),
            **{key: row[key] for key in ("doctor_id", "doctor_name_ar", "doctor_name_en", "specialty_name_ar", "specialty_name_en")},
            **({"sector_type": row["sector_type"]} if row.get("sector_type") else {}), "branches": [], "services": [], "offerings": []})
        for name, value in (
            ("branches", {"branch_id": row["branch_id"], "branch_name_en": row["branch_name_en"], **_optional_name(row, "branch_name_ar"),
                          **({"branch_governorate": row["branch_governorate"]} if row.get("branch_governorate") else {})}),
            ("services", {key: row[key] for key in ("service_id", "service_name_ar", "service_name_en", "service_type", "duration_minutes")}),
            ("offerings", {key: row[key] for key in ("provider_id", "doctor_id", "branch_id", "branch_name_en", "service_id", "service_name_ar",
                                                     "service_name_en")}),
        ):
            if value not in doctor[name]:
                doctor[name].append(value)
    return grouped


def scoped_to_selection(grouped: dict, selection: Any) -> dict:
    """The grouped doctor records kept to what is chosen so far: the doctor, and the service and branch when they are chosen too."""
    provider, doctor = str(selection.provider_id).lower(), str(selection.doctor_id).lower()
    branch = str(selection.branch_id).lower() if selection.branch_id is not None else None
    service = str(selection.service_ids[0]).lower() if selection.service_ids else None
    kept: dict = {}
    for key, record in grouped.items():
        if str(record.get("provider_id", "")).lower() != provider or str(record.get("doctor_id", "")).lower() != doctor:
            continue
        offerings = [o for o in record.get("offerings", []) if branch in (None, str(o.get("branch_id", "")).lower())
                     and service in (None, str(o.get("service_id", "")).lower())]
        if offerings:
            branches, services = ({str(o.get(name, "")).lower() for o in offerings} for name in ("branch_id", "service_id"))
            kept[key] = {**record, "offerings": offerings,
                         "branches": [b for b in record.get("branches", []) if str(b.get("branch_id", "")).lower() in branches],
                         "services": [x for x in record.get("services", []) if str(x.get("service_id", "")).lower() in services]}
    if not kept:
        raise StaleSelection("The chosen doctor, branch and service are no longer offered together.")
    return kept


# ------------------------------------------------------------------------------------------------ which service is looked up
_VISIT = ("consultation", "كشف", "استشار")
_FIRST = ("check-up", "check up", "checkup", "initial assessment", "assessment", "first visit", "فحص", "تقييم", "معاينه", "اول زياره")
_FOLLOW_UP = ("follow-up", "follow up", "followup", "متابعه", "اعاده", "revisit")


def _says(service: Mapping[str, Any], words: Sequence[str]) -> bool:
    names = f"{service.get('service_name_en') or ''} {service.get('service_name_ar') or ''}"
    text = names.casefold() + " " + normalize(names)
    return any(word in text for word in words)


def first_visit_service(services: Sequence[Mapping[str, Any]]) -> str | None:
    """
    The one service of a doctor that is an ordinary first visit, or None when that is not clear (then the patient is asked which service).

    The catalog's own ``service_type`` says what a consultation is: "Dental Check-up" and "Physiotherapy Initial Assessment" are, although
    their names do not say so. A follow-up never is. Between several, the one called a consultation or كشف, then a check-up or assessment.
    Only the reference for looking up times: it does not choose the service for the patient.
    """
    kept = [s for s in services if not _says(s, _FOLLOW_UP)]
    typed = [s for s in kept if str(s.get("service_type") or "").strip().lower() == "consultation"]
    kept = typed or [s for s in kept if not str(s.get("service_type") or "").strip()]        # without a type (old records) the name decides
    for words in (_VISIT, _FIRST):
        named = {str(s["service_id"]) for s in kept if _says(s, words)}
        if named:
            return next(iter(named)) if len(named) == 1 else None
    only = {str(s["service_id"]) for s in typed}
    return next(iter(only)) if len(only) == 1 else None


def service_to_check(doctor: Mapping[str, Any], *, query: str | None, chosen: bool) -> str | None:
    """The service whose times are looked up for this doctor: the chosen one, the one asked for, or the first visit."""
    ids = {str(o["service_id"]) for o in doctor["offerings"]}
    if chosen or query:
        if len(ids) == 1:
            return next(iter(ids))
        exact = {str(s["service_id"]) for s in doctor["services"]
                 if query and normalize(query) in (normalize(s["service_name_ar"]), normalize(s["service_name_en"]))}
        return next(iter(exact)) if len(exact) == 1 else None
    return first_visit_service(doctor["services"])


def any_visit_service(doctor: Mapping[str, Any]) -> str | None:
    """A consultation of this doctor whose times can be read although WHICH visit is meant is still open: a doctor's services share one
    schedule. Only to know whether the doctor has a free time; the service is still asked, and its own times are read once it is chosen."""
    ids = sorted((str(s["service_id"]) for s in doctor["services"] if str(s.get("service_type") or "").strip().lower() == "consultation"
                  and not _says(s, _FOLLOW_UP)), key=lambda i: (len(i), i))
    return ids[0] if ids else None


# ------------------------------------------------------------------------------------------------ the search
class DoctorSearch(Availability):
    """Uses ``self.executor`` and the service's specialty resolution and relaxed counts."""

    async def _doctor_rows(self, arguments: Mapping[str, Any]) -> tuple[list[Any], bool]:
        """(every matching row, whether some may still be missing). At the tool's limit the same search is made in each public place."""
        async def search(**more: Any) -> list[Any]:
            rows = as_records(await self.executor.call("search_global_doctors", **arguments, **more, limit=DOCTOR_SEARCH_LIMIT))
            if rows is None:
                raise RuntimeError("Invalid doctor discovery response.")
            return rows

        rows = await search()
        if len(rows) < DOCTOR_SEARCH_LIMIT or arguments.get("provider_id"):
            return rows, len(rows) >= DOCTOR_SEARCH_LIMIT
        listed, complete = await self._doctor_places()
        places = list(dict.fromkeys(str(place["id"]) for place in listed if place.get("id")))
        at_once = asyncio.Semaphore(PLACES_AT_ONCE)

        async def of_place(provider_id: str) -> list[Any]:
            async with at_once:
                return await search(provider_id=provider_id)

        found = await asyncio.gather(*(of_place(pid) for pid in places), return_exceptions=True)
        missing = not complete
        union = {_row_key(row): row for row in rows if isinstance(row, dict)}
        for pid, part in zip(places, found):
            if isinstance(part, _NOT_FAILURES):
                raise part
            if isinstance(part, BaseException) or len(part) >= DOCTOR_SEARCH_LIMIT or any(str(row.get("provider_id")) != pid for row in part):
                missing = True
                continue
            union.update((_row_key(row), row) for row in part)
        logger.info("global_doctor_search_by_place places=%d rows=%d complete=%s", len(places), len(union), not missing)
        return sorted(union.values(), key=lambda row: str(row.get("provider_name") or "").casefold()), missing

    async def _doctor_places(self) -> tuple[list[dict[str, Any]], bool]:
        """(the public places that have doctors, whether that is all of them)."""
        parts = await asyncio.gather(*(self.executor.call("list_global_providers", org_type=kind, limit=PROVIDER_LIST_LIMIT)
                                       for kind in DOCTOR_PROVIDER_TYPES), return_exceptions=True)
        found: list[dict[str, Any]] = []
        complete = True
        for part in parts:
            if isinstance(part, _NOT_FAILURES):
                raise part
            records = None if isinstance(part, BaseException) else as_records(part)
            complete = complete and records is not None and len(records) < PROVIDER_LIST_LIMIT
            found += [r for r in records or [] if isinstance(r, dict)]
        return found, complete

    async def _provider_types(self) -> tuple[dict[str, str], dict[str, str]]:
        """(place -> its type, place -> its official Arabic name): a doctor row does not carry the type. A lookup that fails only leaves
        those places without a type; it never fails the turn."""
        places, _ = await self._doctor_places()
        return provider_types(places), provider_arabic_names(places)

    async def _matching_rows(self, criteria: Any, filters: Mapping[str, Any], scope: Mapping[str, Any], timings: dict[str, float]) -> tuple[list[Any], bool]:
        """The rows of the doctor and specialty really meant. The database only looks for the letters: "urology" is inside "Neurology"."""
        started = time.perf_counter()
        name, specialty, service = filters["doctor_name"], filters["specialty"], filters["service_query"]
        if service and not name and not specialty:                         # every place writes the same service its own way
            rows, capped = await self.rows_of_service(service, scope)
        else:
            rows, capped = await self._doctor_rows({**filters, **scope})
        timings["doctor_search_ms"] = _ms(started)
        if not rows and name and not specialty and not service:            # another word order or spelling of the name
            rows = await find_doctors(self.executor.call, name, **scope)
        if getattr(criteria, "doctor_id", None) is not None:               # the server knows which doctor: nobody of a similar name
            rows = [row for row in rows if isinstance(row, dict) and str(row.get("doctor_id")) == str(criteria.doctor_id)]
        if specialty:
            rows = rows_of_specialty(specialty, rows)
        if not rows and specialty and not name and not service:            # "دكتور عيال", a typo: the published specialties decide
            started = time.perf_counter()
            try:
                rows, status = await self._resolved_specialty_rows(specialty, provider_id=scope.get("provider_id"), arguments=dict(scope))
            except Exception as exc:  # noqa: BLE001 - this never makes a turn worse than "none found"
                rows, status = [], f"failed:{type(exc).__name__}"
            timings["specialty_resolution_ms"] = _ms(started)
            logger.info("global_specialty_resolution status=%s rows=%d", status, len(rows))
        wanted = str(scope.get("provider_id") or "").lower()
        if wanted and any(isinstance(row, dict) and str(row.get("provider_id", "")).lower() != wanted for row in rows):
            raise RuntimeError("Provider-scoped doctor search returned another provider.")
        return rows, capped

    async def doctors_of(self, *, specialty: str | None = None, provider_id: Any = None, sector_type: str | None = None,
                         location: str | None = None) -> tuple[list[dict[str, Any]], bool]:
        """(the published doctors of a specialty and / or of one place, whether some may be missing): who they are and where, nothing about times."""
        filters = {"specialty": specialty, "doctor_name": None, "service_query": None}
        scope = {name: value for name, value in (("sector_type", sector_type), ("location", location),
                                                 ("provider_id", str(provider_id) if provider_id is not None else None)) if value}
        (rows, capped), (types, arabic) = await asyncio.gather(self._matching_rows(None, filters, scope, {}), self._provider_types())
        found = [{**d, "org_type": types.get(str(d["provider_id"])), "provider_name_ar": d.get("provider_name_ar") or arabic.get(str(d["provider_id"]))}
                 for d in group_doctors(rows).values()]
        return sorted(found, key=lambda d: (normalize(d["doctor_name_ar"]), str(d["doctor_id"]))), capped

    async def _times(self, criteria: Any, offerings: list[dict[str, Any]], timings: dict[str, float]) -> dict[str, Any]:
        """check_availability; if it breaks altogether the doctors are still returned and the times are reported as not read."""
        started = time.perf_counter()
        try:
            outcome = await self.check_availability(criteria=criteria, offerings=offerings)
            timings["availability_ms"] = _ms(started)
            return outcome
        except _NOT_FAILURES:
            raise
        except BaseException as exc:  # noqa: BLE001
            logger.exception("global_availability_search_failed error_type=%s", type(exc).__name__)
            return {"slots": [], "status": "failed", "incomplete": True, "checked": [], "earliest": {}, "openings": {}, "summary": {
                "state": "checked", "total_offerings": len(offerings), "offerings": 0, "succeeded": 0, "failed": len(offerings), "retried": 0,
                "skipped": 0, "error_types": [type(exc).__name__]}}

    async def _search_doctors(self, plan: Any, criteria: Any, selection: Any) -> Any:
        from medmind.engine.discovery.search.service import GlobalDiscoveryResult

        filters = {"specialty": criteria.specialty, "doctor_name": without_title(criteria.doctor_name), "service_query": criteria.service_query}
        if not any(filters.values()):
            raise ValueError("Doctor search requires a valid filter.")
        location = {name: getattr(criteria, name) for name in ("sector_type", "location") if getattr(criteria, name, None)}
        # Stage 3C: the place the patient chose keeps the search inside it (applied in SQL, before the limit)
        inside = {"provider_id": str(criteria.provider_id)} if getattr(criteria, "provider_id", None) is not None else {}
        timings: dict[str, float] = {}
        rows, capped = await self._matching_rows(criteria, filters, {**location, **inside}, timings)
        grouped = group_doctors(rows)
        picked = selection is not None and selection.booking_type == "doctor" and selection.doctor_id is not None
        if picked:
            grouped = scoped_to_selection(grouped, selection)
        chosen = picked and bool(selection.service_ids)
        doctors = list(grouped.values())

        # "hospitals only": decided by the public provider list before any time is looked up; a place of unknown type is left out
        restricted, listed = doctor_place_restriction(criteria), None
        if restricted and doctors:
            listed = await self._provider_types()
            before, doctors = len(doctors), [d for d in doctors if listed[0].get(str(d["provider_id"])) in restricted]
            logger.info("global_doctor_place_types_applied types=%s kept=%d of=%d", ",".join(sorted(restricted)), len(doctors), before)
        provider_list = _background(_ready(listed) if listed is not None else self._provider_types()) if doctors else None

        others: list[dict[str, Any]] = []
        relaxed = {} if doctors else await self._relaxed_doctor_counts(filters, location, inside, places=others)

        # ---- the service of each doctor, then its times
        pending, lookups = ["branch_service_eligibility"], {"state": "not_ready"}
        offerings: list[dict[str, Any]] = []
        unclear: set[str] = set()                              # places with a doctor whose service is not clear
        outcome: dict[str, Any] | None = None
        later: dict[str, dict] = {}                            # day -> its openings, looked for only when the day asked for has none
        ready = (bool(doctors) and criteria.target_date is not None and criteria.consultation_mode in ("in_person", "online")
                 and not (criteria.time_constraint is not None and criteria.time_constraint.ambiguous))
        if ready:
            for doctor in doctors:
                service_id = service_to_check(doctor, query=criteria.service_query, chosen=chosen)
                if service_id is None and not chosen and not criteria.service_query:
                    service_id = any_visit_service(doctor)
                if service_id is None:
                    unclear.add(str(doctor["provider_id"]))
                offerings += [o for o in doctor["offerings"] if str(o["service_id"]) == service_id]
            offerings = list({offering_key(o): o for o in offerings}.values())
            if offerings:
                outcome = await self._times(criteria, offerings, timings)
                lookups = {**outcome["summary"], **({"service_unresolved_places": len(unclear)} if unclear else {})}
                if outcome["incomplete"]:
                    pending.append("availability_incomplete")
            else:
                lookups = {"state": "service_unresolved"}
                pending.append("service_selection")

        # ---- only what can be booked is offered. With a free time that day: those doctors and places and nobody else. With none: no doctor at
        # all, and the nearest days that have one. Without a day (or a visit mode) nothing was checked: the doctors are the catalog's.
        matching, bookable = doctors, doctors
        if outcome is not None:
            bookable = keep_bookable(doctors, outcome["openings"])
            shown, read, other_hours = bookable or doctors, outcome, False
            if not bookable and criteria.time_constraint is not None:
                # nothing inside the hours asked for: the other hours of the same day are nearer than another day
                same = await self._times(criteria.model_copy(update={"time_constraint": None}), offerings, timings)
                if same["openings"]:
                    later, other_hours = {criteria.target_date.isoformat(): same["openings"]}, True
                    shown, read = keep_bookable(doctors, same["openings"]), same
            places = {str(d["provider_id"]) for d in shown}
            summaries = await self._summaries(criteria, shown, [o for o in offerings if str(o["provider_id"]) in places], read, unclear, provider_list,
                                              timings, later=None if other_hours else later,
                                              days_wanted=ALTERNATIVE_DAYS if inside or filters["doctor_name"] else 1)
            logger.info("global_bookable doctors=%d of=%d other_days=%d", len(bookable), len(doctors), len(later))
        else:
            summaries = await self._summaries(criteria, doctors, offerings, outcome, unclear, provider_list, timings) if doctors else []
        doctors = bookable

        return GlobalDiscoveryResult(
            plan=plan, providers=[], doctors=doctors, slots=outcome["slots"] if outcome else [], matching_doctors=len(matching),
            only_match=matching[0] if len({str(d["doctor_id"]) for d in matching}) == 1 else None,
            alternative_days=alternative_days(later, matching) if not bookable else [],
            later_doctors=keep_bookable(matching, {k: o for day in later.values() for k, o in day.items()}) if matching and not bookable else [],
            availability_status=outcome["status"] if outcome else "not_checked", availability_lookups=lookups, relaxed_matches=relaxed,
            alternative_places=others if relaxed.get("provider") else [],
            provider_summaries=summaries,
            timings=timings,
            applied_filters=(*(name for name, value in filters.items() if value), *location, *(("org_type",) if restricted else ())),
            pending_filters=(
                *pending,
                *(("doctor_results_incomplete",) if capped else ()),
                *(("availability",) if not (outcome and outcome["summary"]["succeeded"] > 0) else ()),
                *(("consultation_mode",) if criteria.consultation_mode is None else ()),
                *(("time_clarification",) if criteria.time_constraint is not None and criteria.time_constraint.ambiguous else ()),
                *(("visit_purpose",) if criteria.service_query is None else ()),        # the first visit was only the reference for the times
            ),
        )

    async def _summaries(self, criteria: Any, doctors: list[dict[str, Any]], offerings: list[dict[str, Any]], outcome: dict[str, Any] | None,
                         unclear: set[str], provider_list: asyncio.Task, timings: dict[str, float], *, later: dict[str, dict] | None = None,
                         days_wanted: int = 1) -> list[dict[str, Any]]:
        """One entry per place, with its first opening on the day asked for; other days are read only when NO place has a time that day
        (``later`` receives them: day -> its openings)."""
        by_day = later if later is not None else {}
        started = time.perf_counter()
        on_date = outcome["earliest"] if outcome else {}

        async def nearest():
            if outcome is None or on_date or criteria.date_only:           # the patient refused other days: none is looked at
                return {}, set(), 0
            began = time.perf_counter()
            *found, days_found = await self._find_nearest_dates(criteria=criteria, offerings=offerings, on_date=on_date, days_wanted=days_wanted)
            by_day.update(days_found)
            timings["nearest_dates_ms"] = _ms(began)
            return found

        async def places():
            began = time.perf_counter()
            try:
                return await provider_list
            finally:
                timings["provider_list_wait_ms"] = _ms(began)

        try:
            (later, unsure, days), (types, arabic) = await asyncio.gather(nearest(), places())
        except _NOT_FAILURES:
            raise
        except BaseException as exc:  # noqa: BLE001 - the doctors are still returned, and nothing is claimed about openings
            logger.exception("global_provider_summary_failed error_type=%s", type(exc).__name__)
            later, unsure, days, types, arabic = {}, {str(o["provider_id"]) for o in offerings}, 0, {}, {}
        timings["summaries_ms"] = _ms(started)
        return build_provider_summaries(doctors=doctors, on_date=on_date, types=types, arabic_names=arabic,
                                        checked=outcome["checked"] if outcome else None, looked_up=[offering_key(o) for o in offerings],
                                        unclear=unclear, later=later, later_incomplete=unsure, days_searched=days)
