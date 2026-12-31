"""SpeechToTextBridge (M4, work packages 1 and 2): consented audio of each track -> the Clinical Notes component's speech-to-text port.

The component is reused as it is, read-only: ``SpeechToTextPort`` / ``StreamConfig`` / ``AudioChunk`` / ``SttResult`` / ``SttFailure`` /
``SttUnavailable`` (``medscribe.ports.speech_to_text``) and, in M4, ``LocalSpeechToText`` with the component's ``EnergySpeechSegmenter`` and a
scripted transcriber (``deployment="simulated"``). Nothing here changes how the component recognises anything.

Rules this bridge keeps:

* CONSENT FIRST. A frame is taken only while the ConsentGate is capturing and accepts the frame's time; the epoch it is filed under is the gate's
  epoch at that moment. There is one recognition stream per track and epoch (a stream may be rotated inside the epoch, see below); a new epoch
  (re-consent after a stop) always opens new streams.
* A STOP ENDS EVERYTHING AT ONCE. The bridge listens to the gate. At a stop (withdrawal, consent unavailable, doctor stop) it marks every track
  dead, overwrites and drops every queued chunk, cancels every worker, aborts every stream and asks the adapter to forget what it kept for those
  streams (``LocalSpeechToText.forget``: the adapter keeps recognised text of a stream in a cache until told to forget it). A result that comes
  back from a stream after the stop is thrown away, never delivered. The listener runs under the gate's lock and never calls back into the gate.
* BOUNDED. Each track has a queue of at most ``max_queue_ms`` of audio. When it is full the newest chunk is dropped and counted (that audio becomes
  a gap in the stream's time map); nothing ever waits on a full queue.
* NO TEXT HERE. The bridge never reads, logs or keeps the text of a result. It checks only the shape and the times of a result, maps the times to
  the session timeline and hands the result on (``poc.utterances`` checks the content). Logs carry codes, counts and times only (``safe_log``).
* A FAILURE IS A GAP, NOT A RETRY (P4). When a stream fails (``SttFailure``, ``SttUnavailable``, a timeout, anything else), the stream is aborted
  and forgotten, its queued audio is dropped, and a gap is recorded with the session times of the audio that will never be recognised. Later
  audio of the same track opens a fresh stream, at most ``max_failures`` times per epoch; after that the track is down until the next epoch.

Why streams rotate. ``LocalSpeechToText`` withholds every result until ``finish`` (a speaker group is only known once the whole recording has been
heard) and keeps the stream's audio in memory until then. A stream kept open for the whole epoch would therefore deliver nothing until the
epoch ended, and a withdrawal (which must ABORT, never finish) would throw away everything said in it. So a stream is finished and a new one
opened at a pause once it holds ``rotate_after_ms`` of audio, and at the latest at ``rotate_max_ms``. A pause here is at least
``ROTATE_QUIET_MS`` of frames that the component's own speech finder would also judge quiet (``VoicingMeter`` mirrors its rule, and a unit test
checks the two agree), so a rotation never cuts a stretch of speech the component would have kept whole. What a withdrawal can lose is the
audio of the open stream (plus what the commit path holds), never more.

The component's speech finder takes its noise floor from the first frame of a stream, so a stream that began with speech would not hear it. At
a pause rotation the last ``LEAD_IN_MS`` of the finished stream (quiet by construction: the pause is longer) are therefore sent again as the
start of the next stream, mapped to their own session times. That is the only audio ever sent twice, and only quiet audio; it is held for
at most one chunk's time and overwritten at a stop like any queued chunk. A FORCED rotation (no pause within ``rotate_max_ms``) carries
nothing: speech right after it may not be found until the next pause. It is counted, recorded as an event, and a known M4 limitation.

Time mapping (WP2). A result's times are positions in the audio given to ITS stream. ``TimeMap`` keeps, per stream, runs of contiguous audio:
(position in the stream, session time, length). Audio continues a run when it arrives within ``tolerance_ms`` of where the run ends; audio that
arrives later than that (frames lost, a queue overflow) starts a new run, so the gap is not squeezed out of the session timeline. The frames'
session times are the intake's arrival stamps (the SDK gives no server time per frame: an M5 item), so the map is exact to the byte against
those stamps and within ``tolerance_ms`` of them in the worst case.
"""

from __future__ import annotations

import asyncio
import bisect
import math
import re
import secrets
import threading
from array import array
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Deque, Dict, List, Optional, Tuple

from .consent_gate import InMemoryConsentGate, StopNotice
from .contracts import SourceRef
from .safe_log import get_logger, log_event


from medscribe.adapters import energy_segmenter as _seg  # noqa: E402  (read-only: the speech finder's frame and voicing floor)
from medscribe.domain.enums import ArabicDialect, Language  # noqa: E402
from medscribe.ports.speech_to_text import (  # noqa: E402  (read-only reuse)
    MAX_AUDIO_CHUNK_BYTES,
    MAX_CALL_TIMEOUT_SECONDS,
    AudioChunk,
    SttFailure,
    SttResult,
    StreamConfig,
    SttUnavailable,
    capabilities_of,
)

