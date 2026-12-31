"""Voice evidence (M4, work package 4a): consented frames -> bounded, numbers-only features -> ``VoiceEvidence`` and ``LeakageMatch``.

SIMULATED EVIDENCE ONLY. Everything here is a synthetic test measure: a handful of fixed frequency bands of synthetic tones, compared with
profiles that a test DECLARES. It is not speaker recognition, not speaker authentication and not a voice check of any real person. The
measurer says so (``synthetic = True``), the assembler refuses it unless the speech-to-text bridge is ``simulated``, and every stored attribution
made with it carries the code ``synthetic_evidence``. Real embeddings come in M5 behind the same two small interfaces, with their own rules.

What is kept (and what is not)
* NO AUDIO. ``VoiceFeatureTap.offer`` turns each consented frame into one record per 30 ms (the component's speech-finder frame): the frame's
  session start time, a voiced flag (the bridge's ``VoicingMeter`` rule, which mirrors the component's), its RMS level and K=6 band
  amplitudes. Raw PCM is never stored; at most 29 ms of samples wait in a carry buffer for the next frame and are dropped at a gap or a stop.
* TREAT THE NUMBERS AS SENSITIVE. They are derived from a person's voice. They live in memory only, never in a log, an event, a ``repr`` or an
  exception (``safe_log`` refuses everything but ids, counts, times and codes; the vector fields below are hidden from ``repr``).
* BOUNDED. Per track at most ``history_ms`` / 30 ms + 256 records (default 120 s: about 4,300) and at most ``max_tracks`` tracks (default 4).
  Older records are dropped as new ones arrive.
* RETENTION AND WITHDRAWAL. Features of an epoch exist only while that epoch is capturing. At a stop (withdrawal, consent unavailable, doctor
  stop) the gate calls ``_on_stop`` under its own lock: every record of every track is dropped at once and later frames and queries of an epoch that
  has ended are refused. Records are released, not forensically erased (Python floats cannot be overwritten in place; the bridge, which holds raw
  audio, does overwrite).

Consent. The tap asks the gate for every frame itself (``snapshot`` and ``accepts_frame``), exactly as the bridge does, so a frame that is not
consented never produces a feature even if a caller forgets to check. Lock order: the gate is asked BEFORE this tap's lock is taken, and no gate
call is ever made while it is held; the tap listens to the gate (gate lock -> tap lock) and nothing else.

Identity. Who owns a track comes from MedMind's grant (the ParticipantDirectory) and is decided by the assembler and the attribution engine. The
measurer is given no role and no text: it can only say how similar a window of a track's own audio is to the DECLARED doctor and patient
profiles, and leave a value ``None`` when it could not be measured. Nothing here ever fills an unmeasured value in.
"""

from __future__ import annotations

import bisect
import math
import threading
import time
from array import array
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .consent_gate import InMemoryConsentGate, StopNotice
from .contracts import LeakageMatch, SourceRef
from .safe_log import get_logger, log_event
from .stt_bridge import MAX_FRAME_BYTES, VoicingMeter


from medscribe.adapters import energy_segmenter as _seg  # noqa: E402  (read-only: the speech finder's frame size and absolute floor)
from medscribe.domain.voice import VoiceEvidence  # noqa: E402
from medscribe.ports.diarization import EDGE_MIN_SEGMENT_MS, EDGE_MS  # noqa: E402

MODEL_NAME = "poc-synth-bands-1"
SAMPLE_RATE_HZ = 16_000
BYTES_PER_MS = SAMPLE_RATE_HZ * 2 // 1000
FRAME_MS = _seg.FRAME_MS                       # 30
FRAME_SAMPLES = _seg.FRAME_SAMPLES             # 480
FRAME_BYTES = FRAME_SAMPLES * 2
BANDS_HZ: Tuple[float, ...] = (150.0, 220.0, 330.0, 440.0, 660.0, 990.0)   # synthetic analysis bands (provisional)
HISTORY_MS = 120_000
MAX_TRACKS = 4
TOLERANCE_MS = 40                              # audio arriving within this of where the run ends continues it (as in the bridge's time map)
TRIM_SLACK_FRAMES = 256
MIN_MEASURE_MS = 300                           # voiced audio needed before any similarity is reported (provisional)
EDGE_MIN_MEASURE_MS = 300                      # ... and for each edge of a long window
LEAK_MAX_LAG_MS = 300                          # the attribution engine's own limit for a conclusive copy
MIN_LEAK_PAIRS = 8                             # frames needed on both tracks for a correlation

