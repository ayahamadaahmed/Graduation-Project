"""Free times of doctors, read from the public catalog (Component 6; before, inside search/service.py).

SQL Server decides what is free: every time here comes from ``search_global_doctor_slots`` in this very turn. Nothing is cached, reserved
or estimated, and a schedule that could not be read is counted as unread, never as "no appointments".

  find_doctor_slots      one offering (provider, doctor, branch, service) on one day
  check_availability     many offerings on one day: bounded in number, concurrency and time, one retry of a transient failure
  _find_nearest_dates    the first later day for the places without a time on the day asked for
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, time as ClockTime, timedelta
from typing import Any
from uuid import uuid4

from medmind.core.tool_errors import MCPToolError, classify_tool_error_text
from medmind.engine.discovery.search.bookable import openings_of
from medmind.engine.discovery.search.summary import earliest_per_provider, offering_key
from medmind.engine.discovery.session.context import GlobalSearchCriteria
from medmind.entity_ids import entity_id

logger = logging.getLogger("uvicorn.error")

MAX_SLOTS_RETURNED = 60
SLOTS_PER_OFFERING = 20


class _BudgetExhausted(Exception):
    """The time budget of the availability search ran out before this lookup started."""


_NOT_FAILURES = (asyncio.CancelledError, KeyboardInterrupt, SystemExit)


def _is_failure(outcome: Any) -> bool:
    """A lookup outcome that is an error of any kind (including exception groups raised by the MCP client), except cancellation."""
    return isinstance(outcome, BaseException) and not isinstance(outcome, _NOT_FAILURES)


def _failure_reason(outcome: BaseException) -> str:
    """A fixed-vocabulary label for a failed lookup: what kind of failure it was, never its text."""
    if isinstance(outcome, MCPToolError):
        return outcome.reason
    if isinstance(outcome, _BudgetExhausted):
        return "budget"
    if isinstance(outcome, (asyncio.TimeoutError, TimeoutError)):
        return "timeout"
    if type(outcome).__name__ in ("ExceptionGroup", "BaseExceptionGroup"):
        return "exception_group"
    if isinstance(outcome, ValueError):
        return "invalid_request"
    if type(outcome) is RuntimeError:
        return "invalid_response"
    return type(outcome).__name__.lower()


def _is_transient(outcome: BaseException) -> bool:
    """Worth asking again: not an invalid request, not the budget, not a request the backend rejected."""
    if isinstance(outcome, (ValueError, _BudgetExhausted)):
        return False
    return outcome.info.retryable if isinstance(outcome, MCPToolError) else True


def _int_env(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return value if low <= value <= high else default


def as_records(raw: Any) -> list[Any] | None:
    """The MCP result parser returns ONE record as a bare dict (a list only for zero or several). Anything that is neither is None."""
    return [raw] if isinstance(raw, dict) else raw if isinstance(raw, list) else None


def one_of_each_in_turn(items: Iterable[Any], *, group, order) -> list[Any]:
    """``items`` so that every group is served before any group is served twice. A list that has to be cut then loses the last items of
    each place, never a whole place. The same items always give the same order."""
    groups: dict[str, list[Any]] = {}
    for item in sorted(items, key=order):
        groups.setdefault(group(item), []).append(item)
    queues = [groups[name] for name in sorted(groups)]
    return [queue[i] for i in range(max((len(q) for q in queues), default=0)) for queue in queues if i < len(queue)]


def _fair_order(offerings: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return one_of_each_in_turn(offerings, group=lambda o: str(o["provider_id"]), order=offering_key)


def slot_order(slot: Mapping[str, Any]) -> tuple:
    return slot["slot_date"], slot["start_time"], slot["provider_id"], slot["slot_id"]


def _error_names(outcome: BaseException) -> tuple:
    cause = outcome.__cause__
    return (type(outcome).__name__, _failure_reason(outcome), getattr(outcome, "http_status", None), type(cause).__name__ if cause is not None else "-")


class Availability:
    """Uses ``self.executor`` (the read-only public tools)."""

    executor: Any

    async def find_doctor_slots(self, *, criteria: GlobalSearchCriteria, offering: Mapping[str, Any], limit: int = SLOTS_PER_OFFERING) -> list[dict[str, Any]]:
        """The free times of one offering on ``criteria.target_date`` in the visit mode chosen, inside the time asked for. The offering comes
        from the public doctor search, never from a model. A record of another doctor, place, day or mode fails the whole lookup."""
        if criteria.booking_type != "doctor" or criteria.target_date is None:
            raise ValueError("Doctor booking date is required.")
        if criteria.consultation_mode is None:
            raise ValueError("Consultation mode must be selected.")
        if not 1 <= limit <= SLOTS_PER_OFFERING:
            raise ValueError("Invalid slot limit.")
        constraint = criteria.time_constraint
        if constraint is not None and constraint.ambiguous:
            raise ValueError("Ambiguous time requires clarification.")
        window = constraint.alternatives[0] if constraint is not None else None
        ids = {name: entity_id(offering[name]) for name in ("provider_id", "doctor_id", "branch_id", "service_id")}
        # Only the inclusive start goes to the backend; the exact borders of the window are checked below.
        raw = await self.executor.call("search_global_doctor_slots", **ids, slot_date=criteria.target_date,
                                       start_from=window.start if window is not None else criteria.not_before, start_until=None, limit=limit,
                                       consultation_mode=criteria.consultation_mode)
        tool_error = classify_tool_error_text(raw)
        if tool_error is not None:
            raise MCPToolError(tool_error)
        rows = as_records(raw)
        if rows is None:
            raise RuntimeError("Invalid availability response.")
        matching = []
        for item in rows:
            if not isinstance(item, dict):
                raise RuntimeError("Invalid availability record.")
            try:
                slot_id = entity_id(item["id"])
                same = all(entity_id(item[name]) == ids[name] for name in ("provider_id", "doctor_id", "branch_id"))
                day = date.fromisoformat(str(item["slot_date"]))
                start, end = ClockTime.fromisoformat(str(item["start_time"])), ClockTime.fromisoformat(str(item["end_time"]))
            except (KeyError, ValueError, TypeError) as exc:
                raise RuntimeError("Malformed availability record.") from exc
            # GA-1: a record without the field is in person
            if not same or day != criteria.target_date or end <= start or (item.get("consultation_mode") or "in_person") != criteria.consultation_mode:
                raise RuntimeError("Availability record failed validation.")
            if (criteria.not_before is not None and start < criteria.not_before) or (window is not None and not window.matches(start)):
                continue
            matching.append({"slot_id": str(slot_id), **{name: str(value) for name, value in ids.items()}, "slot_date": day.isoformat(),
                             "start_time": start.isoformat(), "end_time": end.isoformat()})
        return sorted(matching, key=lambda slot: (slot["start_time"], slot["slot_id"]))[:limit]

    async def check_availability(self, *, criteria: GlobalSearchCriteria, offerings: Sequence[dict[str, Any]], budget_seconds: float | None = None) -> dict[str, Any]:
        """
        The free times of many offerings on one day: {"slots", "status" (complete | partial | failed), "summary" (counts and reasons),
        "incomplete", "checked" (the offerings whose schedule was read), "earliest" (the first opening of each place), "openings" (the first
        opening of each doctor at each branch, see ``bookable``)}.

        Bounded: at most GLOBAL_AVAILABILITY_MAX_OFFERINGS lookups, GLOBAL_AVAILABILITY_CONCURRENCY at a time, within
        GLOBAL_AVAILABILITY_BUDGET_SECONDS, then one sequential retry of each transient failure. What was not read is counted.
        """
        cap = _int_env("GLOBAL_AVAILABILITY_MAX_OFFERINGS", 60, 1, 60)
        semaphore = asyncio.Semaphore(_int_env("GLOBAL_AVAILABILITY_CONCURRENCY", 5, 1, 6))
        budget = _int_env("GLOBAL_AVAILABILITY_BUDGET_SECONDS", 25, 2, 90)
        max_retries = _int_env("GLOBAL_AVAILABILITY_MAX_RETRIES", 6, 0, 12)
        budget = budget if budget_seconds is None else max(min(budget, budget_seconds), 0.5)
        correlation, started, loop = uuid4().hex[:8], time.perf_counter(), asyncio.get_running_loop()
        deadline = loop.time() + budget
        ordered = _fair_order(offerings)
        batch = ordered[:cap]

        async def lookup(offering: dict[str, Any], seconds: float) -> list[dict[str, Any]]:
            return await asyncio.wait_for(self.find_doctor_slots(criteria=criteria, offering=offering, limit=SLOTS_PER_OFFERING), timeout=seconds)

        async def first_attempt(offering: dict[str, Any]) -> list[dict[str, Any]]:
            async with semaphore:
                if deadline - loop.time() <= 0:
                    raise _BudgetExhausted()
                return await lookup(offering, deadline - loop.time())

        outcomes: list[Any] = list(await asyncio.gather(*(first_attempt(item) for item in batch), return_exceptions=True))
        for outcome in outcomes:
            if isinstance(outcome, _NOT_FAILURES):
                raise outcome

        retried = recovered = 0
        first_reasons: set[str] = set()
        for index, outcome in enumerate(outcomes):
            if not _is_failure(outcome):
                continue
            first_reasons.add(_failure_reason(outcome))
            line = "global_availability_lookup_failed correlation=%s error_type=%s reason=%s http_status=%s cause_type=%s attempt=%d"
            logger.warning(line, correlation, *_error_names(outcome), 1)
            if not _is_transient(outcome) or retried >= max_retries or loop.time() >= deadline:
                continue
            retried += 1
            await asyncio.sleep(0.2)
            try:
                outcomes[index] = await lookup(batch[index], max(deadline - loop.time(), 0.1))
                recovered += 1
            except _NOT_FAILURES:
                raise
            except BaseException as exc:  # noqa: BLE001 - includes exception groups from the MCP client
                outcomes[index] = exc
                logger.warning(line, correlation, *_error_names(exc), 2)

        read = [(batch[i], outcome) for i, outcome in enumerate(outcomes) if not isinstance(outcome, BaseException)]
        failures = [outcome for outcome in outcomes if _is_failure(outcome) and not isinstance(outcome, _BudgetExhausted)]
        skipped = len(ordered) - len(batch) + sum(isinstance(outcome, _BudgetExhausted) for outcome in outcomes)
        unique = {(s["provider_id"], s["slot_id"], s["service_id"]): s for _, slots in read for s in slots}
        earliest = earliest_per_provider(unique.values())              # before the list is cut
        openings = openings_of(unique.values())
        kept = one_of_each_in_turn(unique.values(), group=lambda s: s["provider_id"], order=slot_order)[:MAX_SLOTS_RETURNED]

        summary: dict[str, Any] = {
            "state": "checked", "total_offerings": len(ordered), "offerings": len(read) + len(failures), "succeeded": len(read),
            "failed": len(failures), "retried": retried, "recovered": recovered, "skipped": skipped,
            "error_types": sorted({type(f).__name__ for f in failures}),
            # why lookups failed: of the first attempts (including those a retry recovered) and of the final outcome
            "first_attempt_reasons": sorted(first_reasons), "error_reasons": sorted({_failure_reason(f) for f in failures}),
        }
        from medmind.environment import is_test          # Folder 08: the one APP_ENV reader

        if os.getenv("GLOBAL_AI_DEBUG_AVAILABILITY", "off").strip().lower() == "on" and is_test():
            summary["errors"] = [f"{type(f).__name__}: {str(f)[:160]}" for f in failures]
        logger.info("global_availability_lookups correlation=%s total=%d checked=%d succeeded=%d failed=%d retried=%d recovered=%d skipped=%d "
                    "first_attempt_reasons=%s slots=%d ms=%.0f", correlation, len(ordered), summary["offerings"], len(read), len(failures), retried,
                    recovered, skipped, ",".join(sorted(first_reasons)) or "-", len(kept), (time.perf_counter() - started) * 1000)
        return {"slots": sorted(kept, key=slot_order), "status": "failed" if not read else "partial" if failures or skipped else "complete",
                "summary": summary, "incomplete": bool(failures or skipped), "checked": [offering_key(offering) for offering, _ in read],
                "earliest": earliest, "openings": openings}

    async def _find_nearest_dates(self, *, criteria: GlobalSearchCriteria, offerings: list[dict[str, Any]],
                                  on_date: Mapping[str, tuple[str, str, int]], days_wanted: int = 1) \
            -> tuple[dict[str, tuple[str, str, int]], set[str], int, dict[str, dict]]:
        """
        (place -> its first opening after the day asked for, the places with a schedule that was not read on some day before that opening, days
        searched, day -> its openings). A place is searched until it has ``days_wanted`` days. Day by day, at most GLOBAL_NEAREST_DATE_MAX_DAYS within GLOBAL_NEAREST_DATE_BUDGET_SECONDS, only for the places still
        without a time; the time asked for applies on every day. Information only: such a time cannot be picked before the day is changed.
        """
        max_days = 14 if criteria.soonest else _int_env("GLOBAL_NEAREST_DATE_MAX_DAYS", 7, 0, 14)
        later: dict[str, tuple[str, str, int]] = {}
        by_day: dict[str, dict] = {}
        days_of: dict[str, int] = {}
        unsure: set[str] = set()
        if max_days == 0 or criteria.target_date is None:
            return later, unsure, 0, by_day
        waiting: dict[str, list[dict[str, Any]]] = {}
        for item in offerings:
            if str(item["provider_id"]) not in on_date:
                waiting.setdefault(str(item["provider_id"]), []).append(item)
        loop, searched = asyncio.get_running_loop(), 0
        deadline = loop.time() + _int_env("GLOBAL_NEAREST_DATE_BUDGET_SECONDS", 12, 2, 60)
        for step in range(1, max_days + 1):
            if not waiting or (criteria.soonest and by_day):         # "the nearest": the first day any of them has is the answer
                break
            remaining = deadline - loop.time()
            if remaining < 0.5:                                      # out of time: these places were not searched on the days left
                unsure.update(waiting)
                break
            outcome = await self.check_availability(
                criteria=criteria.model_copy(update={"target_date": criteria.target_date + timedelta(days=step), "not_before": None}),
                offerings=[item for items in waiting.values() for item in items], budget_seconds=remaining)
            searched, read, found = step, set(outcome.get("checked", [])), outcome.get("earliest", {})
            for provider_id, items in list(waiting.items()):
                if provider_id not in later and any(offering_key(item) not in read for item in items):
                    unsure.add(provider_id)
                if provider_id in found:
                    later.setdefault(provider_id, found[provider_id])
                    days_of[provider_id] = days_of.get(provider_id, 0) + 1
                    if days_of[provider_id] >= days_wanted:
                        del waiting[provider_id]
            if outcome.get("openings"):
                by_day[(criteria.target_date + timedelta(days=step)).isoformat()] = outcome["openings"]
        return later, unsure, searched, by_day
