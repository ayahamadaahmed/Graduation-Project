"""Live wiring (M4, work package 5): LiveKit intake -> speech-to-text bridge + voice feature tap -> utterance assembler -> commit pipeline -> gate.

Until WP5 every stage existed and was tested on its own, but nothing connected the intake's frames to the bridge and the tap, nothing ran the
assembler's ``advance()`` or the pipeline's ``flush()``, and evidence work (measuring, ledger) would have run on the LiveKit event loop. This module
is that connection. It decides nothing about consent, ownership or attribution: every stage keeps asking the gate and the directory itself.

Data flow (the thread that runs each step is in brackets)::

    LiveKit AudioStream -> intake._consume          [event loop]  accepts_frame + directory.resolve (existing M3 checks)
        -> LiveFrameForwarder.on_frame               [event loop]  ONE stamp per frame, then the same (stamp, pcm) to BOTH consumers:
              -> bridge.offer   (bounded per-track queue; its workers run on the loop)
              -> tap.offer      (numbers only, bounded)
    bridge results -> ResultQueue.put (non-blocking)   [event loop]
    CommitWorker (ONE thread):  assembler.accept(batch)  (overlap check, evidence measuring, ledger)
                                assembler.advance()  and  pipeline.flush()  every ``interval_s``  -> gate.try_commit -> store

Timing. The Python SDK gives no server time per frame, so the intake stamps a frame with this process's session clock at ARRIVAL. Raw arrival
stamps jitter and arrive in bursts; the bridge accepts early arrivals as one run while the tap refuses time running backwards, so feeding both
from raw stamps makes them disagree. ``FrameStamper`` therefore gives each (track, epoch) ONE sample-count timeline, contiguous and monotone,
anchored at the first arrival:

* a frame that arrives more than ``resync_ms`` after the timeline's end starts a new anchor at its arrival (a real pause or a loop stall: both
  consumers see a gap, never squeezed-out time). The stamp never lags the arrival by more than ``resync_ms`` (< the gate's guard), so a frame is
  never stamped as earlier than it arrived by enough to slip under a withdrawal's cut;
* a stamp that runs AHEAD of the arrival (a burst after a stall) is safe: ``try_commit`` needs ``end <= W``, so such a line only waits for the next
  poll. Beyond ``max_lead_ms`` the frame is shed and counted (bounded lead), never stamped backwards.

Honest limit: cross-track alignment is as good as the arrival jitter at each track's anchor (tens of ms). The evidence measurer's lag search
(+-300 ms) covers that. Real RTP/NTP times remain a dependency (M5).

Transcript completeness. A healthcare transcript must never look complete when it is not. Every loss that is NOT a consent decision (frames shed or
refused, audio dropped from a full queue, a stream that failed, a result batch dropped, a finalisation that failed, a worker error) is counted
and the transcript is reported ``potentially_incomplete`` (``LivePipeline.completeness()``), with short reason codes and counts only. The mark is
sticky for the session. A consent stop is a decision, not a loss, and does not set it. Clinical Notes integration must treat
``requires_doctor_review`` as a reason to require a doctor's review.

Lock order is unchanged: gate -> {pipeline, bridge, assembler, tap, ledger, store}; the locks here (forwarder, queue, registry, recorder) are
leaves: none is held while another component, and above all the gate, is called. Nothing here logs a source, text, audio or a feature.
"""

from __future__ import annotations

import asyncio
import collections
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Deque, Dict, List, Optional, Tuple

from .consent_gate import InMemoryConsentGate, StopNotice
from .contracts import SourceRef
from .pipeline import CommitPipeline
from .safe_log import get_logger, log_event
from .stt_bridge import BYTES_PER_MS, ResultBatch, SpeechToTextBridge
from .utterances import UtteranceAssembler
from .voice_evidence import VoiceFeatureTap

SAMPLES_PER_MS = 16                       # 16 kHz mono
RESYNC_MS = 200                           # a frame later than this after the timeline's end starts a new anchor (a gap); < the gate's guard (500)
MAX_LEAD_MS = 1_000                       # a timeline running further ahead of the arrivals sheds frames
RESULT_QUEUE_MAX = 64                     # result batches waiting for the commit worker
MAX_PENDING = 256                         # the pipeline's pending lines above which new result batches are shed
MAX_FORWARDER_TRACKS = 32                 # sources the forwarder follows at once
WORKER_INTERVAL_S = 0.1                   # assembler.advance() and pipeline.flush() at least this often
RELEASE_RETENTION_MS = 120_000            # upper bound of how long a finished track's tap features may stay (= the tap's own history)
FINISH_TIMEOUT_S = 15.0

_log = get_logger("medscribe_livekit.live_wiring")
_CODE = re.compile(r"^[a-z0-9_]{1,40}$")


