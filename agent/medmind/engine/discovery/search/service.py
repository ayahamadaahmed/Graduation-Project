"""The public catalog of every provider, for one Global turn: doctors with their times (doctors.py, availability.py), places, services,
laboratory tests and times, and the facts of one place. Read-only; everything comes from the public MCP tools."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, time as ClockTime
from typing import Any

from medmind.core.tool_errors import MCPToolError, classify_tool_error_text
from medmind.core.tools import build_global_tool_executor
from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan, GlobalDiscoveryPlanner
from medmind.engine.discovery.replies.services import (MAX_TERMS, SERVICE_SEARCH_LIMIT, ServiceLookup, clean_service_rows, name_matches,
                                                       probe_text, term_variants, term_words)
from medmind.engine.discovery.search.availability import as_records as _as_records
from medmind.engine.discovery.search.doctors import DOCTOR_SEARCH_LIMIT, DoctorSearch, StaleSelection  # noqa: F401  (turn/pipeline.py)
from medmind.engine.discovery.search.labs import LabTimes
from medmind.engine.discovery.search.procedures import Procedures
from medmind.engine.discovery.search.names import find_doctors, rows_of_specialty
from medmind.engine.discovery.session.context import GlobalSearchCriteria
from medmind.entity_ids import entity_id

logger = logging.getLogger("uvicorn.error")

# p50: how many doctor offerings of one provider an information answer reads (the public search's maximum)
INFO_DOCTOR_LIMIT = 50

# increment 1: the published specialties the resolution reads, per catalog (public rows only), and for how long
SPECIALTY_CATALOG_TTL = 600.0
_SPECIALTY_CATALOG: dict[tuple[Any, str], tuple[float, list[dict[str, Any]]]] = {}


def clear_specialty_catalog() -> None:
    _SPECIALTY_CATALOG.clear()


def specialty_entities(rows: Iterable[dict[str, Any]]):
    """One entity per published specialty id (its stored Arabic and English names), from public doctor rows."""
    from medmind.entity_resolution import Entity

    found: dict[str, Any] = {}
    for row in rows:
        sid = str(row.get("specialty_id") or "").lower()
        if sid and sid not in found:
            found[sid] = Entity("specialty", sid, tuple(n for n in (row.get("specialty_name_ar"), row.get("specialty_name_en")) if n),
                                provider_id=str(row.get("provider_id") or "").lower() or None)
    return list(found.values())


def resolved_service_rows(term: str, rows: Sequence[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    """The rows of the ONE service ``term`` confidently means among ``rows`` (a provider's own services), or ()."""
    from medmind.entity_resolution import Entity, resolve

    entities = {}
    for row in rows:
        sid = str(row.get("service_id") or "")
        if sid and sid not in entities:
            entities[sid] = Entity("service", sid, tuple(n for n in (row.get("service_name_ar"), row.get("service_name_en")) if n))
    resolution = resolve(term, entities.values(), kind="service")
    best = resolution.best
    if best is None or best.approximate:
        return ()
    return tuple(row for row in rows if str(row.get("service_id")) == best.entity.id)


PUBLIC_FIELDS = frozenset({
    "id",
    "name",
    "name_ar",
    "slug",
    "org_type",
    "default_language",
    "sector_type",
})


@dataclass(frozen=True, slots=True)
class GlobalDiscoveryResult:
    plan: GlobalDiscoveryPlan
    providers: list[dict[str, Any]]
    applied_filters: tuple[str, ...]
    pending_filters: tuple[str, ...]

    doctors: list[dict[str, Any]] = field(
        default_factory=list,
    )

    slots: list[dict[str, Any]] = field(
        default_factory=list,
    )

    availability_status: str = "not_checked"

    # Only when nothing matched: for each condition, how many results exist if ONLY that condition is removed.
    # Counted by real searches, never estimated.
    relaxed_matches: dict[str, int] = field(
        default_factory=dict,
    )

    # What happened to availability in this search (state, counts, error types). Never identifiers.
    availability_lookups: dict[str, Any] = field(
        default_factory=dict,
    )

    # Stage 3D final: inside the chosen provider nothing matched, and the same search at every other place found these places (from
    # the verified doctor rows: provider_id and official names, in the backend's order). Never availability: that is not checked here.
    alternative_places: list[dict[str, Any]] = field(
        default_factory=list,
    )

    # One verified summary per provider found by a doctor search: name, type, sector, areas, counts and the nearest opening
    # (see medmind.engine.discovery.search.summary). Empty for every other search.
    provider_summaries: list[dict[str, Any]] = field(
        default_factory=list,
    )

    # The doctors above are only those with a free time on the day asked for. How many matched before that; and, when none has one: the
    # nearest later days that do (search.bookable.alternative_days) and the doctors of those days. Never offered as doctors of this day.
    matching_doctors: int = 0
    only_match: dict[str, Any] | None = None           # that doctor's record, when exactly one matched
    alternative_days: list[dict[str, Any]] = field(
        default_factory=list,
    )
    later_doctors: list[dict[str, Any]] = field(
        default_factory=list,
    )

    # The same for a laboratory search with a day (search.labs): the laboratories above are those with a free time that day; how many matched
    # before; the ones of the nearest later day when none has; how many later days were read.
    matching_providers: int = 0
    later_providers: list[dict[str, Any]] = field(
        default_factory=list,
    )
    days_searched: int = 0

    # p30: how long each stage of a doctor search took (milliseconds; no patient data): doctor_search_ms, availability_ms,
    # nearest_dates_ms, provider_list_wait_ms, summaries_ms.
    timings: dict[str, float] = field(
        default_factory=dict,
    )


class GlobalDiscoveryService(LabTimes, Procedures, DoctorSearch):

    def __init__(
        self,
        *,
        planner: GlobalDiscoveryPlanner,
        tools: Iterable = (),
        executor: Any = None,
    ) -> None:

        self.planner = planner

        # Enforce the global MCP allowlist.
        self.executor = executor if executor is not None else build_global_tool_executor(tools)

        # increment 1: which catalog the specialty snapshot belongs to (the MCP address in production, set by the route; this
        # service's own tools otherwise)
        self.catalog_key = id(self.executor)

    async def search(
        self,
        message: str,
    ) -> GlobalDiscoveryResult:
        """
        Backward-compatible global search.

        Runs Qwen once, then executes discovery.
        """

        plan = await self.planner.plan(message)

        return await self.search_plan(plan)

    async def search_plan(
        self,
        plan: GlobalDiscoveryPlan,
        *,
        criteria: GlobalSearchCriteria | None = None,
        selection: Any = None,
    ) -> GlobalDiscoveryResult:
        """
        Execute global discovery using an existing plan.

        Does NOT call Qwen again.

        Stage 3E: ``selection`` (a complete doctor ProviderSelection of the chosen provider) keeps the doctor search to the chosen
        doctor and to the chosen branch and service of that doctor: the availability is read for that exact offering only. When the
        catalog no longer joins them, StaleSelection is raised (nothing else is searched).
        """

        if plan.action == "clarify":
            return GlobalDiscoveryResult(
                plan=plan,
                providers=[],
                applied_filters=(),
                pending_filters=(),
            )

        if criteria is not None and criteria.booking_type == "doctor":
            return await self._search_doctors(plan, criteria, selection)

        result = await self._discover_providers(
            plan,
            criteria,
        )
        if criteria is not None and criteria.booking_type == "lab" and criteria.target_date is not None and result.providers \
                and not (criteria.time_constraint is not None and criteria.time_constraint.ambiguous):
            return await self.bookable_labs(result, criteria)
        return result

    async def one_reading(self, plan: Any, criteria: GlobalSearchCriteria, *, selection: Any = None) -> Any:
        """"الساعة 10" without morning or evening: when only one of the two has a free time that day for what is searched, that is the time meant, and nothing
        has to be asked. None: both have one, neither has, or the schedules could not all be read - then it is asked as before."""
        constraint = criteria.time_constraint
        if constraint is None or not constraint.ambiguous or criteria.target_date is None or (criteria.booking_type == "doctor" and criteria.consultation_mode is None):
            return None
        labs = await self._discover_providers(plan, criteria) if criteria.booking_type == "lab" else None
        if criteria.booking_type not in ("doctor", "lab") or labs is not None and not labs.providers:
            return None
        open_in = []
        for window in constraint.alternatives:                       # one after the other: equal statements sent together only wait for each other
            one = type(constraint)(kind=constraint.kind, alternatives=(window,))
            asked = criteria.model_copy(update={"time_constraint": one, "date_only": True})
            found = await self.bookable_labs(labs, asked) if labs is not None else await self._search_doctors(plan, asked, selection)
            if found.availability_status != "complete":
                return None
            if found.providers if labs is not None else found.slots:
                open_in.append(one)
        return open_in[0] if len(open_in) == 1 else None

    async def free_times(self, *, criteria: GlobalSearchCriteria, offering: dict[str, Any]) -> list[dict[str, Any]]:
        """The free times of ONE doctor, branch and service on the criteria's day, read now (one retry, as every availability lookup)."""
        read = await self.check_availability(criteria=criteria, offerings=[offering])
        if read["status"] != "complete":
            raise RuntimeError("The times could not be read.")
        return read["slots"]

    async def doctors_called(self, name: str) -> list[dict[str, Any]]:
        """Folder 21 Gate 1: the public doctor rows a name fits, at every place (search_global_doctors, read-only)."""
        return await find_doctors(self.executor.call, name)

    async def _relaxed_doctor_counts(
        self,
        filters: dict[str, Any],
        location_filters: dict[str, Any],
        provider_scope: dict[str, Any] | None = None,
        places: list[dict[str, Any]] | None = None,
    ) -> dict[str, int]:
        """
        A doctor search found nothing: for each condition, how many
        doctors match when ONLY that condition is removed.

        A search always keeps at least one of specialty, doctor name
        and service, so the backend contract is respected. A probe
        that fails is left out; it never fails the turn.
        """

        everything = {**filters, **location_filters}

        text_names = [
            name for name, value in filters.items() if value
        ]

        probes: list[tuple[str, dict[str, Any]]] = []

        for name, value in everything.items():

            if not value:
                continue

            remaining = {**everything, name: None}

            if not any(remaining.get(key) for key in filters):
                continue

            probes.append((name, remaining))

        if not text_names:
            return {}

        # Stage 3C: inside the chosen provider, also the same search at every other place (the "provider" condition removed)
        if provider_scope:
            probes.append(("provider", dict(everything)))

        async def count(arguments: dict[str, Any], scope: dict[str, Any] | None, keep: list | None = None) -> int:

            raw = _as_records(
                await self.executor.call(
                    "search_global_doctors",
                    **arguments,
                    **(scope or {}),            # Stage 3C: a relaxed count stays inside the chosen provider (except "provider")
                    limit=50,
                )
            )

            if raw is None:
                raise RuntimeError(
                    "Invalid doctor discovery response."
                )

            raw = rows_of_specialty(arguments.get("specialty"), raw)        # Folder 21 Gate 1

            if keep is not None:
                # Stage 3D final: the other places of the widened search, each once, never the chosen one
                chosen = str((provider_scope or {}).get("provider_id") or "").lower()
                seen: set[str] = set()
                for row in raw:
                    pid = str(row.get("provider_id") or "") if isinstance(row, dict) else ""
                    if pid and pid.lower() != chosen and pid not in seen and row.get("provider_name"):
                        seen.add(pid)
                        keep.append({
                            "provider_id": pid,
                            "provider_name": row.get("provider_name"),
                            **({"provider_name_ar": row["provider_name_ar"]} if row.get("provider_name_ar") else {}),
                        })

            return len({
                (row.get("provider_id"), row.get("doctor_id"))
                for row in raw
                if isinstance(row, dict)
            })

        results = await asyncio.gather(
            *(
                count(arguments, None if name == "provider" else provider_scope, places if name == "provider" else None)
                for name, arguments in probes
            ),
            return_exceptions=True,
        )

        relaxed: dict[str, int] = {}

        for (name, _), outcome in zip(probes, results):

            if isinstance(outcome, asyncio.CancelledError):
                raise outcome

            if isinstance(outcome, Exception):
                continue

            relaxed[name] = outcome

        return relaxed

    async def _discover_providers(
        self,
        plan: GlobalDiscoveryPlan,
        criteria: GlobalSearchCriteria | None,
    ) -> GlobalDiscoveryResult:
        """
        Provider discovery. When it finds nothing, it also counts what
        removing ONE condition (place, sector or service) would find,
        so the answer can say which condition excluded everything.
        """

        result = await self._discover_providers_once(
            plan,
            criteria,
        )

        if result.providers:
            return result

        active = [
            name
            for name, value in (
                (
                    "location",
                    criteria.location
                    if criteria is not None and criteria.location
                    else plan.location,
                ),
                (
                    "sector_type",
                    criteria.sector_type
                    if criteria is not None and criteria.sector_type
                    else plan.sector_type,
                ),
                (
                    "service_query",
                    (plan.service_query or "").strip()
                    # Stage 3D: the tests of a lab search are its service condition
                    or bool(self._lab_terms(plan, criteria)),
                ),
            )
            if value
        ]

        if not active:
            return result

        def without(name: str):

            return (
                plan.model_copy(update={name: None}),
                criteria.model_copy(
                    update={name: None, **({"lab_tests": ()} if name == "service_query" else {})}
                )
                if criteria is not None
                else None,
            )

        outcomes = await asyncio.gather(
            *(
                self._discover_providers_once(*without(name))
                for name in active
            ),
            return_exceptions=True,
        )

        relaxed: dict[str, int] = {}

        for name, outcome in zip(active, outcomes):

            if isinstance(outcome, asyncio.CancelledError):
                raise outcome

            if isinstance(outcome, Exception):
                continue

            relaxed[name] = len(outcome.providers)

        return replace(result, relaxed_matches=relaxed)

    @staticmethod
    def _lab_terms(plan: GlobalDiscoveryPlan, criteria: GlobalSearchCriteria | None) -> tuple[str, ...]:
        """Stage 3D: the tests a lab search must find (each one), when the plan names no service of its own."""
        if criteria is None or criteria.booking_type != "lab" or (plan.service_query or "").strip():
            return ()
        return tuple(str(t).strip() for t in criteria.lab_tests if str(t).strip())[:MAX_TERMS]

    async def _service_rows(self, **arguments: Any) -> list[Any]:
        """Stage 3D: one search_global_services call (the public tool; provider_id only when given), as records."""
        rows = _as_records(await self.executor.call("search_global_services", **arguments))
        if rows is None:
            raise RuntimeError("Invalid service discovery response.")
        return rows

    async def lab_test_rows(self, queries: Iterable[str]) -> list[dict[str, Any]]:
        """
        Folder 08 (WP1): the public catalog's rows for each query (search_global_services, read-only, no provider or tenant scope:
        the public catalog only), one list without repeats. Used to recognize a laboratory test the patient names; nothing is chosen.
        """
        found: dict[tuple[str, str], dict[str, Any]] = {}
        for query in list(dict.fromkeys(str(q).strip() for q in queries if str(q).strip()))[:8]:
            for row in await self._service_rows(query=query[:100], limit=SERVICE_SEARCH_LIMIT):
                if isinstance(row, dict) and row.get("provider_id") and row.get("service_id"):
                    found.setdefault((str(row["provider_id"]), str(row["service_id"])), row)
        return list(found.values())

    async def service_offerers(
        self,
        term: str,
        *,
        scope: dict[str, Any],
        org_types: Iterable[str] = (),
        names: dict[str, str] | None = None,
    ) -> tuple[set[str], bool]:
        """
        Stage 3D: (provider_ids that offer ``term``, the search may be incomplete), under the same sector and place. Every search
        form of the term is tried, and its most distinctive word with only names that contain EVERY word of it: providers write the
        same test differently ("صورة دم كاملة", "صورة الدم الكاملة"), so the union of what they find is the answer.
        """
        wanted = set(org_types)
        incomplete = False
        tried: set[str] = set()

        def offering(rows: list[Any], words: list[str] | None = None) -> set[str]:
            found = {
                str(row.get("provider_id")): row
                for row in rows
                if isinstance(row, dict)
                and row.get("provider_id")
                and (not wanted or row.get("org_type") in wanted)
                and (words is None or name_matches(row, words))
            }
            if names is not None:
                # Stage 3D final: the official names of the places found, to name them to the patient
                for pid, row in found.items():
                    if row.get("provider_name"):
                        names.setdefault(pid, str(row["provider_name"]))
            return set(found)

        found: set[str] = set()
        for form in term_variants(term):
            tried.add(form)
            rows = await self._service_rows(query=form, limit=SERVICE_SEARCH_LIMIT, **scope)
            incomplete = incomplete or len(rows) >= SERVICE_SEARCH_LIMIT
            found |= offering(rows)

        probe, words = probe_text(term), term_words(term)
        if probe and words and probe not in tried:
            rows = await self._service_rows(query=probe, limit=SERVICE_SEARCH_LIMIT, **scope)
            incomplete = incomplete or len(rows) >= SERVICE_SEARCH_LIMIT
            found |= offering(rows, words)

        return found, incomplete

    async def provider_services(
        self,
        *,
        provider_id: str | int,
        terms: Iterable[str] = (),
    ) -> list[ServiceLookup]:
        """
        Stage 3D: the services of ONE provider (search_global_services with provider_id: the backend scopes it in SQL). Without terms
        its services are listed; otherwise one lookup per term (as typed, then its other search forms, then by its most distinctive
        word with every word required). Every row must be of that provider, or the call fails closed.
        """
        pid = entity_id(provider_id)
        terms = [str(t).strip() for t in terms if str(t).strip()][:MAX_TERMS]

        if not terms:
            rows = clean_service_rows(await self._service_rows(provider_id=pid, limit=SERVICE_SEARCH_LIMIT), pid)
            return [ServiceLookup(None, tuple(rows), None, len(rows) >= SERVICE_SEARCH_LIMIT, "listing")]

        lookups: list[ServiceLookup] = []
        listing: list[dict[str, Any]] | None = None
        for term in terms:
            tried: set[str] = set()
            incomplete = False
            found: ServiceLookup | None = None
            for form in term_variants(term):
                tried.add(form)
                rows = clean_service_rows(
                    await self._service_rows(query=form, provider_id=pid, limit=SERVICE_SEARCH_LIMIT), pid,
                )
                if rows:
                    found = ServiceLookup(term, tuple(rows), form, len(rows) >= SERVICE_SEARCH_LIMIT, "text")
                    break
            if found is None:
                probe, words = probe_text(term), term_words(term)
                if probe and words and probe not in tried:
                    rows = clean_service_rows(
                        await self._service_rows(query=probe, provider_id=pid, limit=SERVICE_SEARCH_LIMIT), pid,
                    )
                    matched = tuple(row for row in rows if name_matches(row, words))
                    incomplete = len(rows) >= SERVICE_SEARCH_LIMIT
                    if matched:
                        found = ServiceLookup(term, matched, probe, incomplete, "words")
            if found is None:
                # increment 1: words the text search cannot find ("صورة دم", "رنين", a typo) resolved against THIS provider's own
                # services; only a confident, non-approximate match counts (otherwise "not found" stays the honest answer)
                if listing is None:
                    listing = clean_service_rows(await self._service_rows(provider_id=pid, limit=SERVICE_SEARCH_LIMIT), pid)
                matched = resolved_service_rows(term, listing)
                if matched:
                    found = ServiceLookup(term, matched, None, len(listing) >= SERVICE_SEARCH_LIMIT, "resolved")
            lookups.append(found or ServiceLookup(term, (), None, incomplete, "none"))
        return lookups

    async def provider_branches(self, *, provider_id: str | int) -> list[dict[str, Any]]:
        """
        Stage 3E: the active branches of ONE provider (list_global_provider_branches: the public catalog's branch list of a verified
        provider). Every row must be of that provider and carry its id and names, or the call fails closed.
        """
        pid = entity_id(provider_id)
        rows = _as_records(await self.executor.call("list_global_provider_branches", provider_id=pid))
        if rows is None:
            raise RuntimeError("Invalid branch response.")
        branches: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict) or str(row.get("provider_id", "")).lower() != pid.lower():
                raise RuntimeError("A branch of another provider.")
            if not row.get("branch_id") or not str(row.get("name_en") or "").strip():
                raise RuntimeError("Incomplete branch record.")
            branches.append({key: row.get(key) for key in ("branch_id", "provider_id", "name_ar", "name_en", "governorate")})
        return branches

    # ------------------------------------------------------------------------------------------------ increment 1: entity resolution
    async def specialty_catalog(self, *, provider_id: str | None = None) -> list[dict[str, Any]]:
        """
        The published doctor rows the specialty resolution reads: of ONE provider (one provider-scoped search), or of every public
        doctor provider (one list per doctor type, then one provider-scoped search each). Cached for SPECIALTY_CATALOG_TTL seconds
        per catalog (public data only; the same rows any anonymous caller can read).
        """
        cache_key = (self.catalog_key, str(provider_id).lower() if provider_id else "*")
        cached = _SPECIALTY_CATALOG.get(cache_key)
        if cached is not None and time.monotonic() - cached[0] < SPECIALTY_CATALOG_TTL:
            return cached[1]
        if provider_id:
            rows, _ = await self.provider_doctors(provider_id=provider_id)
        else:
            rows = []
            for org_type in ("clinic", "hospital", "medical_center"):
                for provider in await self.public_providers(org_type=org_type):
                    found, _ = await self.provider_doctors(provider_id=provider["id"])
                    rows += found
        _SPECIALTY_CATALOG[cache_key] = (time.monotonic(), rows)
        return rows

    async def _resolved_specialty_rows(self, specialty: str, *, provider_id: str | None, arguments: dict[str, Any]):
        from medmind.entity_resolution import resolve

        # Only words that match NO specialty need resolving: when the specialty alone (inside the chosen place, if any) finds
        # doctors, the empty result comes from the other conditions (day, place, sector) and is answered as such, unchanged.
        alone = _as_records(await self.executor.call(
            "search_global_doctors", specialty=specialty, limit=DOCTOR_SEARCH_LIMIT, **({"provider_id": provider_id} if provider_id else {}),
        ))
        if rows_of_specialty(specialty, alone or []):            # Folder 21 Gate 1: rows of another specialty are no match
            return [], "text_matches"
        entities = specialty_entities(await self.specialty_catalog(provider_id=provider_id))
        resolution = resolve(specialty, entities, kind="specialty")
        chosen = [m for m in resolution.top() if not m.approximate and m.score >= 0.85]
        if not chosen:
            return [], resolution.status
        concepts = {c for m in chosen for c in m.concepts}
        if resolution.status == "ambiguous" and not (len(concepts) == 1 and all(set(m.concepts) == concepts for m in chosen)):
            return [], "ambiguous"                       # different specialties: the reply says none found; nothing is guessed
        wanted = {str(m.entity.id).lower() for m in chosen}
        names = sorted({n for m in chosen for n in m.entity.names[:1] if n})
        rows: list[Any] = []
        seen: set[tuple[str, str, str]] = set()
        for name in names:
            found, _ = await self._doctor_rows({"specialty": name, **arguments})
            for row in found:
                if not isinstance(row, dict) or str(row.get("specialty_id") or "").lower() not in wanted:
                    continue                             # another specialty whose name contains this one: never mixed in
                ident = (str(row.get("doctor_id")), str(row.get("branch_id")), str(row.get("service_id")))
                if ident not in seen:
                    seen.add(ident)
                    rows.append(row)
        return rows, "resolved" if rows else resolution.status

    # ------------------------------------------------------------------------------------------------ p50: information answers
    async def provider_doctors(self, *, provider_id: str | int, specialty: str | None = None) -> tuple[list[dict[str, Any]], bool]:
        """
        p50: the published doctor offerings of ONE provider (search_global_doctors with provider_id: the backend scopes it in SQL),
        optionally of one specialty, for "which specialties / doctors does it have". Read-only public catalog data; nothing about
        availability. Every row must be of that provider with a doctor and a specialty name, or the call fails closed. The second
        value is True when the search hit its limit (the provider may have more).
        """
        pid = entity_id(provider_id)
        arguments: dict[str, Any] = {"provider_id": pid, "limit": INFO_DOCTOR_LIMIT}
        if isinstance(specialty, str) and specialty.strip():
            arguments["specialty"] = " ".join(specialty.split())[:100]
        rows = _as_records(await self.executor.call("search_global_doctors", **arguments))
        if rows is None:
            raise RuntimeError("Invalid doctor response.")
        capped = len(rows) >= INFO_DOCTOR_LIMIT
        rows = rows_of_specialty(arguments.get("specialty"), rows)          # Folder 21 Gate 1
        kept: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict) or str(row.get("provider_id", "")).lower() != pid.lower():
                raise RuntimeError("A doctor of another provider.")
            if not row.get("doctor_id") or not (row.get("specialty_name_en") or row.get("specialty_name_ar")):
                raise RuntimeError("Incomplete doctor record.")
            kept.append({key: row.get(key) for key in (
                "provider_id", "doctor_id", "doctor_name_ar", "doctor_name_en", "specialty_id", "specialty_name_ar", "specialty_name_en",
                "branch_id", "branch_name_ar", "branch_name_en", "branch_governorate",
            )})
        return kept, capped

    async def public_providers(self, *, org_type: str) -> list[dict[str, Any]]:
        """p50: the verified public providers of one type (list_global_providers, public fields only), to find a place by its name."""
        rows = _as_records(await self.executor.call("list_global_providers", org_type=org_type, limit=50))
        if rows is None:
            raise RuntimeError("Invalid provider discovery response.")
        found = []
        for row in rows:
            if isinstance(row, dict) and row.get("id") and isinstance(row.get("name"), str) and row["name"].strip():
                found.append({key: row.get(key) for key in PUBLIC_FIELDS})
        return found

    async def lab_slots(self, *, provider_id: str | int, branch_id: str | int, slot_date: date) -> list[dict[str, Any]]:
        """
        Stage 3F-lab: the free times of ONE branch of ONE laboratory on one day (search_global_lab_slots: the public, read-only lab
        availability). Every record must be of that laboratory, branch and day with valid ids and times, or the call fails closed;
        nothing is invented or reserved. Sorted by time, one record per slot.
        """
        pid, bid = entity_id(provider_id), entity_id(branch_id)
        raw = await self.executor.call("search_global_lab_slots", provider_id=pid, branch_id=bid, slot_date=slot_date, limit=20)
        tool_error = classify_tool_error_text(raw)
        if tool_error is not None:
            raise MCPToolError(tool_error)
        rows = _as_records(raw)
        if rows is None:
            raise RuntimeError("Invalid laboratory availability response.")
        slots: dict[str, dict[str, Any]] = {}
        for row in rows:
            if not isinstance(row, dict):
                raise RuntimeError("Invalid laboratory availability record.")
            try:
                slot_id = entity_id(row["id"])
                same = (entity_id(row["provider_id"]), entity_id(row["branch_id"]), date.fromisoformat(str(row["slot_date"])[:10])) == (
                    pid, bid, slot_date)
                start = ClockTime.fromisoformat(str(row["start_time"])[:8])
                end = ClockTime.fromisoformat(str(row["end_time"])[:8])
            except (KeyError, ValueError, TypeError) as exc:
                raise RuntimeError("Malformed laboratory availability record.") from exc
            if not same or end <= start:
                raise RuntimeError("Laboratory availability record failed validation.")
            slots.setdefault(slot_id, {"slot_id": str(slot_id), "provider_id": str(pid), "branch_id": str(bid),
                                       "slot_date": slot_date.isoformat(), "start_time": start.isoformat(), "end_time": end.isoformat()})
        return sorted(slots.values(), key=lambda s: (s["start_time"], s["slot_id"]))

    async def other_offerers(
        self,
        term: str,
        *,
        sector_type: str | None = None,
        location: str | None = None,
        org_types: Iterable[str] = (),
        exclude: str | int | None = None,
    ) -> tuple[int, bool, list[dict[str, Any]]]:
        """
        Stage 3D: how many OTHER providers (of these types, sector and place) offer ``term``, whether the count may be cut, and those
        providers (provider_id and official name from the verified rows, in the backend's order).
        """
        scope = {name: value for name, value in (("sector_type", sector_type), ("location", location)) if value}
        names: dict[str, str] = {}
        ids, incomplete = await self.service_offerers(term, scope=scope, org_types=org_types, names=names)
        left = entity_id(exclude) if exclude is not None else None
        others = [{"provider_id": pid, "provider_name": name} for pid, name in names.items() if pid.lower() != left and pid in ids]
        return len({i.lower() for i in ids} - {left}), incomplete, others

    async def search_offering(
        self,
        plan: GlobalDiscoveryPlan,
        criteria: GlobalSearchCriteria | None,
        *,
        terms: Iterable[str],
        exclude: str | int | None = None,
    ) -> GlobalDiscoveryResult:
        """
        Stage 3D: the providers of the plan's types (sector and place as in the criteria) that offer EVERY term, without ``exclude``
        (the place the patient just left). The same verified listing and service search as any provider discovery.
        """
        result = await self._discover_providers_once(
            plan.model_copy(update={"service_query": None}),
            criteria.model_copy(update={"provider_id": None}) if criteria is not None else None,
            terms=tuple(terms),
        )
        if exclude is not None:
            left = entity_id(exclude)
            result = replace(result, providers=[p for p in result.providers if str(p.get("id") or "").lower() != left])
        if criteria is not None and criteria.booking_type == "lab" and criteria.target_date is not None and result.providers:
            return await self.bookable_labs(result, criteria)
        return result

    async def _discover_providers_once(
        self,
        plan: GlobalDiscoveryPlan,
        criteria: GlobalSearchCriteria | None,
        *,
        terms: tuple[str, ...] | None = None,
    ) -> GlobalDiscoveryResult:
        """
        Provider discovery: hospitals, clinics, medical centers
        and laboratories, narrowed by sector and place.

        Public catalog data only. The sector and the place are
        applied by the database; a named service keeps only the
        providers that really offer it.
        """

        location = (
            criteria.location
            if criteria is not None and criteria.location
            else plan.location
        )

        sector_type = (
            criteria.sector_type
            if criteria is not None and criteria.sector_type
            else plan.sector_type
        )

        scope = {
            name: value
            for name, value in (
                ("sector_type", sector_type),
                ("location", location),
            )
            if value
        }

        service_query = (
            plan.service_query or ""
        ).strip()

        # Stage 3D: the tests of a lab search (or the terms of search_offering) keep only the providers offering every one of them
        tests = self._lab_terms(plan, criteria) if terms is None else tuple(terms)

        # A service match needs the whole list of each type, so the
        # service filter is not applied to a truncated list.
        limit = 50 if service_query or tests else 20

        providers: list[dict[str, Any]] = []
        seen: set[str] = set()

        for org_type in plan.org_types:

            raw = await self.executor.call(
                "list_global_providers",
                org_type=org_type,
                limit=limit,
                **scope,
            )

            raw = _as_records(raw)

            if raw is None:
                raise RuntimeError(
                    "Invalid provider discovery response."
                )

            for item in raw:

                if not isinstance(item, dict):
                    raise RuntimeError(
                        "Invalid provider record."
                    )

                # A record of another type than the one asked for is a backend or contract fault: fail closed.
                if item.get("org_type") != org_type:
                    raise RuntimeError(
                        "Provider type mismatch."
                    )

                provider_id = item.get("id")

                if (
                    not isinstance(provider_id, str)
                    or not provider_id.strip()
                ):
                    raise RuntimeError(
                        "Incomplete provider record."
                    )

                if provider_id in seen:
                    continue

                seen.add(provider_id)

                providers.append({
                    key: value
                    for key, value in item.items()
                    if key in PUBLIC_FIELDS
                })

        applied: list[str] = ["org_type", *scope]
        pending: list[str] = []

        if service_query:

            if len(service_query) < 2:
                pending.append("service_query")

            elif providers:

                found = await self.executor.call(
                    "search_global_services",
                    query=service_query,
                    limit=50,
                    **scope,
                )

                found = _as_records(found)

                if found is None:
                    raise RuntimeError(
                        "Invalid service discovery response."
                    )

                offering = {
                    row.get("provider_id")
                    for row in found
                    if isinstance(row, dict)
                }

                providers = [
                    provider
                    for provider in providers
                    if provider.get("id") in offering
                ]

                applied.append("service_query")

                # The service search is capped; at the cap a provider
                # that offers the service may be missing from it.
                if len(found) >= 50:
                    pending.append("service_results_incomplete")

        elif tests and providers:
            # Stage 3D: every test must be offered (each one searched in its forms, under the same sector and place)
            incomplete = False
            for test in tests:
                offering, capped = await self.service_offerers(test, scope=scope)
                incomplete = incomplete or capped
                providers = [provider for provider in providers if provider.get("id") in offering]
                if not providers:
                    break
            applied.append("lab_tests" if terms is None else "service_query")
            if incomplete:
                pending.append("service_results_incomplete")

        return GlobalDiscoveryResult(
            plan=plan,
            providers=providers,
            applied_filters=tuple(applied),
            pending_filters=tuple(pending),
        )