_log = get_logger("medscribe_livekit.voice_evidence")
_COEF = tuple(2.0 * math.cos(2.0 * math.pi * f / SAMPLE_RATE_HZ) for f in BANDS_HZ)


# ---------------------------------------------------------------------------------------------------------------- one frame
def _band_amplitudes(samples) -> Tuple[float, ...]:
    """Goertzel amplitude (about the amplitude of a sine at that frequency) of each synthetic band, for one frame of 16-bit samples."""
    n = len(samples)
    out = []
    for k in _COEF:
        s1 = s2 = 0.0
        for x in samples:
            s0 = x + k * s1 - s2
            s2, s1 = s1, s0
        out.append(math.sqrt(max(s1 * s1 + s2 * s2 - k * s1 * s2, 0.0)) * 2.0 / n)
    return tuple(out)


def _rms(samples) -> float:
    return math.sqrt(sum(x * x for x in samples) / len(samples))


def _unit(vec: Sequence[float]) -> Optional[Tuple[float, ...]]:
    norm = math.sqrt(sum(v * v for v in vec))
    return None if norm <= 0.0 else tuple(v / norm for v in vec)


def _cosine(vec: Sequence[float], unit_profile: Sequence[float]) -> Optional[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 0.0:
        return None
    return max(-1.0, min(1.0, round(sum(a * b for a, b in zip(vec, unit_profile)) / norm, 4)))


# ---------------------------------------------------------------------------------------------------------------- declared profiles
@dataclass(frozen=True)
class SyntheticProfiles:
    """The doctor's and the patient's SYNTHETIC reference vectors, declared by the test that builds them (never learned from a live track, so a
    track's own audio can never vouch for itself). ``None`` = no such profile: the engine then says ``insufficient_audio``."""

    doctor: Optional[Tuple[float, ...]] = field(default=None, repr=False)
    patient: Optional[Tuple[float, ...]] = field(default=None, repr=False)
    model_name: str = MODEL_NAME
    synthetic: bool = True

    def __post_init__(self) -> None:
        if self.synthetic is not True:
            raise ValueError("only synthetic profiles exist in M4")
        for vec in (self.doctor, self.patient):
            if vec is not None and (len(vec) != len(BANDS_HZ) or any(v < 0.0 for v in vec) or abs(sum(v * v for v in vec) - 1.0) > 1e-6):
                raise ValueError("a profile is a non-negative unit vector over the synthetic bands")

    @staticmethod
    def vector_from_pcm(pcm: bytes) -> Optional[Tuple[float, ...]]:
        """The unit band vector of a synthetic enrollment clip (frames above the speech finder's absolute floor), or None when it has none."""
        samples = array("h")
        samples.frombytes(bytes(pcm)[: len(pcm) // 2 * 2])
        total = [0.0] * len(BANDS_HZ)
        used = 0
        for off in range(0, len(samples) - FRAME_SAMPLES + 1, FRAME_SAMPLES):
            frame = samples[off:off + FRAME_SAMPLES]
            if _rms(frame) >= _seg.MIN_RMS:
                total = [a + b for a, b in zip(total, _band_amplitudes(frame))]
                used += 1
        return _unit(total) if used else None

    @classmethod
    def from_clips(cls, doctor_pcm: Optional[bytes] = None, patient_pcm: Optional[bytes] = None) -> "SyntheticProfiles":
        return cls(doctor=cls.vector_from_pcm(doctor_pcm) if doctor_pcm else None, patient=cls.vector_from_pcm(patient_pcm) if patient_pcm else None)


# ---------------------------------------------------------------------------------------------------------------- the tap
@dataclass
class TapCounts:
    frames_offered: int = 0
    frames_refused_consent: int = 0
    frames_refused_shape: int = 0
    frames_refused_time: int = 0
    frames_refused_tracks: int = 0
    frames_taken: int = 0
    features_built: int = 0
    gaps: int = 0
    windows_served: int = 0
    windows_refused: int = 0
    stops: int = 0
    features_dropped_at_stop: int = 0
    tracks_released: int = 0                                    # WP5: release(src) removed a track
    features_released: int = 0
    peak_features: int = 0
    events: List[dict] = field(default_factory=list)            # codes and counts only


@dataclass(frozen=True)
class WindowFeatures:
    """Aggregates over a window of one track. Sensitive: the vectors are hidden from ``repr`` and are never logged."""

    epoch: int
    start_ms: int
    end_ms: int
    covered_ms: int                      # frames present in the window x 30 ms
    voiced_ms: int
    bands: Tuple[float, ...] = field(repr=False)                 # summed over voiced frames
    head_voiced_ms: int = 0
    head_bands: Optional[Tuple[float, ...]] = field(default=None, repr=False)
    tail_voiced_ms: int = 0
    tail_bands: Optional[Tuple[float, ...]] = field(default=None, repr=False)

    @property
    def gap_ms(self) -> int:
        return max(0, (self.end_ms - self.start_ms) - self.covered_ms)


class _Track:
    def __init__(self, src: SourceRef, epoch: int) -> None:
        self.src, self.epoch = src, epoch
        self.starts: List[int] = []
        self.voiced: List[bool] = []
        self.rms: List[float] = []
        self.bands: List[Tuple[float, ...]] = []
        self.carry = bytearray()
        self.run_start: Optional[int] = None
        self.run_frames = 0
        self.next_ms: Optional[int] = None
        self.meter = VoicingMeter()

    def clear(self) -> int:
        n = len(self.starts)
        self.starts.clear(), self.voiced.clear(), self.rms.clear(), self.bands.clear()
        self.carry[:] = b"\x00" * len(self.carry)
        self.carry.clear()
        self.run_start, self.next_ms = None, None
        return n


class VoiceFeatureTap:
    """The same call shape as ``SpeechToTextBridge.offer``: the live wiring (WP5) hands every consented intake frame to both."""

    def __init__(self, *, gate: InMemoryConsentGate, session_ref: str, history_ms: int = HISTORY_MS, tolerance_ms: int = TOLERANCE_MS,
                 max_tracks: int = MAX_TRACKS) -> None:
        if not (FRAME_MS * 10 <= history_ms and 0 < tolerance_ms < 100 and 1 <= max_tracks <= 16):
            raise ValueError("tap settings out of range")
        self.gate, self.session_ref = gate, session_ref
        self.history_ms, self.tolerance_ms, self.max_tracks = history_ms, tolerance_ms, max_tracks
        self.counts = TapCounts()
        self._lock = threading.Lock()
        self._tracks: Dict[SourceRef, _Track] = {}
        self._min_epoch = 0
        gate.on_stop(self._on_stop)

    # ------------------------------------------------------------------ in
    def offer(self, src: SourceRef, session_ms: int, pcm: bytes) -> bool:
        """One frame of 16 kHz mono 16-bit audio of ``src`` on the session clock. Never blocks. False when it was not taken."""
        snap = self.gate.snapshot(self.session_ref)             # the gate is asked BEFORE this tap's lock is taken (lock order)
        consented = snap.state == "capturing" and self.gate.accepts_frame(session_ms)
        with self._lock:
            self.counts.frames_offered += 1
            if not consented or snap.epoch < self._min_epoch:    # not consented, or a stop happened since the gate was asked
                self.counts.frames_refused_consent += 1
                return False
            if not isinstance(pcm, (bytes, bytearray)) or not 0 < len(pcm) <= MAX_FRAME_BYTES or len(pcm) % 2 or not isinstance(session_ms, int):
                self.counts.frames_refused_shape += 1
                return False
            t = self._tracks.get(src)
            if t is not None and t.epoch != snap.epoch:          # cannot happen while the stop listener works; never mix epochs anyway
                t.clear()
                del self._tracks[src]
                t = None
            if t is None:
                if len(self._tracks) >= self.max_tracks:
                    self.counts.frames_refused_tracks += 1
                    return False
                t = _Track(src, snap.epoch)
                self._tracks[src] = t
            if not self._feed(t, session_ms, bytes(pcm)):
                return False
            self.counts.frames_taken += 1
            return True

    def _feed(self, t: _Track, session_ms: int, pcm: bytes) -> bool:
        """(lock held)"""
        if t.next_ms is not None:
            if session_ms < t.next_ms - self.tolerance_ms:
                self.counts.frames_refused_time += 1            # time must not run backwards: the timeline stays ordered
                return False
            if session_ms > t.next_ms + self.tolerance_ms:       # audio is missing: the partial frame is dropped, a new run starts
                self.counts.gaps += 1
                t.carry.clear()
                t.run_start = None
        if t.run_start is None:
            t.run_start, t.run_frames = session_ms, 0
            t.meter = VoicingMeter()
        t.carry += pcm
        t.next_ms = session_ms + len(pcm) // BYTES_PER_MS
        while len(t.carry) >= FRAME_BYTES:
            raw = bytes(t.carry[:FRAME_BYTES])
            del t.carry[:FRAME_BYTES]
            samples = array("h")
            samples.frombytes(raw)
            t.meter.accept(raw)
            voiced = bool(t.meter.flags[-1])
            t.meter.flags.clear()                                # the meter keeps one flag per frame; this tap keeps its own bounded record
            t.starts.append(t.run_start + t.run_frames * FRAME_MS)
            t.run_frames += 1
            t.voiced.append(voiced)
            t.rms.append(_rms(samples))
            t.bands.append(_band_amplitudes(samples))
            self.counts.features_built += 1
        self._trim(t)
        self.counts.peak_features = max(self.counts.peak_features, len(t.starts))
        return True

    def _trim(self, t: _Track) -> None:
        if not t.starts:
            return
        horizon = t.starts[-1] - self.history_ms
        cut = bisect.bisect_left(t.starts, horizon)
        if cut >= TRIM_SLACK_FRAMES:
            del t.starts[:cut], t.voiced[:cut], t.rms[:cut], t.bands[:cut]

    # ------------------------------------------------------------------ out (numbers only)
    def window(self, src: SourceRef, epoch: int, start_ms: int, end_ms: int) -> Optional[WindowFeatures]:
        """Aggregates of ``src``'s consented frames inside [start_ms, end_ms) of ``epoch``, or None when this tap holds nothing for that track
        and epoch (never seen, a stop happened, a different epoch)."""
        if not end_ms > start_ms:
            return None
        with self._lock:
            t = self._live(src, epoch)
            if t is None:
                self.counts.windows_refused += 1
                return None
            self.counts.windows_served += 1
            i, j = bisect.bisect_left(t.starts, start_ms), bisect.bisect_left(t.starts, end_ms)
            length = end_ms - start_ms
            edge = min(EDGE_MS, length // 2) if length >= EDGE_MIN_SEGMENT_MS else 0

            def agg(lo: int, hi: int) -> Tuple[int, Tuple[float, ...]]:
                total = [0.0] * len(BANDS_HZ)
                voiced = 0
                for k in range(lo, hi):
                    if t.voiced[k]:
                        voiced += 1
                        total = [a + b for a, b in zip(total, t.bands[k])]
                return voiced * FRAME_MS, tuple(total)

            voiced_ms, bands = agg(i, j)
            head = tail = None
            hv = tv = 0
            if edge:
                hv, head = agg(i, bisect.bisect_left(t.starts, start_ms + edge))
                tv, tail = agg(bisect.bisect_left(t.starts, end_ms - edge), j)
            return WindowFeatures(epoch, start_ms, end_ms, min((j - i) * FRAME_MS, length), voiced_ms, bands, hv, head, tv, tail)

    def levels(self, src: SourceRef, epoch: int, times_ms: Sequence[int]) -> Optional[List[Optional[Tuple[bool, float]]]]:
        """(voiced, RMS level) of the frame that contains each time, or None for a time with no frame. None as a whole: nothing held."""
        with self._lock:
            t = self._live(src, epoch)
            if t is None:
                self.counts.windows_refused += 1
                return None
            out: List[Optional[Tuple[bool, float]]] = []
            for ms in times_ms:
                k = bisect.bisect_right(t.starts, ms) - 1
                out.append((t.voiced[k], t.rms[k]) if k >= 0 and ms < t.starts[k] + FRAME_MS else None)
            return out

    def tracks(self, epoch: int) -> List[SourceRef]:
        with self._lock:
            return [s for s, t in self._tracks.items() if t.epoch == epoch and epoch >= self._min_epoch]

    def release(self, src: SourceRef, epoch: Optional[int] = None) -> bool:
        """WP5: forget ONE track's features (overwritten and removed; its slot is free again). Idempotent: False when there was nothing to release,
        or when ``epoch`` is given and the track held belongs to another one (a late release never touches a newer epoch's track). A window asked
        of a released track is refused (None), so any evidence that needed it ends unmeasured, never guessed. The caller releases only after the
        track's last results were processed; this tap only does what it is told, under its own lock, and never calls the gate."""
        with self._lock:
            t = self._tracks.get(src)
            if t is None or (epoch is not None and t.epoch != epoch):
                return False
            n = t.clear()
            del self._tracks[src]
            self.counts.tracks_released += 1
            self.counts.features_released += n
            return True

    def feature_count(self) -> int:
        """How many feature records are held right now (a number; the tests use it to prove a stop left none)."""
        with self._lock:
            return sum(len(t.starts) + len(t.carry) for t in self._tracks.values())

    def _live(self, src: SourceRef, epoch: int) -> Optional[_Track]:
        t = self._tracks.get(src)
        return t if t is not None and t.epoch == epoch and epoch >= self._min_epoch and t.starts else None

    # ------------------------------------------------------------------ a stop (gate listener: under the gate's lock, any thread)
    def _on_stop(self, notice: StopNotice) -> int:
        with self._lock:
            self._min_epoch = max(self._min_epoch, notice.new_epoch)
            tracks = len(self._tracks)
            dropped = sum(t.clear() for t in self._tracks.values())
            self._tracks.clear()
            self.counts.stops += 1
            self.counts.features_dropped_at_stop += dropped
            self.counts.events.append({"event": "voice_features_stopped", "reason": notice.reason, "tracks": tracks, "dropped": dropped})
        log_event(_log, "voice_features_stopped", reason=notice.reason, count=tracks, dropped=dropped, new_epoch=notice.new_epoch)
        return 0                                                  # the gate sums what listeners drop as utterances; features are not utterances


# ---------------------------------------------------------------------------------------------------------------- the measurer
@dataclass(frozen=True)
class Measured:
    """What the measurer found for one utterance window. ``codes`` are short reasons for anything left ``None``."""

    evidence: Optional[VoiceEvidence]
    leakage: Optional[LeakageMatch]
    covered_ms: int
    voiced_ms: int
    gap_ms: int
    overlap_measured: bool
    codes: Tuple[str, ...]
    model: str
    synthetic: bool


@dataclass(frozen=True)
class MeasureSettings:
    min_measure_ms: int = MIN_MEASURE_MS
    edge_min_ms: int = EDGE_MIN_MEASURE_MS
    leak_max_lag_ms: int = LEAK_MAX_LAG_MS
    min_leak_pairs: int = MIN_LEAK_PAIRS
    min_coverage: float = 0.9                    # share of a window's frames that must exist on a track for a leakage correlation


def _cooperative_yield() -> None:
    """Let another thread run now. ``time.sleep(0)`` gives up the GIL and takes it back at once, so the event loop's wake-ups are not left
    waiting for a whole interpreter switch interval (5 ms by default, 1-3 intervals per wake-up) behind this CPU-bound pure-Python thread.
    It changes no interpreter-wide setting (``sys.setswitchinterval`` stays untouched) and it is called where no lock is held."""
    time.sleep(0)


class EvidenceMeasurer:
    """The WP4 measurer: SYNTHETIC. It has no text and no role parameter, and it never invents a value."""

    synthetic = True
    model_name = MODEL_NAME

    def __init__(self, tap: VoiceFeatureTap, profiles: SyntheticProfiles, settings: MeasureSettings = MeasureSettings(),
                 yield_fn: Callable[[], None] = _cooperative_yield) -> None:
        if not isinstance(profiles, SyntheticProfiles):
            raise TypeError("the WP4 measurer accepts declared synthetic profiles only")
        self.tap, self.profiles, self.settings = tap, profiles, settings
        self._yield = yield_fn          # called once per lag step of the leakage search, never while a lock is held; it carries no data

    def measure(self, *, source: SourceRef, epoch: int, start_ms: int, end_ms: int, overlap: bool) -> Optional[Measured]:
        """None when the tap holds no features for this track and epoch. Otherwise the evidence (similarities ``None`` where they could not be
        measured) and, when ``overlap`` says another track was voiced meanwhile, the leakage measure (``None`` when it could not be measured)."""
        w = self.tap.window(source, epoch, start_ms, end_ms)
        if w is None:
            return None
        s = self.settings
        codes: List[str] = []
        if self.profiles.doctor is None:
            codes.append("profile_doctor_missing")
        if self.profiles.patient is None:
            codes.append("profile_patient_missing")
        enough = w.voiced_ms >= s.min_measure_ms
        if not enough:
            codes.append("too_little_voiced_audio")

        def sims(bands: Optional[Tuple[float, ...]], voiced_ms: int, min_ms: int) -> Tuple[Optional[float], Optional[float]]:
            if bands is None or voiced_ms < min_ms:
                return None, None
            return (_cosine(bands, self.profiles.doctor) if self.profiles.doctor else None,
                    _cosine(bands, self.profiles.patient) if self.profiles.patient else None)

        doctor, patient = sims(w.bands, w.voiced_ms, s.min_measure_ms)
        long_window = (end_ms - start_ms) >= EDGE_MIN_SEGMENT_MS
        hd = hp = td = tp = None
        if long_window:
            hd, hp = sims(w.head_bands, w.head_voiced_ms, s.edge_min_ms)
            td, tp = sims(w.tail_bands, w.tail_voiced_ms, s.edge_min_ms)
            if w.head_voiced_ms < s.edge_min_ms:
                codes.append("edge_head_unmeasured")
            if w.tail_voiced_ms < s.edge_min_ms:
                codes.append("edge_tail_unmeasured")
        evidence = VoiceEvidence(measured_ms=w.voiced_ms, doctor=doctor, patient=patient, head_doctor=hd, head_patient=hp, tail_doctor=td,
                                 tail_patient=tp)
        leakage = None
        if overlap:
            leakage = self._leakage(source, epoch, start_ms, end_ms)
            if leakage is None:
                codes.append("leakage_unmeasured")
        if w.gap_ms > FRAME_MS:
            codes.append("window_gap")
        return Measured(evidence, leakage, w.covered_ms, w.voiced_ms, w.gap_ms, leakage is not None, tuple(codes), MODEL_NAME, True)

    # ------------------------------------------------------------------ leakage: envelope correlation of this window with every other track
    def _leakage(self, src: SourceRef, epoch: int, start_ms: int, end_ms: int) -> Optional[LeakageMatch]:
        s = self.settings
        lag_frames = max(0, s.leak_max_lag_ms // FRAME_MS)
        grid = list(range(start_ms, end_ms, FRAME_MS))
        mine = self.tap.levels(src, epoch, grid)
        if mine is None or len(grid) < s.min_leak_pairs:
            return None
        x_present = [m for m in mine if m is not None]
        if len(x_present) < s.min_coverage * len(grid):
            return None
        x_voiced = [lv for v, lv in x_present if v]
        best: Optional[LeakageMatch] = None
        others = [o for o in self.tap.tracks(epoch) if o != src]
        for other in others:
            padded = [start_ms + k * FRAME_MS for k in range(-lag_frames, len(grid) + lag_frames)]
            theirs = self.tap.levels(other, epoch, padded)
            if theirs is None:
                return None                                       # another track exists but holds nothing for this epoch: cannot be shown clear
            core = theirs[lag_frames:lag_frames + len(grid)]
            if sum(1 for v in core if v is not None) < s.min_coverage * len(grid):
                return None
            y_voiced = [item[1] for item in core if item is not None and item[0]]      # a missing frame is None: filtered BEFORE it is unpacked
            if not y_voiced:
                continue                                          # that track was not voiced here: it cannot have leaked
            if not x_voiced:
                return None
            r_best, lag_best = None, 0
            for lag in range(-lag_frames, lag_frames + 1):
                self._yield()                                      # no lock is held here: ``levels`` returned copies
                xs, ys = [], []
                for k, m in enumerate(mine):
                    y = theirs[lag_frames + k + lag]
                    if m is not None and y is not None:
                        xs.append(m[1])
                        ys.append(y[1])
                r = _pearson(xs, ys) if len(xs) >= s.min_leak_pairs else None
                if r is not None and (r_best is None or r > r_best):
                    r_best, lag_best = r, lag
            if r_best is None:
                return None                                       # no variation to correlate (a steady level): undefined, so unmeasured
            rms_x = math.sqrt(sum(v * v for v in x_voiced) / len(x_voiced))
            rms_y = math.sqrt(sum(v * v for v in y_voiced) / len(y_voiced))
            match = LeakageMatch(correlation=round(max(0.0, min(1.0, r_best)), 4), lag_ms=abs(lag_best) * FRAME_MS,
                                 level_gap_db=round(20.0 * math.log10(rms_y / rms_x), 2) if rms_x > 0 and rms_y > 0 else 0.0)
            if best is None or match.correlation > best.correlation:
                best = match
        return best


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> Optional[float]:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx <= 1e-9 or syy <= 1e-9:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(sxx * syy)