class LiveWiringRefused(Exception):
    """The live wiring will not be assembled from these parts. A short code only."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def percentile(sorted_values: List[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    k = min(len(sorted_values) - 1, max(0, int(round(q * (len(sorted_values) - 1)))))
    return sorted_values[k]


# ---------------------------------------------------------------------------------------------------------------- timing
@dataclass(frozen=True)
class Stamp:
    t_ms: int
    resynced: bool


class FrameStamper:
    """One sample-count timeline for one track in one epoch. Single-threaded by use (the LiveKit loop); the forwarder guards its dictionary."""

    def __init__(self, resync_ms: int = RESYNC_MS, max_lead_ms: int = MAX_LEAD_MS) -> None:
        if not (0 < resync_ms and resync_ms < max_lead_ms):
            raise ValueError("stamper settings out of range")
        self.resync_ms, self.max_lead_ms = resync_ms, max_lead_ms
        self._anchor: Optional[int] = None
        self._samples = 0

    def stamp(self, arrival_ms: int, n_samples: int) -> Optional[Stamp]:
        """The session time of the frame's first sample, or None when the frame is shed (the timeline leads the arrivals by too much)."""
        if n_samples <= 0:
            return None
        resynced = False
        if self._anchor is None:
            self._anchor, self._samples = arrival_ms, 0
        t = self._anchor + self._samples // SAMPLES_PER_MS
        if self._samples > 0 and arrival_ms - t > self.resync_ms:
            self._anchor, self._samples, t, resynced = arrival_ms, 0, arrival_ms, True
        elif t - arrival_ms > self.max_lead_ms:
            return None
        self._samples += n_samples
        return Stamp(t, resynced)


class LatencyRecorder:
    """Bounded record of how long a step took (nanoseconds only), for the performance budget tests and the health report."""

    def __init__(self, keep: int = 200_000) -> None:
        self._v: Deque[int] = collections.deque(maxlen=keep)
        self._lock = threading.Lock()
        self.total = 0

    def add(self, ns: int) -> None:
        with self._lock:
            self._v.append(ns)
            self.total += 1

    def stats_ms(self) -> Dict[str, float]:
        with self._lock:
            v = sorted(self._v)
        ms = [x / 1e6 for x in v]
        return {"n": float(self.total), "p50": percentile(ms, 0.50), "p99": percentile(ms, 0.99), "max": ms[-1] if ms else 0.0}


class LoopLagMonitor:
    """How long the event loop takes to run a callback it is asked to run: the direct measure of blocking. A small watcher THREAD asks the loop,
    every ``period_s``, to run a callback and measures from the request to the run with the high-resolution clock (one request outstanding at a
    time). It does not depend on the platform's timer granularity (about 15 ms on Windows with Python 3.11), which a sleeping probe would mistake
    for blocking. The thread only posts; it never touches wiring state. Numbers only."""

    def __init__(self, period_s: float = 0.01) -> None:
        self.period_s = period_s
        self._lags: List[float] = []                    # appended on the loop thread only
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._outstanding = False

    def start(self) -> None:
        if self._thread is None:
            self._loop = asyncio.get_running_loop()
            self._stop.clear()
            self._thread = threading.Thread(target=self._watch, name="loop-lag", daemon=True)
            self._thread.start()

    async def stop(self) -> None:
        thread, self._thread = self._thread, None
        if thread is not None:
            self._stop.set()
            await asyncio.get_running_loop().run_in_executor(None, thread.join, 2.0)

    def _watch(self) -> None:
        loop = self._loop
        while not self._stop.wait(self.period_s):
            if self._outstanding or loop is None:
                continue                                # the previous request has not run yet: the loop is still busy, one sample is enough
            self._outstanding = True
            try:
                loop.call_soon_threadsafe(self._beat, time.perf_counter())
            except RuntimeError:                        # the loop is closed
                return

    def _beat(self, t0: float) -> None:                 # runs ON the loop
        self._lags.append((time.perf_counter() - t0) * 1000.0)
        self._outstanding = False

    def stats_ms(self) -> Dict[str, float]:
        v = sorted(self._lags)
        return {"n": float(len(v)), "p50": percentile(v, 0.50), "p99": percentile(v, 0.99), "max": v[-1] if v else 0.0}


# ---------------------------------------------------------------------------------------------------------------- completeness
@dataclass(frozen=True)
class TranscriptCompleteness:
    """What Clinical Notes needs to know about the transcript's completeness. Codes and counts only; never text or audio."""

    status: str                                     # "complete" or "potentially_incomplete"
    reasons: Tuple[Tuple[str, int], ...] = ()       # (code, count) of every loss that was not a consent decision
    epochs: Tuple[int, ...] = ()                    # epochs in which a loss was recorded by this wiring
    evidence_degraded: bool = False                 # acoustic evidence was lost somewhere: speaker evidence stays unknown there
    evidence_reasons: Tuple[Tuple[str, int], ...] = ()

    @property
    def requires_doctor_review(self) -> bool:
        return self.status != "complete"

    def as_dict(self) -> dict:
        return {"status": self.status, "requires_doctor_review": self.requires_doctor_review, "reasons": dict(self.reasons),
                "epochs": list(self.epochs), "evidence_degraded": self.evidence_degraded, "evidence_reasons": dict(self.evidence_reasons)}


