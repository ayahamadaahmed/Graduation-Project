"""The nearest appointment when the visit type is not known: both types are looked up, and nothing is assumed."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from medmind.engine.discovery.replies.reception import clock
from medmind.engine.discovery.replies.doctor import say_date

logger = logging.getLogger(__name__)


async def nearest_of_each_mode(service: Any, plan: Any, context: Any, picked: Any = None) -> dict[str, tuple[str, str]] | None:
    """{"in_person" / "online": (day, time)} of the types that have a free time; None when one of them could not be read (then the type is asked)."""
    from medmind.engine.discovery.choice.providers import patients_picks

    picks = patients_picks(picked)

    async def of(mode: str) -> tuple[str, str] | None:
        result = await service.search_plan(plan, criteria=context.criteria.model_copy(update={"consultation_mode": mode}), **({"selection": picks} if picks is not None else {}))
        if result.doctors:
            return min((d["first_opening"]["date"], d["first_opening"]["time"]) for d in result.doctors)
        if result.alternative_days:
            return result.alternative_days[0]["date"], result.alternative_days[0]["time"]
        if result.availability_status != "complete" and result.matching_doctors:
            raise RuntimeError("The schedules could not be read.")
        return None

    try:
        in_person, online = await asyncio.gather(of("in_person"), of("online"))
    except Exception as exc:  # noqa: BLE001 - the ordinary question is asked, and the search after it reports its own failure
        logger.warning("global_nearest_of_each_mode_skipped reason=%s", type(exc).__name__)
        return None
    return {mode: found for mode, found in (("in_person", in_person), ("online", online)) if found is not None}


def both_modes_text(found: dict[str, tuple[str, str]], language: str) -> str:
    def said(mode: str) -> str:
        day, time_ = found[mode]
        return f"يوم {say_date(day, language)} الساعة {clock(time_, language)}" if language == "ar" else f"{say_date(day, language)} at {clock(time_, language)}"

    if language == "ar":
        return f"أقرب ميعاد في العيادة {said('in_person')}، وأونلاين {said('online')}. أنهي أنسب؟"
    return f"The nearest at the clinic is {said('in_person')}, and online {said('online')}. Which suits better?"