SAMPLE_RATE_HZ = 16_000
BYTES_PER_MS = SAMPLE_RATE_HZ * 2 // 1000          # 16 kHz mono signed 16-bit
CHUNK_MS = 100                                     # frames are gathered into chunks of this length before they are sent
MAX_FRAME_BYTES = 1_000 * BYTES_PER_MS             # one frame offered by the intake: at most a second
MAX_QUEUE_MS = 5_000                               # per track: audio waiting for its stream (provisional)
TOLERANCE_MS = 40                                  # audio arriving within this of where the run ends continues the run
MAX_RUNS = 1_024                                   # runs in one stream's time map; more and the stream is rotated
ROTATE_AFTER_MS = 15_000                           # a stream holding this much audio is finished at the next pause (provisional)
ROTATE_MAX_MS = 45_000                             # ... and at the latest here, pause or not
ROTATE_QUIET_MS = _seg.END_QUIET_MS + _seg.FRAME_MS   # quiet this long ends any stretch in the component's speech finder
RESULT_END_SLACK_MS = _seg.TAIL_MS + _seg.FRAME_MS  # a stretch's reported end may run this far past the audio (the finder's tail)
LEAD_MS, TAIL_MS = _seg.LEAD_MS, _seg.TAIL_MS       # the finder's lead and tail around a stretch (for the tests and the report)
LEAD_IN_MS = 3 * _seg.FRAME_MS                     # quiet room audio carried into the next stream at a pause rotation (see below)
MAX_FAILURES = 3                                   # failed streams per track and epoch before the track is down for the epoch
MAX_TRACKS = 16                                    # tracks (live or finished and still remembered) per epoch (WP5); more are refused and counted
FINISH_TIMEOUT_S = 30.0                            # finish_track: the longest wait for one track's queued audio and open stream (WP5)
DEFAULT_CALL_TIMEOUT_S = 30.0
ALLOWED_DEPLOYMENTS = frozenset({"simulated", "local"})   # default: nothing that sends audio anywhere. "external" only when the deployment opts in (allow_external)

_log = get_logger("medscribe_livekit.stt_bridge")
_CODE = re.compile(r"^[a-z0-9_]{1,40}$")


def _code(raw: object) -> str:
    """A failure code as recorded: a short word, or ``stt_failure`` when an adapter put anything else (possibly text) there."""
    return raw if isinstance(raw, str) and _CODE.fullmatch(raw) else "stt_failure"


class BridgeRefused(Exception):
    """The bridge will not use this adapter (its deployment or its language support). Raised before any audio is taken."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------------------------------------------------------- WP2: time mapping
class TimeMap:
    """Position in one stream's audio (ms) -> session time (ms). Runs of contiguous audio; a late arrival starts a new run."""

    def __init__(self, tolerance_ms: int = TOLERANCE_MS) -> None:
        self._tol = tolerance_ms
        self._stream: List[int] = []      # start of each run in the stream
        self._session: List[int] = []     # its session time
        self._length: List[int] = []      # its length
        self.length_ms = 0                # audio given to the stream so far

    @property
    def runs(self) -> int:
        return len(self._stream)

    def append(self, session_ms: int, length_ms: int) -> None:
        if length_ms <= 0:
            return
        if self._stream:
            expected = self._session[-1] + self._length[-1]
            if session_ms <= expected + self._tol:          # on time, or early (a burst): the same run
                self._length[-1] += length_ms
                self.length_ms += length_ms
                return
        self._stream.append(self.length_ms)
        self._session.append(session_ms)
        self._length.append(length_ms)
        self.length_ms += length_ms

    def to_session(self, stream_ms: int, *, end: bool = False) -> int:
        """A start maps into the run that holds it; an END that falls exactly on the start of a run belongs to the run before it (so a result
        that ends where a gap begins does not end after the gap)."""
        if not self._stream:
            raise ValueError("no audio in this stream")
        x = min(max(stream_ms, 0), self.length_ms)
        i = (bisect.bisect_left(self._stream, x) if end else bisect.bisect_right(self._stream, x)) - 1
        i = max(i, 0)
        return self._session[i] + (x - self._stream[i])

    def covered(self) -> List[Tuple[int, int]]:
        """Session ranges for which this stream received audio."""
        return [(s, s + n) for s, n in zip(self._session, self._length)]


