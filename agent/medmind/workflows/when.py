"""A day and a clock time the way the conversation says them: "السبت 26 ديسمبر" and "5 العصر", not "2026-12-26" and "17:00".

On a voice call the plain values stay: the Voice Gateway turns them into speech itself, and it is not part of this batch."""
from __future__ import annotations

from typing import Any


def day_text(state: Any, day: Any) -> str:
    from medmind.engine.discovery.replies.doctor import say_date

    raw = str(day or "")[:10]
    return raw if state.channel == "voice" else say_date(raw, "en" if state.language == "en" else "ar") or raw


def clock_text(state: Any, clock: Any) -> str:
    from medmind.engine.discovery.replies.doctor import say_time

    raw = str(clock or "")[:5]
    return raw if state.channel == "voice" else say_time(raw, "en" if state.language == "en" else "ar") or raw


def slot_text(state: Any, slot: Any) -> str:
    """One offered time, with "(أونلاين)" for an online one."""
    from medmind.visit_mode import time_label

    raw = slot.start_time[:5]
    return time_label(slot, state.language).replace(raw, clock_text(state, raw), 1)