class CompletenessRecorder:
    """Thread-safe, sticky for the session (a stop does not clear it: it holds no content, only that something was lost)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._reasons: Dict[str, int] = {}
        self._evidence: Dict[str, int] = {}
        self._epochs: set = set()
        self._logged: set = set()

    def note(self, code: str, epoch: Optional[int] = None, count: int = 1) -> None:
        code = code if _CODE.fullmatch(code) else "unspecified_loss"
        with self._lock:
            self._reasons[code] = self._reasons.get(code, 0) + count
            if epoch is not None:
                self._epochs.add(epoch)
            first = (code, epoch) not in self._logged
            self._logged.add((code, epoch))
        if first:                                                   # once per code and epoch: the log is not a per-frame stream
            log_event(_log, "transcript_potentially_incomplete", reason=code, epoch=epoch, count=count)

    def note_evidence(self, code: str, epoch: Optional[int] = None, count: int = 1) -> None:
        code = code if _CODE.fullmatch(code) else "unspecified_evidence_loss"
        with self._lock:
            self._evidence[code] = self._evidence.get(code, 0) + count
            first = ("e:" + code, epoch) not in self._logged
            self._logged.add(("e:" + code, epoch))
        if first:
            log_event(_log, "voice_evidence_degraded", reason=code, epoch=epoch, count=count)

    def own(self) -> Tuple[Dict[str, int], Dict[str, int], set]:
        with self._lock:
            return dict(self._reasons), dict(self._evidence), set(self._epochs)


# ---------------------------------------------------------------------------------------------------------------- results out of the loop
@dataclass
class QueueCounts:
    enqueued: int = 0
    processed: int = 0
    dropped_full: int = 0
    refused_stale: int = 0
    purged: int = 0
    peak: int = 0


class ResultQueue:
    """Bounded, thread-safe hand-off of result batches from the event loop (producer) to the commit worker (consumer). ``put`` never blocks:
    when the queue is full the NEWEST batch is dropped and counted. A stop purges it and refuses batches of earlier epochs."""

    def __init__(self, maxlen: int = RESULT_QUEUE_MAX, on_drop: Optional[Callable[[str, int], None]] = None) -> None:
        if maxlen < 1:
            raise ValueError("queue size out of range")
        self.maxlen = maxlen
        self.counts = QueueCounts()
        self._q: Deque[ResultBatch] = collections.deque()
        self._cv = threading.Condition()
        self._min_epoch = 0
        self._closed = False
        self._in_flight = 0
        self._on_drop = on_drop

    def put(self, batch: ResultBatch) -> None:
        drop: Optional[str] = None
        with self._cv:
            if self._closed or batch.epoch < self._min_epoch:
                self.counts.refused_stale += 1
                return
            if len(self._q) >= self.maxlen:
                self.counts.dropped_full += 1
                drop = "result_batch_dropped_queue_full"
            else:
                self._q.append(batch)
                self.counts.enqueued += 1
                self.counts.peak = max(self.counts.peak, len(self._q))
                self._cv.notify()
        if drop is not None and self._on_drop is not None:
            self._on_drop(drop, batch.epoch)

    def get(self, timeout: float) -> Optional[ResultBatch]:
        with self._cv:
            if not self._q and not self._closed:
                self._cv.wait(timeout)
            while self._q:
                batch = self._q.popleft()
                if batch.epoch < self._min_epoch:                   # a stop came after it was queued
                    self.counts.refused_stale += 1
                    self.counts.processed += 1
                    continue
                self._in_flight += 1
                return batch
            return None

    def done(self) -> None:
        with self._cv:
            self._in_flight = max(0, self._in_flight - 1)
            self.counts.processed += 1

    def outstanding(self) -> int:
        """Batches queued or being processed right now."""
        with self._cv:
            return len(self._q) + self._in_flight

    def purge(self, min_epoch: int) -> int:
        with self._cv:
            self._min_epoch = max(self._min_epoch, min_epoch)
            n = len(self._q)
            self._q.clear()
            self.counts.purged += n
            self.counts.processed += n
            return n

    def close(self) -> int:
        with self._cv:
            self._closed = True
            n = len(self._q)
            self._q.clear()
            self.counts.purged += n
            self.counts.processed += n
            self._cv.notify_all()
            return n


# ---------------------------------------------------------------------------------------------------------------- the commit worker
@dataclass
class WorkerCounts:
    cycles: int = 0
    advance_calls: int = 0
    flush_calls: int = 0
    submitted: int = 0
    committed: int = 0
    batches: int = 0
    batches_shed_pending: int = 0
    errors: int = 0
    last_error_type: str = ""                    # the CLASS name of the last exception only (never its message: that could quote text)
    last_cycle: float = 0.0                      # time.monotonic() of the last cycle


class CommitWorker:
    """ONE thread does all the expensive and blocking work: assembling results (overlap check, evidence measuring), advancing waiting candidates
    and flushing the pipeline. The event loop only ever calls ``ResultQueue.put``. Every step is guarded: an error is counted and recorded as
    possible loss, and the worker goes on."""

    def __init__(self, *, results: ResultQueue, assembler: UtteranceAssembler, pipeline: CommitPipeline, recorder: CompletenessRecorder,
                 session_epoch: Callable[[], int], interval_s: float = WORKER_INTERVAL_S, max_pending: int = MAX_PENDING,
                 on_cycle: Optional[Callable[[], None]] = None) -> None:
        if not 0 < interval_s <= 5.0 or max_pending < 1:
            raise ValueError("worker settings out of range")
        self.results, self.assembler, self.pipeline, self.recorder = results, assembler, pipeline, recorder
        self.interval_s, self.max_pending, self._epoch, self._on_cycle = interval_s, max_pending, session_epoch, on_cycle
        self.counts = WorkerCounts()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last = 0.0

    # --- thread
    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="poc-commit-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> bool:
        """True when the thread has ended. Safe to call twice."""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout_s)
            return not thread.is_alive()
        return True

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                batch = self.results.get(self.interval_s)
                if batch is not None:
                    self._process(batch)
                if batch is None or time.monotonic() - self._last >= self.interval_s:
                    self.cycle()
            except Exception:  # noqa: BLE001 - the thread must outlive any one fault
                self.counts.errors += 1
                self.recorder.note("worker_error", self._epoch())

    # --- one step each (also called directly by the deterministic tests)
    def _process(self, batch: ResultBatch) -> None:
        try:
            if self.pipeline.pending_count() > self.max_pending:     # bounded: new results are shed while the commit side is far behind
                self.counts.batches_shed_pending += 1
                self.recorder.note("result_batch_shed_pending", batch.epoch, len(batch.items))
                return
            self.counts.batches += 1
            self.assembler.accept(batch)
        except Exception as exc:  # noqa: BLE001
            self.counts.errors += 1
            self.counts.last_error_type = type(exc).__name__
            self.recorder.note("worker_error", batch.epoch)
        finally:
            self.results.done()

    def cycle(self) -> None:
        self._last = time.monotonic()
        self.counts.cycles += 1
        self.counts.last_cycle = self._last
        try:
            self.counts.submitted += self.assembler.advance()
            self.counts.advance_calls += 1
        except Exception as exc:  # noqa: BLE001
            self.counts.errors += 1
            self.counts.last_error_type = type(exc).__name__
            self.recorder.note("worker_error", self._epoch())
        try:
            self.counts.committed += self.pipeline.flush()
            self.counts.flush_calls += 1
        except Exception as exc:  # noqa: BLE001 - the lines stay pending and are tried again; if they are lost at a stop, this mark says so
            self.counts.errors += 1
            self.counts.last_error_type = type(exc).__name__
            self.recorder.note("commit_error", self._epoch())
        if self._on_cycle is not None:
            try:
                self._on_cycle()
            except Exception:  # noqa: BLE001
                self.counts.errors += 1
                self.recorder.note_evidence("release_error", self._epoch())

    def step(self) -> None:
        """Deterministic stepping for tests: take every queued batch, then one cycle. No thread involved."""
        while True:
            batch = self.results.get(0.0)
            if batch is None:
                break
            self._process(batch)
        self.cycle()


# ---------------------------------------------------------------------------------------------------------------- frames in
@dataclass
class ForwardCounts:
    frames_in: int = 0
    frames_forwarded: int = 0
    frames_not_capturing: int = 0
    frames_bad_shape: int = 0
    frames_stale_epoch: int = 0
    frames_shed_lead: int = 0
    frames_refused_finalizing: int = 0
    frames_refused_table: int = 0
    frames_bridge_refused: int = 0
    frames_tap_refused: int = 0
    resyncs: int = 0
    tracks_ended: int = 0
    stops: int = 0


class _TrackState:
    __slots__ = ("epoch", "stamper", "finalizing")

    def __init__(self, epoch: int) -> None:
        self.epoch = epoch
        self.stamper = FrameStamper()
        self.finalizing = False


class LiveFrameForwarder:
    """The intake's frame sink. Per frame: validate the shape, ask the gate (BEFORE its own lock), stamp once, then hand the SAME (stamp, pcm) to
    the bridge and the tap, outside its lock. It makes no consent decision of its own (the intake, the bridge and the tap each ask the gate)."""

    def __init__(self, *, gate: InMemoryConsentGate, session_ref: str, bridge: SpeechToTextBridge, tap: VoiceFeatureTap,
                 recorder: CompletenessRecorder, on_new_source: Callable[[SourceRef, int], None],
                 on_track_end: Callable[[SourceRef, int], None], latency: Optional[LatencyRecorder] = None,
                 resync_ms: int = RESYNC_MS, max_lead_ms: int = MAX_LEAD_MS) -> None:
        self.gate, self.session_ref, self.bridge, self.tap, self.recorder = gate, session_ref, bridge, tap, recorder
        self._on_new_source, self._on_track_end, self.latency = on_new_source, on_track_end, latency
        self.resync_ms, self.max_lead_ms = resync_ms, max_lead_ms
        FrameStamper(resync_ms, max_lead_ms)                 # validates the settings now
        self.counts = ForwardCounts()
        self._lock = threading.Lock()
        self._tracks: Dict[SourceRef, _TrackState] = {}
        self._min_epoch = 0
        self._closed = False
        gate.on_stop(self._on_stop)

    # --- the intake's calls (event loop)
    def on_frame(self, src: SourceRef, t_ms: int, pcm: bytes) -> None:
        started = time.perf_counter_ns() if self.latency is not None else 0
        try:
            self._forward(src, t_ms, pcm)
        finally:
            if self.latency is not None:
                self.latency.add(time.perf_counter_ns() - started)

    def _forward(self, src: SourceRef, arrival_ms: int, pcm: bytes) -> None:
        self.counts.frames_in += 1
        if not isinstance(pcm, (bytes, bytearray)) or not pcm or len(pcm) % 2:
            self.counts.frames_bad_shape += 1
            return
        snap = self.gate.snapshot(self.session_ref)          # the gate is asked BEFORE this forwarder's lock is taken (lock order)
        if snap.state != "capturing":
            self.counts.frames_not_capturing += 1
            return
        new_source = False
        with self._lock:
            if self._closed or snap.epoch < self._min_epoch:
                self.counts.frames_stale_epoch += 1
                return
            st = self._tracks.get(src)
            if st is not None and st.epoch != snap.epoch:
                st = None
            if st is None:
                if len(self._tracks) >= MAX_FORWARDER_TRACKS:
                    self.counts.frames_refused_table += 1
                    refused = "forwarder_track_table_full"
                else:
                    st = self._tracks[src] = _TrackState(snap.epoch)
                    new_source, refused = True, None
            else:
                refused = None
            stamp = None
            if st is not None and refused is None:
                if st.finalizing:
                    self.counts.frames_refused_finalizing += 1
                    refused = "frame_refused_track_finalizing"
                else:
                    stamp = st.stamper.stamp(arrival_ms, len(pcm) // 2)
                    if stamp is None:
                        self.counts.frames_shed_lead += 1
                        refused = "frame_shed_timeline_ahead"
                    elif stamp.resynced:
                        self.counts.resyncs += 1
        if refused is not None:
            self.recorder.note(refused, snap.epoch)
            return
        assert stamp is not None
        if new_source:
            self._on_new_source(src, snap.epoch)             # outside the lock: it may look at the tap and the registry
        taken = self.bridge.offer(src, stamp.t_ms, pcm)      # the SAME stamp and bytes to both consumers
        seen = self.tap.offer(src, stamp.t_ms, pcm)
        if taken:
            self.counts.frames_forwarded += 1
        else:
            self.counts.frames_bridge_refused += 1           # the bridge counts its own reason (consent, queue, table); loss is read from those
        if not seen:
            self.counts.frames_tap_refused += 1

    def on_track_end(self, src: SourceRef) -> None:
        snap = self.gate.snapshot(self.session_ref)
        with self._lock:
            st = self._tracks.get(src)
            if st is None or st.finalizing or self._closed:
                return
            if snap.state != "capturing" or st.epoch != snap.epoch:     # a stop is here: it already aborted everything; nothing graceful remains
                del self._tracks[src]
                return
            st.finalizing = True
            epoch = st.epoch
            self.counts.tracks_ended += 1
        self._on_track_end(src, epoch)

    # --- finalisation bookkeeping (event loop)
    def end_finalizing(self, src: SourceRef, epoch: int) -> None:
        """The track's finalisation is over: a later frame of the same source starts a fresh timeline."""
        with self._lock:
            st = self._tracks.get(src)
            if st is not None and st.epoch == epoch and st.finalizing:
                del self._tracks[src]

    def is_finalizing(self, src: SourceRef) -> bool:
        with self._lock:
            st = self._tracks.get(src)
            return st is not None and st.finalizing

    def tracked(self) -> int:
        with self._lock:
            return len(self._tracks)

    # --- a stop (gate listener: under the gate's lock, any thread)
    def _on_stop(self, notice: StopNotice) -> int:
        with self._lock:
            self._min_epoch = max(self._min_epoch, notice.new_epoch)
            self._tracks.clear()
            self.counts.stops += 1
        return 0

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._tracks.clear()


