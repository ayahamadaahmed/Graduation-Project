"""Two recognisers for the same piece of speech: the primary, and an authorised backup that is asked only when the primary could not answer.

The switch is made per PIECE (a stretch of at most ten seconds, still in memory), so nothing is recorded, replayed or guessed: the backup hears exactly the
bytes the primary was sent. Both stay behind their OWN privacy gate and key; a backup whose gate is closed is simply not used, and nothing is ever sent to a
provider the deployment did not authorise. An empty answer is an answer (silence), never a reason to ask someone else.

After ``trip_after`` failures in a row the primary is left alone for ``rest_s`` seconds, so a provider that is down does not add its time-out to every line.
``report_reasons`` says, in codes only, that the backup was used: the transcript's completeness report shows it to the doctor.
"""
from __future__ import annotations

import time
from typing import Any, Callable, List, Optional

from medscribe.ports.speech_to_text import SttFailure, SttUnavailable

NOT_THE_PROVIDERS_FAULT = frozenset({"bad_audio_chunk"})      # the backup would refuse the same bytes


class FallbackSegmentTranscriber:
    def __init__(self, primary: Any, backup: Any, *, trip_after: int = 2, rest_s: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        self._primary, self._backup = primary, backup
        self._trip_after, self._rest_s, self._clock = trip_after, rest_s, clock
        self._failures = 0
        self._rest_until = float("-inf")
        self.primary_failures = 0
        self.backup_pieces = 0
        self.max_span_ms = min(primary.max_span_ms, backup.max_span_ms)

    @property
    def model_name(self) -> str:
        return self._primary.model_name

    def closed_because(self) -> List[str]:
        """Usable while EITHER recogniser is: closed only when both are, and then for the primary's reasons."""
        problems = list(self._primary.closed_because())
        return problems if problems and self._backup.closed_because() else []

    def report_reasons(self) -> tuple:
        return ("stt_backup_used",) if self.backup_pieces else ()

    async def transcribe_async(self, pcm_s16le: bytes, sample_rate_hz: int, language: Optional[str]) -> Any:
        backup_open = not self._backup.closed_because()
        resting = self._clock() < self._rest_until
        if not (resting and backup_open) and not self._primary.closed_because():
            try:
                heard = await self._primary.transcribe_async(pcm_s16le, sample_rate_hz, language)
                self._failures = 0
                return heard
            except (SttFailure, SttUnavailable) as error:
                if getattr(error, "code", None) in NOT_THE_PROVIDERS_FAULT:
                    raise
                self.primary_failures += 1
                self._failures += 1
                if self._failures >= self._trip_after:
                    self._rest_until, self._failures = self._clock() + self._rest_s, 0
                if not backup_open:
                    raise
        heard = await self._backup.transcribe_async(pcm_s16le, sample_rate_hz, language)
        self.backup_pieces += 1
        return heard
