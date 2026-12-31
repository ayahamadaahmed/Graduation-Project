"""The COMPLETE recording of one consultation: what the doctor's browser uploaded between Start and Stop, held in memory until it is transcribed.

Why it exists. The passive scribe never listens live. The doctor records the whole consultation, stops, and only then is the recording sent to the speech-to-text
provider, as one finished recording. Before, every uploaded chunk was recognised the moment it arrived, inside the upload request, so a provider problem
surfaced as a failed UPLOAD of some chunk number and ended the session. Now uploading and transcribing are two separate stages:

* RECORDING STAGE (this file): chunks are only stored, in order, and checked. Chunk numbers start at 1 and each is one after the last. A chunk repeated with the
  same audio changes nothing (a retry after a lost answer is safe); a chunk repeated with different audio is refused. When the browser says it has sent everything,
  the recording is checked against what the browser says it sent (number of chunks, bytes and, when given, the SHA-256 of all the audio) and against the format
  (16 kHz mono signed 16-bit PCM: an even number of bytes), a minimum length and not being silent. Only then is it READY for transcription.
* TRANSCRIPTION STAGE (``VoiceService.transcribe_recording``): the whole recording is handed to the recogniser. Nothing recognised is stored until the recording
  has been recognised from start to end, so a failure leaves no half-transcript, and the recording stays here, READY, for another try.

Privacy. The audio is held in memory only: never written to disk, never logged, dropped when the transcription succeeds, when the recording is discarded or the
session closed or cancelled, and after ``RECORDING_TTL_SECONDS`` of no use. It does not survive a restart of the server (the browser still holds its own copy until
the doctor clears it, and can upload it again). Nothing here knows any provider, database or clock beyond the ``time`` module.
"""

from __future__ import annotations

import hashlib
import sys
import time
from array import array
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

SAMPLE_RATE_HZ = 16_000
BYTES_PER_SAMPLE = 2
MAX_RECORDING_BYTES = 12 * 60 * SAMPLE_RATE_HZ * BYTES_PER_SAMPLE          # twelve minutes
MIN_RECORDING_MS = 1_000                                                   # a recording shorter than this is a mis-click, not a consultation
SILENCE_PEAK = 8                                                           # a recording whose loudest sample is below this (of 32768) holds no signal
RECORDING_TTL_SECONDS = 2 * 60 * 60
MAX_HELD_RECORDINGS = 16