# ---------------------------------------------------------------------------------------------------------------- the consent poller
class ConsentPoller:
    """Drives ``intake.tick()`` (gate.poll -> the watermark, grant enforcement, subscriptions) in the background. The M3 harness only ticks while a
    test awaits ``run`` or ``wait_for``; a live session needs this to be running, so the wiring owns it and reports it. Every tick is guarded."""

    def __init__(self, tick: Callable[[], Awaitable[None]], interval_s: float = 0.25, before: Optional[Callable[[], None]] = None) -> None:
        if not 0 < interval_s <= 2.0:
            raise ValueError("poll interval out of range")
        self._tick, self.interval_s, self._before = tick, interval_s, before
        self.ticks = 0
        self.errors = 0
        self.last_tick = 0.0                                  # time.monotonic()
        self._task: Optional[asyncio.Task] = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.ensure_future(self._run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except BaseException:  # noqa: BLE001
                pass

    async def _run(self) -> None:
        while True:
            try:
                if self._before is not None:
                    self._before()
                await self._tick()
                self.ticks += 1
                self.last_tick = time.monotonic()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - one failed poll never ends the polling (the gate stops itself when polls stay unavailable)
                self.errors += 1
            await asyncio.sleep(self.interval_s)


# ---------------------------------------------------------------------------------------------------------------- the whole
@dataclass
class LiveCounts:
    tracks_finalized: int = 0
    tracks_finalize_failed: int = 0
    tracks_released: int = 0
    releases_forced: int = 0
    stops: int = 0


@dataclass
class _Finished:
    epoch: int
    at_ms: int


class LivePipeline:
    """Assembles and runs the live wiring around parts the caller built: the gate, the bridge (simulated or local STT only; the bridge enforces
    that), the tap, the assembler (attached to the bridge, with evidence attached when wanted) and the pipeline."""

    def __init__(self, *, gate: InMemoryConsentGate, session_ref: str, bridge: SpeechToTextBridge, tap: VoiceFeatureTap,
                 assembler: UtteranceAssembler, pipeline: CommitPipeline, clock_ms: Callable[[], int],
                 interval_s: float = WORKER_INTERVAL_S, queue_max: int = RESULT_QUEUE_MAX, max_pending: int = MAX_PENDING,
                 finish_timeout_s: float = FINISH_TIMEOUT_S, retention_ms: Optional[int] = None,
                 latency: Optional[LatencyRecorder] = None, intake: Optional[object] = None,
                 resync_ms: int = RESYNC_MS, max_lead_ms: int = MAX_LEAD_MS) -> None:
        if bridge.sink != assembler.accept:
            raise LiveWiringRefused("assembler_not_attached_to_bridge")      # assembler.attach(bridge) first: it takes the overlap record
        self.gate, self.session_ref, self.bridge, self.tap = gate, session_ref, bridge, tap
        self.assembler, self.pipeline, self.clock_ms, self.intake = assembler, pipeline, clock_ms, intake
        # How long a finished track's features stay while other streams are still going: no other stream holds audio older than its forced
        # rotation, so after that (plus the deferral and a margin for the recogniser) no result can still need the finished track's evidence.
        default_retention = min(RELEASE_RETENTION_MS, bridge.rotate_max_ms + assembler.defer_limit_ms + 10_000)
        if retention_ms is not None and retention_ms <= 0:
            raise ValueError("retention out of range")
        self.finish_timeout_s, self.retention_ms = finish_timeout_s, default_retention if retention_ms is None else retention_ms
        self.recorder = CompletenessRecorder()
        self.counts = LiveCounts()
        self._lock = threading.Lock()
        self._finished: Dict[SourceRef, _Finished] = {}
        self._tasks: set = set()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._closed = False
        self._started = False
        self.results = ResultQueue(queue_max, on_drop=self.recorder.note)
        self.worker = CommitWorker(results=self.results, assembler=assembler, pipeline=pipeline, recorder=self.recorder,
                                   session_epoch=lambda: gate.snapshot(session_ref).epoch, interval_s=interval_s, max_pending=max_pending,
                                   on_cycle=self._release_ready)
        self.forwarder = LiveFrameForwarder(gate=gate, session_ref=session_ref, bridge=bridge, tap=tap, recorder=self.recorder,
                                            on_new_source=self._new_source, on_track_end=self._track_ended, latency=latency,
                                            resync_ms=resync_ms, max_lead_ms=max_lead_ms)
        self.poller: Optional[ConsentPoller] = None
        self.lag = LoopLagMonitor()
        gate.on_stop(self._on_stop)

    # ------------------------------------------------------------------ lifecycle
    async def start(self, *, poll_interval_s: Optional[float] = None, before_poll: Optional[Callable[[], None]] = None,
                    monitor_loop: bool = False, start_worker: bool = True) -> None:
        """Start the bridge's workers, route its results through the queue, start the commit worker; optionally the consent poller (needs the
        intake) and the event-loop lag monitor. Connects the intake's frame sink."""
        if self._started:
            return
        self._started = True
        self._loop = asyncio.get_running_loop()
        await self.bridge.start()
        self.bridge.sink = self.results.put                  # the bridge calls this on the loop; it never blocks and never touches evidence
        if start_worker:                                     # False only for the deterministic tests, which step the worker themselves
            self.worker.start()
        if self.intake is not None:
            self.intake.frame_sink = self.forwarder
            self.intake.buffer_audio = False                 # the sink takes the audio: no second 30 s copy is kept in the intake
        if poll_interval_s is not None:
            if self.intake is None:
                raise LiveWiringRefused("poller_needs_intake")
            self.poller = ConsentPoller(self.intake.tick, poll_interval_s, before_poll)
            self.poller.start()
        if monitor_loop:
            self.lag.start()

    async def close(self) -> None:
        """Everything this wiring started is stopped and emptied: tasks, poller, worker thread, queue, forwarder state, bridge, tap features."""
        if self._closed:
            return
        self._closed = True
        if self.intake is not None and getattr(self.intake, "frame_sink", None) is self.forwarder:
            self.intake.frame_sink = None
        self.forwarder.close()
        if self.poller is not None:
            await self.poller.stop()
        await self.lag.stop()
        for task in list(self._tasks):
            task.cancel()
        for task in list(self._tasks):
            try:
                await task
            except BaseException:  # noqa: BLE001
                pass
        self._tasks.clear()
        self.results.close()
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.worker.stop, 5.0)
        await self.bridge.close()
        with self._lock:
            leftover = list(self._finished)
            self._finished.clear()
        for src in leftover:
            self.tap.release(src)
        for src in list(self.tap.tracks(self.gate.snapshot(self.session_ref).epoch)):
            self.tap.release(src)

    # ------------------------------------------------------------------ normal end of capture
    async def finish(self, timeout_s: float = 30.0) -> bool:
        """The normal end of capture (before the doctor's stop): every stream is finished, its results processed, waiting candidates decided and
        the lines the gate allows committed. True when nothing is left undecided or uncommitted within the time. Needs the poller (or another
        driver) to keep the watermark moving."""
        deadline = time.monotonic() + timeout_s
        epoch = self.gate.snapshot(self.session_ref).epoch
        try:
            await self.bridge.drain(max(0.1, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            self.recorder.note("drain_timeout", epoch)
            return False
        while time.monotonic() < deadline:
            if (self.results.outstanding() == 0 and self.assembler.waiting_count() == 0 and self.pipeline.pending_count() == 0
                    and self.bridge.is_idle()):
                return True
            await asyncio.sleep(0.02)
        self.recorder.note("finish_timeout", epoch)
        return False

    # ------------------------------------------------------------------ track end (event loop) -> finalisation
    def _track_ended(self, src: SourceRef, epoch: int) -> None:
        loop = self._loop
        if loop is None or self._closed:
            self.forwarder.end_finalizing(src, epoch)
            return
        task = asyncio.ensure_future(self._finalize(src, epoch))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _finalize(self, src: SourceRef, epoch: int) -> None:
        """A track ended while consent continues: finish its STT stream (its results reach the queue), then remember it as finished. Its evidence
        is released later by ``_release_ready``, only after those results were processed and nothing of this track still waits."""
        try:
            ok = await self.bridge.finish_track(src, timeout_s=self.finish_timeout_s)
            snap = self.gate.snapshot(self.session_ref)
            if snap.state == "capturing" and snap.epoch == epoch:
                if ok:
                    self.counts.tracks_finalized += 1
                else:
                    self.counts.tracks_finalize_failed += 1
                    self.recorder.note("track_finalize_failed", epoch)
                with self._lock:
                    if not self._closed:
                        self._finished[src] = _Finished(epoch, self.clock_ms())
            self.forwarder.end_finalizing(src, epoch)
            self._release_ready()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            self.recorder.note("track_finalize_failed", epoch)
            self.forwarder.end_finalizing(src, epoch)

    def _new_source(self, src: SourceRef, epoch: int) -> None:
        """A frame of a source the forwarder was not following: a source that comes back is no longer 'finished' (its evidence stays), and a full
        tap makes room by releasing a finished track whose results are done."""
        with self._lock:
            self._finished.pop(src, None)
        if len(self.tap.tracks(epoch)) >= self.tap.max_tracks:
            self._release_ready(pressure=True)

    # ------------------------------------------------------------------ evidence release (any thread; idempotent)
    def _release_ready(self, pressure: bool = False) -> int:
        """Release the tap's features of finished tracks, never before that track's own results were processed and nothing of it still waits.
        Beyond that: when every other stream is quiet, when the tap is full (``pressure``) or when the retention ran out."""
        with self._lock:
            entries = sorted(self._finished.items(), key=lambda kv: kv[1].at_ms)
        if not entries:
            return 0
        snap = self.gate.snapshot(self.session_ref)                 # the gate first, with no lock held
        now = self.clock_ms()
        released = 0
        for src, f in entries:
            if snap.state != "capturing" or snap.epoch != f.epoch:
                with self._lock:
                    self._finished.pop(src, None)                   # a stop wiped the tap already
                continue
            own_done = self.results.outstanding() == 0 and self.assembler.waiting_for(src, f.epoch) == 0
            quiet = own_done and self.bridge.open_streams(f.epoch) == 0 and self.assembler.waiting_count() == 0
            full = len(self.tap.tracks(f.epoch)) >= self.tap.max_tracks
            expired = now - f.at_ms >= self.retention_ms
            if (own_done and (quiet or (pressure and full))) or expired:
                with self._lock:
                    if self._finished.pop(src, None) is None:
                        continue                                    # released by someone else meanwhile: idempotent
                if not own_done:
                    self.counts.releases_forced += 1
                    self.recorder.note_evidence("evidence_released_with_work_pending", f.epoch)
                if self.tap.release(src, f.epoch):
                    released += 1
                    self.counts.tracks_released += 1
                if pressure and not expired:
                    break                                           # one slot is enough for the source that is arriving
        return released

    def finished_tracks(self) -> int:
        with self._lock:
            return len(self._finished)

    # ------------------------------------------------------------------ a stop (gate listener: under the gate's lock, any thread)
    def _on_stop(self, notice: StopNotice) -> int:
        with self._lock:
            self._finished.clear()
            self.counts.stops += 1
            tasks = list(self._tasks)
        purged = self.results.purge(notice.new_epoch)
        loop = self._loop
        if loop is not None and tasks:
            for task in tasks:
                loop.call_soon_threadsafe(task.cancel)
        return purged

    # ------------------------------------------------------------------ what the host and the tests read (numbers and codes only)
    def completeness(self) -> TranscriptCompleteness:
        own, own_evidence, epochs = self.recorder.own()
        reasons: Dict[str, int] = dict(own)
        bc, ac = self.bridge.counts, self.assembler.counts
        for code, n in (("stt_audio_dropped_queue_full", bc.chunks_dropped_full), ("stt_track_down", bc.frames_refused_down),
                        ("bridge_track_table_full", bc.frames_refused_tracks), ("frame_bad_shape", bc.frames_refused_shape),
                        ("stt_stream_failed", bc.streams_failed), ("result_sink_error", bc.sink_errors),
                        ("stt_result_rejected", bc.results_rejected), ("track_finalize_failed_bridge", bc.tracks_finish_failed),
                        ("stt_result_invalid", sum(v for k, v in ac.rejected.items() if k != "partial"))):
            if n:
                reasons[code] = reasons.get(code, 0) + n
        intake_errors = getattr(getattr(self.intake, "counts", None), "forward_errors", 0) if self.intake is not None else 0
        if intake_errors:
            reasons["frame_forward_error"] = intake_errors
        if self.results.counts.dropped_full and "result_batch_dropped_queue_full" not in reasons:
            reasons["result_batch_dropped_queue_full"] = self.results.counts.dropped_full
        evidence = dict(own_evidence)
        tc = self.tap.counts
        for code, n in (("tap_frames_refused_time", tc.frames_refused_time), ("tap_track_table_full", tc.frames_refused_tracks),
                        ("evidence_error", ac.evidence_errors)):
            if n:
                evidence[code] = evidence.get(code, 0) + n
        return TranscriptCompleteness("potentially_incomplete" if reasons else "complete", tuple(sorted(reasons.items())), tuple(sorted(epochs)),
                                      bool(evidence), tuple(sorted(evidence.items())))

    def health(self) -> dict:
        """Counters that show the background work is really running (a stalled poller or worker is visible here), numbers only."""
        w, p = self.worker.counts, self.poller
        return {
            "worker_alive": self.worker.alive, "cycles": w.cycles, "advance_calls": w.advance_calls, "flush_calls": w.flush_calls,
            "last_cycle_age_s": (time.monotonic() - w.last_cycle) if w.last_cycle else None, "worker_errors": w.errors,
            "last_error_type": w.last_error_type,
            "poller_ticks": p.ticks if p else None, "poller_errors": p.errors if p else None,
            "poller_age_s": (time.monotonic() - p.last_tick) if p and p.last_tick else None,
            "queue_outstanding": self.results.outstanding(), "queue_dropped_full": self.results.counts.dropped_full,
            "pending": self.pipeline.pending_count(), "waiting": self.assembler.waiting_count(), "finished_tracks": self.finished_tracks(),
            "forwarder_tracks": self.forwarder.tracked(),
        }
