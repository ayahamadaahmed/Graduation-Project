"""A speech-to-text adapter for tests and demos. It makes NO network call, runs NO recognition and keeps NO audio.

It plays back a script of results (``medscribe.voice.synthetic_scenarios``) as audio chunks arrive, so the whole voice pipeline can be
exercised: ordering, partial results, failures, slow providers, unusable results. It records only the sequence number and SIZE of each chunk
(never the bytes), so a test can show how much audio reached it without anything that could be a recording being kept.

A passing test with this adapter shows the voice service's own rules. It shows nothing about how any real provider behaves.
"""

from __future__ import annotations

import asyncio
from typing import List, Optional, Sequence, Tuple

from medscribe.ports.speech_to_text import (
    MAX_AUDIO_CHUNK_BYTES,
    AudioChunk,
    SttFailure,
    SttResult,
    StreamConfig,
)


class RecordingStream:

    def __init__(self, owner: "RecordingSpeechToText", config: StreamConfig, script: Sequence[SttResult]) -> None:
        self._owner = owner
        self.config = config
        self._remaining: List[SttResult] = list(script)
        self._pending: List[SttResult] = []
        self.received: List[Tuple[int, int]] = []  # (chunk number, size in bytes) - never the audio itself
        self.polls = 0
        self.finished = False
        self.aborted = False

    async def _maybe_wait(self) -> None:
        if self._owner.delay_seconds:
            await asyncio.sleep(self._owner.delay_seconds)

    async def send(self, chunk: AudioChunk) -> None:
        await self._maybe_wait()

        if self.aborted or self.finished:
            raise SttFailure("stream_closed")

        if not isinstance(chunk.data, (bytes, bytearray)) or not 0 < len(chunk.data) <= MAX_AUDIO_CHUNK_BYTES:
            raise SttFailure("bad_audio_chunk")

        if self.received and chunk.seq != self.received[-1][0] + 1:
            raise SttFailure("chunk_out_of_order")

        limit = self._owner.send_fails_after

        if limit is not None and len(self.received) >= limit:
            raise self._owner.send_error or SttFailure("send_failed")

        self.received.append((chunk.seq, len(chunk.data)))

        take, self._remaining = self._remaining[: self._owner.results_per_chunk], self._remaining[self._owner.results_per_chunk:]
        self._pending.extend(take)

    async def poll(self) -> List[SttResult]:
        await self._maybe_wait()

        if self.aborted:
            raise SttFailure("stream_closed")

        self.polls += 1
        limit = self._owner.poll_fails_after

        if limit is not None and self.polls > limit:
            raise self._owner.poll_error or SttFailure("poll_failed")

        out: List[SttResult] = []

        if self._owner.partials and self._remaining:
            nxt = self._remaining[0]
            out.append(SttResult(is_final=False, text=nxt.text[: max(1, len(nxt.text) // 2)], start_ms=nxt.start_ms, end_ms=nxt.start_ms,
                                 speaker_label=nxt.speaker_label))

        out.extend(self._pending)
        self._pending = []

        return out

    async def finish(self) -> List[SttResult]:
        await self._maybe_wait()

        if self.aborted:
            raise SttFailure("stream_closed")

        if self._owner.finish_error is not None:
            raise self._owner.finish_error

        out, self._pending, self._remaining = [*self._pending, *self._remaining], [], []
        self.finished = True

        return out

    async def abort(self) -> None:
        self.aborted = True
        self._pending, self._remaining = [], []


class RecordingSpeechToText:
    """``script`` is played back ``results_per_chunk`` results per audio chunk. The failure switches are for tests."""

    deployment = "simulated"

    def __init__(self, script: Sequence[SttResult] = (), *, results_per_chunk: int = 1, partials: bool = False, model: str = "scripted-v1") -> None:
        self._script = list(script)
        self._model = model
        self.results_per_chunk = results_per_chunk
        self.partials = partials
        self.streams: List[RecordingStream] = []
        self.open_error: Optional[BaseException] = None
        self.send_fails_after: Optional[int] = None
        self.send_error: Optional[BaseException] = None
        self.poll_fails_after: Optional[int] = None
        self.poll_error: Optional[BaseException] = None
        self.finish_error: Optional[BaseException] = None
        self.delay_seconds: float = 0.0

    @property
    def provider_name(self) -> str:
        return "recording"

    @property
    def model_name(self) -> Optional[str]:
        return self._model

    @property
    def synthetic(self) -> bool:
        return True

    async def open_stream(self, config: StreamConfig) -> RecordingStream:
        if self.open_error is not None:
            raise self.open_error

        stream = RecordingStream(self, config, self._script)
        self.streams.append(stream)

        return stream