# ---------------------------------------------------------------------------------------------------------------- the component's voicing rule
class VoicingMeter:
    """Which 30 ms frames of a stream's audio are voiced, by the same rule as the component's ``EnergySpeechSegmenter`` (its frame size, its
    absolute floor ``MIN_RMS``, its ``FLOOR_RATIO`` over a noise floor that falls quickly and rises slowly), started fresh for every stream
    exactly as the component starts a fresh segmenter for every stream. It keeps one flag per frame: no audio, no level."""

    FRAME_BYTES = _seg.FRAME_SAMPLES * 2

    def __init__(self) -> None:
        self._carry = b""
        self._floor: Optional[float] = None
        self.flags = bytearray()          # 1 = voiced, per frame from the start of the stream
        self.trailing_quiet_ms = 0

    def _voiced(self, rms: float) -> bool:
        if self._floor is None:
            self._floor = rms
        elif rms < self._floor:
            self._floor = 0.5 * self._floor + 0.5 * rms
        else:
            self._floor += (rms - self._floor) * 0.002
        return rms > max(_seg.MIN_RMS, _seg.FLOOR_RATIO * max(self._floor, 5.0))

    def accept(self, pcm: bytes) -> None:
        data = self._carry + pcm
        whole = len(data) // self.FRAME_BYTES * self.FRAME_BYTES
        self._carry = data[whole:]
        samples = array("h")
        samples.frombytes(data[:whole])
        n = _seg.FRAME_SAMPLES
        for offset in range(0, len(samples), n):
            frame = samples[offset:offset + n]
            voiced = self._voiced(math.sqrt(sum(x * x for x in frame) / n))
            self.flags.append(1 if voiced else 0)
            self.trailing_quiet_ms = 0 if voiced else self.trailing_quiet_ms + _seg.FRAME_MS

    def voiced_ms(self, start_ms: int, end_ms: int) -> int:
        f = _seg.FRAME_MS
        first, last = max(start_ms // f, 0), min(-(-end_ms // f), len(self.flags))
        return sum(self.flags[first:last]) * f

    def voiced_spans(self) -> List[Tuple[int, int]]:
        """Runs of voiced frames, in stream ms."""
        out: List[Tuple[int, int]] = []
        f = _seg.FRAME_MS
        start: Optional[int] = None
        for i, flag in enumerate(self.flags):
            if flag and start is None:
                start = i
            elif not flag and start is not None:
                out.append((start * f, i * f))
                start = None
        if start is not None:
            out.append((start * f, len(self.flags) * f))
        return out


# ---------------------------------------------------------------------------------------------------------------- what is handed on
@dataclass(frozen=True)
class MappedResult:
    result: SttResult                 # the adapter's result as it came (its text is hidden from repr by the component)
    stream_start_ms: int
    stream_end_ms: int
    start_ms: int                     # session timeline
    end_ms: int
    voiced_ms: int                    # voiced frames inside it, by the component's rule


@dataclass(frozen=True)
class ResultBatch:
    source: SourceRef
    epoch: int
    stream_no: int                    # per track and epoch: 1, 2, ... (rotation)
    items: Tuple[MappedResult, ...]


@dataclass(frozen=True)
class SttGap:
    """Audio of a track that will never be recognised (P4), on the session timeline. Codes only."""

    epoch: int
    start_ms: int
    end_ms: int
    code: str


@dataclass
class BridgeCounts:
    frames_offered: int = 0
    frames_refused_consent: int = 0
    frames_refused_shape: int = 0
    frames_refused_down: int = 0
    chunks_queued: int = 0
    chunks_dropped_full: int = 0
    chunks_sent: int = 0
    chunks_purged: int = 0
    streams_opened: int = 0
    streams_finished: int = 0
    streams_aborted: int = 0
    streams_failed: int = 0
    rotations_pause: int = 0
    rotations_forced: int = 0
    results_delivered: int = 0
    results_partial_ignored: int = 0
    results_rejected: int = 0
    results_discarded_after_stop: int = 0
    forget_calls: int = 0
    abort_errors: int = 0
    sink_errors: int = 0
    frames_refused_tracks: int = 0                      # WP5: a new track was refused because max_tracks were already held
    tracks_finished: int = 0                            # WP5: finish_track completed cleanly
    tracks_finish_failed: int = 0                       # WP5: finish_track could not complete (timeout, failure, stop): closed, never kept open
    tracks_reaped: int = 0                              # WP5: a finished track forgotten after its audio history aged out
    peak_queue_ms: int = 0
    events: List[dict] = field(default_factory=list)      # codes, counts and times only


@dataclass
class _Chunk:
    session_ms: int
    pcm: bytearray

    @property
    def ms(self) -> int:
        return len(self.pcm) // BYTES_PER_MS


def _wipe(buf: bytearray) -> None:
    buf[:] = b"\x00" * len(buf)


class _Track:
    def __init__(self, src: SourceRef, epoch: int) -> None:
        self.src, self.epoch = src, epoch
        self.queue: Deque[_Chunk] = deque()
        self.queued_ms = 0
        self.building: Optional[_Chunk] = None
        self.wake: Optional[asyncio.Event] = None
        self.task: Optional[asyncio.Task] = None
        self.stream = None
        self.stream_ref: Optional[str] = None
        self.stream_no = 0
        self.seq = 0
        self.timemap = TimeMap()
        self.meter = VoicingMeter()
        self.failures = 0
        self.down = False
        self.dead = False
        self.drain = False
        self.drained: Optional[asyncio.Event] = None
        self.inflight: Optional[Tuple[int, int]] = None     # session (start, end) of the chunk being sent
        self.busy = False                                   # the worker holds a chunk or is finishing a stream
        self.lead_in: Optional[_Chunk] = None               # quiet audio for the start of the next stream (pause rotation only)
        self.activity: List[Tuple[int, int, int]] = []    # session (start, end, voiced flag 0/1) of each 30 ms frame group sent, for overlap
        self.finished = False                               # WP5: finish_track completed; cleared by the next frame of this track
        self.finished_from_ms = 0                           # WP5: session time from which a finished track is KNOWN to have sent nothing
        self.last_end_ms = 0                                # WP5: end of the newest frame offered on this track


Sink = Callable[[ResultBatch], None]


class SpeechToTextBridge:
    def __init__(self, *, port: object, gate: InMemoryConsentGate, session_ref: str, sink: Sink, language: Language = Language.EN,
                 dialect_hint: Optional[ArabicDialect] = None, max_queue_ms: int = MAX_QUEUE_MS, tolerance_ms: int = TOLERANCE_MS,
                 rotate_after_ms: int = ROTATE_AFTER_MS, rotate_max_ms: int = ROTATE_MAX_MS, max_failures: int = MAX_FAILURES,
                 call_timeout_s: Optional[float] = None, activity_history_ms: int = 120_000, max_tracks: int = MAX_TRACKS,
                 allow_external: bool = False) -> None:
        deployment = getattr(port, "deployment", None)
        # ``allow_external`` (MedMind integration): the deployment explicitly allows an EXTERNAL provider (audio leaves this computer). It is never the
        # default, it applies to the ``external`` kind only, and the provider's own privacy gate (``closed_because``) must still be open.
        if deployment not in ALLOWED_DEPLOYMENTS and not (allow_external and deployment == "external"):
            raise BridgeRefused("deployment_not_allowed")          # M4: only on this computer or simulated; nothing is sent anywhere
        caps = capabilities_of(port)
        if caps is not None and language.value not in caps.languages:
            raise BridgeRefused("language_not_supported")
        if not (CHUNK_MS <= max_queue_ms and 0 < tolerance_ms < CHUNK_MS and 0 < rotate_after_ms <= rotate_max_ms):
            raise ValueError("bridge settings out of range")
        self.port, self.gate, self.session_ref, self.sink = port, gate, session_ref, sink
        self.deployment: str = deployment
        self.language, self.dialect_hint = language, dialect_hint
        self.max_queue_ms, self.tolerance_ms = max_queue_ms, tolerance_ms
        self.rotate_after_ms, self.rotate_max_ms, self.max_failures = rotate_after_ms, rotate_max_ms, max_failures
        declared = caps.call_timeout_seconds if caps is not None else None
        self.call_timeout_s = min(call_timeout_s or declared or DEFAULT_CALL_TIMEOUT_S, MAX_CALL_TIMEOUT_SECONDS)
        self.activity_history_ms = activity_history_ms
        if not 1 <= max_tracks <= 64:
            raise ValueError("bridge settings out of range")
        self.max_tracks = max_tracks
        self._latest_ms = 0                # WP5: end of the newest frame taken on any track of this epoch (a finished track is silent up to here)
        self.counts = BridgeCounts()
        self.gaps: List[SttGap] = []
        self._lock = threading.Lock()
        self._tracks: Dict[SourceRef, _Track] = {}
        self._min_epoch = 0                # set at every stop: an offer or a result of an earlier epoch is refused
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._teardowns: set = set()
        gate.on_stop(self._on_stop)

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()

    async def drain(self, timeout_s: float = 60.0) -> None:
        """The normal end of capture (before the doctor's stop): every queued chunk is sent and every open stream is FINISHED, so what was said
        is delivered. A stop is different: it aborts."""
        with self._lock:
            tracks = [t for t in self._tracks.values() if not t.dead]
            for t in tracks:
                self._seal(t)
                t.drain = True
                if t.drained is not None:
                    t.drained.clear()
                self._wake(t)
        waits = [t.drained.wait() for t in tracks if t.drained is not None]
        if waits:
            await asyncio.wait_for(asyncio.gather(*waits), timeout=timeout_s)

    async def close(self) -> None:
        """Shutdown: everything is dropped and aborted, as at a stop."""
        with self._lock:
            retiring = self._retire_all_locked()
        await self._teardown(retiring)
        await self.wait_idle()

    def is_idle(self) -> bool:
        """No queued chunk, no worker holding one, no teardown running (a chunk still being gathered does not count)."""
        with self._lock:
            return not self._teardowns and all(not t.queue and not t.busy and not (t.wake is not None and t.wake.is_set())
                                               for t in self._tracks.values())

    async def wait_idle(self) -> None:
        """Wait until no teardown is running. Only jobs that are NOT finished are awaited: a finished job leaves the set through its own done-callback,
        which needs one pass of the event loop. (Python 3.12 completes ``gather`` of finished jobs at once and awaiting that does not yield, so the
        earlier ``while self._teardowns: await gather(...)`` spun forever, starving the loop, whenever a job had finished but its callback had not run.)"""
        while True:
            jobs = [j for j in self._teardowns if not j.done()]
            if not jobs:
                return
            await asyncio.gather(*jobs, return_exceptions=True)

    # ------------------------------------------------------------------ audio in (from the intake's consumer)
    def offer(self, src: SourceRef, session_ms: int, pcm: bytes) -> bool:
        """One frame of 16 kHz mono 16-bit audio of ``src``, stamped on the session clock. Never blocks. False when it was not taken."""
        snap = self.gate.snapshot(self.session_ref)            # the gate is asked BEFORE this bridge's lock is taken (lock order)
        consented = snap.state == "capturing" and self.gate.accepts_frame(session_ms)
        if self._loop is None:
            raise RuntimeError("start() the bridge on its event loop first")
        with self._lock:
            self.counts.frames_offered += 1
            if not consented:
                self.counts.frames_refused_consent += 1
                return False
            if not isinstance(pcm, (bytes, bytearray)) or not 0 < len(pcm) <= MAX_FRAME_BYTES or len(pcm) % 2:
                self.counts.frames_refused_shape += 1
                return False
            if snap.epoch < self._min_epoch:                   # a stop happened since the gate was asked
                self.counts.frames_refused_consent += 1
                return False
            t = self._tracks.get(src)
            if t is not None and t.epoch != snap.epoch:        # cannot happen while the stop listener works; never mix epochs anyway
                self._retire_locked(t)
                self._schedule_teardown([t])
                t = None
            if t is None:
                if len(self._tracks) >= self.max_tracks and not self._reap_locked(session_ms):
                    self.counts.frames_refused_tracks += 1             # bounded: a full table is refused and counted, never grown
                    return False
                t = _Track(src, snap.epoch)
                self._tracks[src] = t
                self._spawn_worker(t)
            if t.down:
                self.counts.frames_refused_down += 1
                return False
            t.finished = False                                 # a frame after finish_track: the track is live again
            t.last_end_ms = max(t.last_end_ms, session_ms + len(pcm) // BYTES_PER_MS)
            self._latest_ms = max(self._latest_ms, t.last_end_ms)
            b = t.building
            if b is not None and session_ms > b.session_ms + b.ms + self.tolerance_ms:
                self._seal(t)                                  # audio is missing between them: a chunk never spans a gap
                b = None
            if b is None:
                t.building = _Chunk(session_ms, bytearray(pcm))
            else:
                b.pcm.extend(pcm)
            if t.building is not None and t.building.ms >= CHUNK_MS:
                self._seal(t)
            return True

    def _seal(self, t: _Track) -> None:
        """(lock held) The chunk being gathered goes to the queue, or is dropped when the queue is full."""
        c, t.building = t.building, None
        if c is None or not c.pcm:
            return
        if t.queued_ms + c.ms > self.max_queue_ms:
            _wipe(c.pcm)
            self.counts.chunks_dropped_full += 1
            return
        t.queue.append(c)
        t.queued_ms += c.ms
        self.counts.chunks_queued += 1
        self.counts.peak_queue_ms = max(self.counts.peak_queue_ms, t.queued_ms)
        self._wake(t)

    def _reap_locked(self, now_ms: int) -> bool:
        """(lock held) Forget finished tracks whose audio history is older than ``activity_history_ms``; True when at least one slot was freed.
        A finished track that is still inside the history stays: the other tracks' overlap check may still need its activity."""
        gone = [t for t in self._tracks.values() if t.finished and not t.dead and t.last_end_ms < now_ms - self.activity_history_ms]
        for t in gone:
            self._retire_locked(t)
            self.counts.tracks_reaped += 1
        if gone:
            self._schedule_teardown(gone)
        return bool(gone)

    def open_streams(self, epoch: int) -> int:
        """Tracks of ``epoch`` that still hold audio not yet finished (a stream open, a chunk gathered or queued). A number only."""
        with self._lock:
            return sum(1 for t in self._tracks.values()
                       if t.epoch == epoch and not t.dead and (t.stream is not None or t.building is not None or bool(t.queue) or t.busy))

    async def finish_track(self, src: SourceRef, *, timeout_s: float = FINISH_TIMEOUT_S) -> bool:
        """WP5: the graceful end of ONE track (its participant left, or its track ended) while consent continues. Everything gathered or queued is
        sent, the open stream is FINISHED (its results are delivered to the sink), and the track is remembered as finished: its recorded activity
        stays for the other tracks' overlap check and it is known to be silent from now on, until a new frame of the same track arrives.

        True only when all of that completed cleanly. Idempotent: a track already finished is True again; an unknown or dead one is False. Not
        graceful when a stop is in progress (the stop aborts everything; nothing is finished after it). FAIL CLOSED: when it cannot complete
        (timeout, a stream failure) the stream is aborted and forgotten, what was queued is dropped and recorded as a gap, and False is returned."""
        snap = self.gate.snapshot(self.session_ref)             # the gate is asked BEFORE this bridge's lock is taken (lock order)
        with self._lock:
            t = self._tracks.get(src)
            if t is None or t.dead:
                return False
            if t.finished and not t.queue and t.building is None and t.stream is None:
                return True
            if snap.state != "capturing" or t.epoch != snap.epoch or t.epoch < self._min_epoch:
                return False
            failures_before, end_before = t.failures, t.last_end_ms
        for _ in range(50):                                     # the worker is started on the loop: let it be there
            with self._lock:
                if t.dead:
                    return False
                if t.drained is not None:
                    break
            await asyncio.sleep(0)
        with self._lock:
            if t.dead or t.drained is None:
                return False
            self._seal(t)
            t.drain = True
            t.drained.clear()
            self._wake(t)
            drained = t.drained
        try:
            await asyncio.wait_for(drained.wait(), timeout=timeout_s)
            timed_out = False
        except asyncio.TimeoutError:
            timed_out = True
        with self._lock:
            ok = not timed_out and not t.dead and t.failures == failures_before and not t.down
            if ok:
                if t.last_end_ms == end_before:                 # no frame came meanwhile: the track is finished and silent from here
                    t.finished = True
                    t.finished_from_ms = max(self._latest_ms, t.last_end_ms)
                self.counts.tracks_finished += 1
            elif not t.dead:                                    # a stop is a consent decision, not a failure of the finish
                self.counts.tracks_finish_failed += 1
            dead = t.dead
        if timed_out and not dead:
            await self._close_failed(t)
        log_event(_log, "stt_track_finished", epoch=t.epoch, status="finished" if ok else "failed")
        return ok

    async def _close_failed(self, t: _Track) -> None:
        """Fail closed after a finish that did not complete: the worker is stopped, the stream aborted and forgotten, the queued audio wiped and
        its session times recorded as a gap. The track stays usable for new audio (a new worker), within ``max_failures``."""
        task = t.task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001 - cancelled
                pass
        with self._lock:
            if t.dead:
                return
            t.task, t.busy, t.drain = None, False, False
            if t.building is not None:                          # gathered but not queued: dropped like the rest
                _wipe(t.building.pcm)
                t.building = None
        await self._fail(t, "finish_timeout")
        with self._lock:
            if not t.dead:
                self._spawn_worker(t)

    def _wake(self, t: _Track) -> None:
        if t.wake is None or self._loop is None:
            return
        if self._on_loop():
            t.wake.set()
        else:
            self._loop.call_soon_threadsafe(t.wake.set)

    def _on_loop(self) -> bool:
        try:
            return asyncio.get_running_loop() is self._loop
        except RuntimeError:
            return False

    def _spawn_worker(self, t: _Track) -> None:
        def spawn() -> None:
            if t.dead:
                return
            t.wake, t.drained = asyncio.Event(), asyncio.Event()
            if t.queue or t.drain:
                t.wake.set()
            t.task = asyncio.ensure_future(self._worker(t))
        if self._on_loop():
            spawn()
        else:
            assert self._loop is not None
            self._loop.call_soon_threadsafe(spawn)

    # ------------------------------------------------------------------ the worker: one per track and epoch
    async def _worker(self, t: _Track) -> None:
        assert t.wake is not None and t.drained is not None
        while not t.dead:
            await t.wake.wait()
            t.wake.clear()
            while True:
                with self._lock:
                    if t.dead:
                        return
                    if not t.queue:
                        if not t.drain:
                            break
                        t.drain = False
                        draining = True
                        chunk = None
                    else:
                        chunk = t.queue.popleft()
                        t.queued_ms -= chunk.ms
                        draining = False
                    t.busy = True
                try:
                    if draining:
                        if t.stream is not None:
                            await self._guarded(t, self._finish(t, "drain"))
                        t.drained.set()
                        break
                    assert chunk is not None
                    try:
                        await self._guarded(t, self._feed(t, chunk))
                    finally:
                        _wipe(chunk.pcm)
                finally:
                    t.busy = False

    async def _guarded(self, t: _Track, coro) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except SttFailure as error:
            await self._fail(t, _code(getattr(error, "code", None)))
        except SttUnavailable:
            await self._fail(t, "stt_unavailable")
        except asyncio.TimeoutError:
            await self._fail(t, "bridge_timeout")
        except Exception:  # noqa: BLE001 - an adapter's own message may hold text: only a code leaves
            await self._fail(t, "bridge_error")

    async def _call(self, coro):
        return await asyncio.wait_for(coro, timeout=self.call_timeout_s)

    async def _open(self, t: _Track) -> None:
        ref = "s" + secrets.token_hex(8)                   # opaque and per stream: never the session, a grant or a person
        config = StreamConfig(session_ref=ref, language=self.language, dialect_hint=self.dialect_hint, diarization=False,
                              sample_rate_hz=SAMPLE_RATE_HZ, encoding="pcm_s16le")
        t.stream_ref = ref                                 # set before the call: a failure while opening still forgets it
        t.stream = await self._call(self.port.open_stream(config))
        t.stream_no += 1
        t.seq = 0
        t.timemap, t.meter = TimeMap(self.tolerance_ms), VoicingMeter()
        self.counts.streams_opened += 1
        log_event(_log, "stt_stream_opened", epoch=t.epoch, count=t.stream_no)

    async def _feed(self, t: _Track, chunk: _Chunk) -> None:
        t.inflight = (chunk.session_ms, chunk.session_ms + chunk.ms)
        if t.stream is None:
            await self._open(t)
            lead_in, t.lead_in = t.lead_in, None
            if lead_in is not None:
                try:
                    await self._send(t, lead_in, record=False)
                finally:
                    _wipe(lead_in.pcm)
        await self._send(t, chunk, record=True)
        t.inflight = None
        self._deliver(t, await self._call(t.stream.poll()))
        reason = self._rotation(t)
        if reason is not None:
            if reason == "pause":
                keep = LEAD_IN_MS * BYTES_PER_MS
                if len(chunk.pcm) >= keep:
                    t.lead_in = _Chunk(chunk.session_ms + chunk.ms - LEAD_IN_MS, bytearray(chunk.pcm[-keep:]))
            await self._finish(t, reason)

    async def _send(self, t: _Track, chunk: _Chunk, *, record: bool) -> None:
        data = bytes(chunk.pcm)
        assert 0 < len(data) <= MAX_AUDIO_CHUNK_BYTES
        t.seq += 1
        await self._call(t.stream.send(AudioChunk(t.seq, data)))
        position = t.timemap.length_ms
        t.timemap.append(chunk.session_ms, chunk.ms)
        t.meter.accept(data)
        self.counts.chunks_sent += 1
        if record:                                         # a lead-in was already recorded for the overlap check with its own stream
            self._record_activity(t, position, chunk.ms)

    def _record_activity(self, t: _Track, position: int, ms: int) -> None:
        """Session times of this chunk, and whether it was voiced, for the overlap check of the other track's utterances. Timing only."""
        start = t.timemap.to_session(position)
        voiced = t.meter.voiced_ms(position, position + ms)
        with self._lock:
            t.activity.append((start, start + ms, voiced))
            horizon = start - self.activity_history_ms
            while t.activity and t.activity[0][1] < horizon:
                t.activity.pop(0)

    def _rotation(self, t: _Track) -> Optional[str]:
        held = t.timemap.length_ms
        if held >= self.rotate_after_ms and t.meter.trailing_quiet_ms >= ROTATE_QUIET_MS:
            self.counts.rotations_pause += 1
            return "pause"
        if held >= self.rotate_max_ms or t.timemap.runs >= MAX_RUNS:
            self.counts.rotations_forced += 1
            with self._lock:
                self.counts.events.append({"event": "forced_rotation", "epoch": t.epoch, "at_ms": t.timemap.covered()[-1][1]})
            return "forced"
        return None

    async def _finish(self, t: _Track, reason: str) -> None:
        stream, ref = t.stream, t.stream_ref
        results = await self._call(stream.finish())
        self._deliver(t, results)
        t.stream = None
        self.counts.streams_finished += 1
        self._forget(ref)
        t.stream_ref = None
        log_event(_log, "stt_stream_finished", epoch=t.epoch, count=t.stream_no, reason=reason)

    def _forget(self, ref: Optional[str]) -> None:
        forget = getattr(self.port, "forget", None)
        if ref and callable(forget):
            forget(ref)
            self.counts.forget_calls += 1

    async def _fail(self, t: _Track, code: str) -> None:
        """P4: abort, forget, drop what is queued (never re-sent), record the gap; a later chunk opens a fresh stream."""
        stream, ref = t.stream, t.stream_ref
        t.stream, t.stream_ref = None, None
        if stream is not None:
            try:
                await self._call(stream.abort())
            except Exception:  # noqa: BLE001
                self.counts.abort_errors += 1
        self._forget(ref)
        with self._lock:
            spans = t.timemap.covered() + ([t.inflight] if t.inflight is not None else [])
            t.inflight = None
            start = min((a for a, _ in spans), default=None)
            end = max((b for _, b in spans), default=None)
            for c in t.queue:
                start = c.session_ms if start is None else min(start, c.session_ms)
                end = c.session_ms + c.ms if end is None else max(end, c.session_ms + c.ms)
                _wipe(c.pcm)
            self.counts.chunks_purged += len(t.queue)
            t.queue.clear()
            t.queued_ms = 0
            if t.lead_in is not None:
                _wipe(t.lead_in.pcm)
                t.lead_in = None
            t.timemap, t.meter = TimeMap(self.tolerance_ms), VoicingMeter()
            t.failures += 1
            t.down = t.failures >= self.max_failures
            self.counts.streams_failed += 1
            if start is not None and end is not None:
                self.gaps.append(SttGap(t.epoch, start, end, code))
            self.counts.events.append({"event": "stt_failed", "code": code, "epoch": t.epoch, "down": t.down})
        log_event(_log, "stt_stream_failed", epoch=t.epoch, code=code, count=t.failures, state="down" if t.down else "retry_new_audio")

    # ------------------------------------------------------------------ results out
    def _deliver(self, t: _Track, results) -> None:
        if not results:
            return
        items: List[MappedResult] = []
        length = t.timemap.length_ms
        for r in list(results):
            if not isinstance(r, SttResult):
                self.counts.results_rejected += 1
                continue
            if not r.is_final:
                self.counts.results_partial_ignored += 1          # a partial result is never stored or used
                continue
            if not (0 <= r.start_ms < r.end_ms) or r.start_ms >= length or r.end_ms > length + RESULT_END_SLACK_MS:
                self.counts.results_rejected += 1
                continue
            end = min(r.end_ms, length)
            items.append(MappedResult(r, r.start_ms, end, t.timemap.to_session(r.start_ms), t.timemap.to_session(end, end=True),
                                      t.meter.voiced_ms(r.start_ms, end)))
        if not items:
            return
        with self._lock:
            if t.dead or t.epoch < self._min_epoch:
                self.counts.results_discarded_after_stop += len(items)
                return
            batch = ResultBatch(t.src, t.epoch, t.stream_no, tuple(items))
            self.counts.results_delivered += len(items)
        try:
            self.sink(batch)                                       # outside the lock: the sink may ask the gate
        except Exception:  # noqa: BLE001 - its results are lost, never retried with other audio; recorded by code
            with self._lock:
                self.counts.sink_errors += 1
                self.counts.events.append({"event": "sink_failed", "epoch": t.epoch})

    # ------------------------------------------------------------------ what the overlap check needs (timing only)
    def activity(self, src: SourceRef, epoch: int) -> Optional[List[Tuple[int, int, int]]]:
        """(session start, end, voiced ms) of every chunk of ``src`` sent in ``epoch`` (recent history only), or None when the bridge has no
        such track."""
        with self._lock:
            t = self._tracks.get(src)
            if t is None or t.epoch != epoch or t.dead:
                return None
            acts = list(t.activity)
            if t.finished and self._latest_ms > t.finished_from_ms:
                # WP5: a finished track sends nothing more, so from its finish up to the newest audio of any track it was silent. The span
                # between its last audio and its finish stays uncovered (an unmeasured overlap, never a guess). A new frame of this track clears
                # ``finished`` under this lock, so a window can never be judged silent by a stale marker.
                acts.append((t.finished_from_ms, self._latest_ms, 0))
            return acts

    def tracks(self, epoch: int) -> List[SourceRef]:
        with self._lock:
            return [s for s, t in self._tracks.items() if t.epoch == epoch and not t.dead]

    # ------------------------------------------------------------------ a stop (gate listener: under the gate's lock, any thread)
    def _on_stop(self, notice: StopNotice) -> int:
        with self._lock:
            self._min_epoch = max(self._min_epoch, notice.new_epoch)
            self._latest_ms = 0
            before = self.counts.chunks_purged
            retiring = self._retire_all_locked()
            purged = self.counts.chunks_purged - before
            self.counts.events.append({"event": "bridge_stopped", "reason": notice.reason, "tracks": len(retiring), "dropped": purged})
        self._schedule_teardown(retiring)
        log_event(_log, "stt_bridge_stopped", reason=notice.reason, count=len(retiring), dropped=purged, new_epoch=notice.new_epoch)
        return purged

    def _retire_all_locked(self) -> List[_Track]:
        retiring = list(self._tracks.values())
        for t in retiring:
            self._retire_locked(t)
        self._tracks.clear()
        return retiring

    def _retire_locked(self, t: _Track) -> None:
        """(lock held) Dead at once: queued and gathered audio overwritten and dropped, worker cancelled. The stream is aborted afterwards."""
        t.dead = True
        n = len(t.queue) + (1 if t.building is not None else 0)
        for c in t.queue:
            _wipe(c.pcm)
        t.queue.clear()
        t.queued_ms = 0
        if t.building is not None:
            _wipe(t.building.pcm)
            t.building = None
        if t.lead_in is not None:
            _wipe(t.lead_in.pcm)
            t.lead_in = None
        t.activity = []
        self.counts.chunks_purged += n
        if self._tracks.get(t.src) is t:
            del self._tracks[t.src]
        task = t.task
        if task is not None:
            if self._on_loop():
                task.cancel()
            elif self._loop is not None:
                self._loop.call_soon_threadsafe(task.cancel)

    def _schedule_teardown(self, retiring: List[_Track]) -> None:
        if not retiring or self._loop is None:
            return

        def spawn() -> None:
            job = asyncio.ensure_future(self._teardown(retiring))
            self._teardowns.add(job)
            job.add_done_callback(self._teardowns.discard)
        if self._on_loop():
            spawn()
        else:
            self._loop.call_soon_threadsafe(spawn)

    async def _teardown(self, retiring: List[_Track]) -> None:
        for t in retiring:
            task = t.task
            if task is not None and not task.done():
                task.cancel()
            if task is not None:
                try:
                    await task
                except BaseException:  # noqa: BLE001 - cancelled, or already failed and recorded
                    pass
            stream, ref = t.stream, t.stream_ref
            t.stream, t.stream_ref = None, None
            if stream is not None:
                try:
                    await self._call(stream.abort())
                except Exception:  # noqa: BLE001
                    self.counts.abort_errors += 1
                self.counts.streams_aborted += 1
            self._forget(ref)
            t.timemap, t.meter = TimeMap(self.tolerance_ms), VoicingMeter()
            if t.drained is not None:
                t.drained.set()
