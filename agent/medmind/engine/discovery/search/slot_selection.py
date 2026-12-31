
from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Literal

from medmind.engine.discovery.session.context import (
    BookingOption,
    GlobalDiscoveryContext,
)
import re
from medmind.resolvers.time import (
    resolve_time_reply_candidates,
)


SelectionStatus = Literal[
    "no_options",
    "unrecognized",
    "not_offered",
    "ambiguous",
    "matched",
]


@dataclass(frozen=True, slots=True)
class SlotSelectionMatch:
    status: SelectionStatus
    matches: tuple[BookingOption, ...] = ()


def match_offered_slot_by_time(
    *,
    context: GlobalDiscoveryContext,
    time_reply: str,
) -> SlotSelectionMatch:
    """
    Match an extracted time reply against
    the current session's offered options.

    This function does not create bookings
    or change session state.

    Provider, doctor, branch and service IDs
    are taken only from stored BookingOptions.
    """

    if not context.offered_options:
        return SlotSelectionMatch(
            status="no_options",
        )

    # Reuse the existing Arabic/English
    # time resolver.
    candidates = resolve_time_reply_candidates(
        time_reply
    )

    if not candidates:
        return SlotSelectionMatch(
            status="unrecognized",
        )

    candidate_times = {
        time.fromisoformat(candidate)
        for candidate in candidates
    }

    matches = tuple(
        option
        for option in context.offered_options
        if option.slot_time in candidate_times
    )

    if not matches:
        return SlotSelectionMatch(
            status="not_offered",
        )

    if len(matches) > 1:
        return SlotSelectionMatch(
            status="ambiguous",
            matches=matches,
        )

    return SlotSelectionMatch(
        status="matched",
        matches=matches,
    )


def extract_offered_time_reply(message: str) -> str | None:
    """
    Recognize a time-selection reply.

    Do not interpret new search requests as selections.
    Complex messages continue to Qwen.
    """
    cleaned = " ".join(message.strip().split())

    cleaned = re.sub(
        r"^(?:عايزة|عايز|عاوزة|عاوز|"
        r"اختاري|اختار|احجزي|احجز|احجزلي|ممكن)"
        r"\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )

    cleaned = re.sub(
        r"^(?:ميعاد|موعد|الميعاد)\s+",
        "",
        cleaned,
    )

    cleaned = re.sub(
        r"^الساعة\s+",
        "",
        cleaned,
    )

    if not cleaned:
        return None

    # Only accept expressions supported by
    # the existing strict time resolver.
    if not resolve_time_reply_candidates(cleaned):
        return None

    return cleaned