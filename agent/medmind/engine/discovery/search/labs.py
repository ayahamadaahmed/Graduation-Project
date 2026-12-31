"""The free times of laboratories: which laboratories, which of their branches, and which days can really be booked.

The same rule as for doctors (bookable.py): a laboratory or a branch is offered for a day only when a free time of it was READ for that day,
inside the hours asked for. Read-only; every lookup goes through ``lab_slots``, which refuses a record of another laboratory, branch or day.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, time, timedelta
from typing import Any

from medmind.engine.discovery.search.availability import _NOT_FAILURES, _int_env, one_of_each_in_turn

logger = logging.getLogger("uvicorn.error")

AT_ONCE = 5
MAX_LOOKUPS = 60                          # one lookup is one branch on one day
SECONDS = 12.0


@dataclass
class LabDay:
    """What was read of some branches on one day: branch -> its first free time, and the branches that could not be read."""
    day: date
    first: dict[tuple[str, str], time] = field(default_factory=dict)
    unread: set[tuple[str, str]] = field(default_factory=set)


def fits(start: time, criteria: Any) -> bool:
    if criteria.not_before is not None and start < criteria.not_before:
        return False
    constraint = criteria.time_constraint
    return constraint is None or any(window.matches(start) for window in constraint.alternatives)


class LabTimes:
    """Uses ``provider_branches`` and ``lab_slots`` of the search service."""

    async def lab_day(self, branches: Iterable[tuple[str, str]], *, criteria: Any, day: date, seconds: float = SECONDS) -> LabDay:
        """``branches``: (laboratory, branch). At most MAX_LOOKUPS are read, every laboratory's first; the rest count as not read."""
        wanted = one_of_each_in_turn(set(branches), group=lambda b: b[0], order=lambda b: b)
        found, gate = LabDay(day, unread=set(wanted[MAX_LOOKUPS:])), asyncio.Semaphore(AT_ONCE)
        deadline = asyncio.get_running_loop().time() + seconds

        async def read(branch: tuple[str, str]) -> None:
            async with gate:
                left = deadline - asyncio.get_running_loop().time()
                if left <= 0:
                    raise TimeoutError
                rows = await asyncio.wait_for(self.lab_slots(provider_id=branch[0], branch_id=branch[1], slot_date=day), timeout=left)
            times = [t for t in (time.fromisoformat(row["start_time"]) for row in rows) if fits(t, criteria)]
            if times:
                found.first[branch] = min(times)

        outcomes = await asyncio.gather(*(read(b) for b in wanted[:MAX_LOOKUPS]), return_exceptions=True)
        for branch, outcome in zip(wanted, outcomes):
            if isinstance(outcome, _NOT_FAILURES):
                raise outcome
            if isinstance(outcome, BaseException):
                found.unread.add(branch)
        return found

    async def lab_next_days(self, branches: Sequence[tuple[str, str]], *, criteria: Any, days_wanted: int = 3) -> tuple[list[LabDay], int, bool]:
        """(the later days with a free time, the nearest first; days searched; whether every schedule was read)."""
        max_days, loop = 14 if criteria.soonest else _int_env("GLOBAL_NEAREST_DATE_MAX_DAYS", 7, 0, 14), asyncio.get_running_loop()
        deadline, days, searched, all_read = loop.time() + SECONDS, [], 0, True
        for step in range(1, max_days + 1):
            left = deadline - loop.time()
            if len(days) >= days_wanted or left < 0.5:
                all_read = all_read and len(days) >= days_wanted
                break
            read = await self.lab_day(branches, criteria=criteria.model_copy(update={"not_before": None}), day=criteria.target_date + timedelta(days=step),
                                      seconds=left)
            searched, all_read = step, all_read and not read.unread
            if read.first:
                days.append(read)
        return days, searched, all_read

    async def bookable_labs(self, result: Any, criteria: Any) -> Any:
        """A laboratory search with a day: only the laboratories with a free time that day, the earliest first. None: ``alternative_days`` says when
        they do. A laboratory whose branches or times could not be read is left out, and the answer says that some could not be checked."""
        labs = {str(p["id"]): p for p in result.providers if p.get("id")}

        async def branches_of(lab: str) -> list[tuple[str, str]]:
            return [(lab, str(row["branch_id"])) for row in await self.provider_branches(provider_id=lab)]

        listed = await asyncio.gather(*(branches_of(lab) for lab in labs), return_exceptions=True)
        for outcome in listed:
            if isinstance(outcome, _NOT_FAILURES):
                raise outcome
        unlisted = {lab for lab, outcome in zip(labs, listed) if isinstance(outcome, BaseException)}
        branches = [b for outcome in listed if not isinstance(outcome, BaseException) for b in outcome]
        today = await self.lab_day(branches, criteria=criteria, day=criteria.target_date)

        def with_times(read: LabDay) -> list[dict[str, Any]]:
            first: dict[str, time] = {}
            for (lab, _branch), at in read.first.items():
                first[lab] = min(at, first.get(lab, at))
            return [{**labs[lab], "first_opening": {"date": read.day.isoformat(), "time": at.strftime("%H:%M")}}
                    for lab, at in sorted(first.items(), key=lambda item: (item[1], str(labs[item[0]].get("name") or "").casefold()))]

        open_now, all_read = with_times(today), not (today.unread or unlisted)
        logger.info("global_bookable_labs open=%d of=%d all_read=%s", len(open_now), len(labs), all_read)
        checked = {"matching_providers": len(labs), "availability_status": "complete" if all_read else "partial",
                   "pending_filters": tuple(f for f in result.pending_filters if f != "availability")}
        nothing_read = not branches or len(today.unread) == len(set(branches))           # the schedules do not answer now: the next days would not either
        if open_now or criteria.date_only or nothing_read:
            return replace(result, providers=open_now, **checked)
        days, searched, later_read = await self.lab_next_days(branches, criteria=criteria, days_wanted=1)
        return replace(result, providers=[], later_providers=[{**row, "first_opening": {**row["first_opening"], "later": True}} for row in with_times(days[0])] if days else [],
                        days_searched=searched,
                       **{**checked, "availability_status": "complete" if all_read and later_read else "partial"})