class RecordingError(Exception):
    """A recording rule was broken. ``code`` is machine-readable, ``message`` a sentence for the doctor with no audio and no text in it."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class TranscriptionRun:
    """What the last attempt to transcribe this recording did, for the page: it is shown, never trusted."""

    phase: str = "idle"                                  # idle | running | failed | done | no_speech
    attempts: int = 0
    stage: Optional[str] = None                          # starting | recognising | speakers | saving
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    counts: Dict[str, int] = field(default_factory=dict)
    failure: Optional[Dict[str, Any]] = None
    segments_added: int = 0
    stream: Any = field(default=None, repr=False)        # the live recogniser stream, only while running (its progress counters are read for the page)

    def elapsed_ms(self, now: float) -> Optional[int]:
        if self.started_at is None:
            return None

        return int(((self.finished_at if self.finished_at is not None else now) - self.started_at) * 1000)


@dataclass
class Recording:
    audio: bytearray = field(default_factory=bytearray, repr=False)
    digests: List[str] = field(default_factory=list)
    fingerprint: Any = field(default_factory=hashlib.sha256, repr=False)
    ready: bool = False
    sha256: Optional[str] = None
    peak: int = 0
    audio_held: bool = True
    bytes_total: int = 0
    clock: Callable[[], float] = field(default=time.monotonic, repr=False)
    last_used: float = 0.0
    run: TranscriptionRun = field(default_factory=TranscriptionRun)

    def __post_init__(self) -> None:
        self.last_used = self.clock()

    @property
    def chunks(self) -> int:
        return len(self.digests)

    @property
    def duration_ms(self) -> int:
        return self.bytes_total * 1000 // (SAMPLE_RATE_HZ * BYTES_PER_SAMPLE)

    def touch(self) -> None:
        self.last_used = self.clock()

    def accept(self, seq: int, data: bytes) -> bool:
        """Store chunk ``seq``. True when it was new, False when it was a repeat of a chunk already stored (nothing changed)."""

        if self.ready:
            raise RecordingError("recording_complete", "The recording is already complete. Discard it to record again.")

        if not self.audio_held:
            raise RecordingError("recording_complete", "The audio of this recording was already used.")

        digest = hashlib.sha256(data).hexdigest()

        if 1 <= seq <= len(self.digests):
            if self.digests[seq - 1] == digest:
                self.touch()

                return False

            raise RecordingError("chunk_conflict", f"Chunk {seq} was already received, with different audio. Discard the recording and upload it again from chunk 1.")

        if seq != len(self.digests) + 1:
            raise RecordingError("chunk_out_of_order", f"Audio chunks must arrive in order. Chunk {len(self.digests) + 1} is next; chunk {seq} was sent.")

        if len(self.audio) + len(data) > MAX_RECORDING_BYTES:
            raise RecordingError("recording_too_long", f"A recording is at most {MAX_RECORDING_BYTES // (SAMPLE_RATE_HZ * BYTES_PER_SAMPLE * 60)} minutes.")

        self.audio.extend(data)
        self.fingerprint.update(data)
        self.digests.append(digest)
        self.bytes_total = len(self.audio)
        self.touch()

        return True

    def complete(self, chunks: int, size: int, sha256: Optional[str]) -> None:
        """Check what was received against what the browser says it sent, and mark the recording READY. Raises ``RecordingError`` and leaves the state as it was."""

        if self.ready:
            if (chunks, size) == (len(self.digests), self.bytes_total) and (sha256 is None or sha256 == self.sha256):
                self.touch()

                return                                                      # the same completion again: nothing changes

            raise RecordingError("recording_complete", "The recording was already completed with a different content. Discard it to record again.")

        if chunks != len(self.digests):
            raise RecordingError("chunk_count_mismatch", f"The browser sent {chunks} chunk(s) but the server holds {len(self.digests)}. Upload the recording again from chunk 1.")

        if size != len(self.audio):
            raise RecordingError("size_mismatch", f"The browser sent {size} bytes but the server holds {len(self.audio)}. Upload the recording again from chunk 1.")

        digest = self.fingerprint.hexdigest()

        if sha256 is not None and sha256 != digest:
            raise RecordingError("integrity_mismatch", "The audio the server holds is not the audio the browser sent (the checksums differ). Upload the recording again from chunk 1.")

        if len(self.audio) % BYTES_PER_SAMPLE:
            raise RecordingError("bad_format", "The recording is not 16-bit audio (an odd number of bytes).")

        if self.duration_ms < MIN_RECORDING_MS:
            raise RecordingError("recording_too_short", "The recording is shorter than one second.")

        samples = array("h")
        samples.frombytes(bytes(self.audio))

        if sys.byteorder == "big":
            samples.byteswap()

        peak = max(max(samples), -min(samples)) if len(samples) else 0

        if peak < SILENCE_PEAK:
            raise RecordingError("recording_silent", "The recording holds no signal (it is digital silence). Check the microphone and record again.")

        self.sha256, self.peak, self.ready = digest, peak, True
        self.touch()

    def pcm(self) -> bytes:
        if not self.audio_held:
            raise RecordingError("audio_released", "The audio of this recording is no longer held.")

        return bytes(self.audio)

    def release_audio(self) -> None:
        """Drop the audio (what was transcribed is stored elsewhere). The facts about the recording stay."""

        self.audio = bytearray()
        self.audio_held = False
