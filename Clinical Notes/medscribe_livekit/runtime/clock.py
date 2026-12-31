"""The session clock of a persisted consultation.

Consent rows are stored as milliseconds after the session's ``timeline_origin`` (a database instant). The engine's gate must read and write the SAME
timeline, so the clock starts at the wall-clock distance from that origin and then runs on the monotonic clock (immune to wall-clock adjustments)."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Callable

from medscribe_livekit.engine.intake import SessionClock


class OriginClock(SessionClock):
    def __init__(self, origin: datetime, *, wall: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        if origin.tzinfo is None:
            raise ValueError("the timeline origin must be timezone-aware")
        super().__init__()
        self._offset_ms = max(0, int((wall() - origin).total_seconds() * 1000))

    def now_ms(self) -> int:
        return self._offset_ms + super().now_ms()
