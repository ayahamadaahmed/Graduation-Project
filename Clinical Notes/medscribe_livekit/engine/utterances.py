"""UtteranceAssembler (M4, work package 3): a time-mapped recognition result -> ``UtteranceCandidate`` -> ``CommitPipeline.submit``.

Every result is checked the way the component's ``VoiceService._accept`` checks one (read-only reuse of ``clean_text``, ``detect_language``,
``VoiceSegment`` and ``Provenance``): anything that is not a final ``SttResult``, has unusable text, or does not make a valid ``VoiceSegment`` is
dropped and counted by a short code. A partial result is never stored or used.

What decides who spoke is the TRACK, never the text: the owner comes only from the ParticipantDirectory (MedMind's grant), looked up at the
start and at the end of the utterance (a grant revoked or expired inside it makes it unresolved); a speaker label from the recogniser is ignored.
The text is carried to the store untouched by any decision.

Overlap. While another participant's track was voiced during this utterance, the candidate is marked ``overlap``. Whether that other speech
leaked into this track is measured in WP4; until then an overlap has no leakage measure, and the attribution engine ends it ``unknown``
(``overlap_ambiguous``). When the other track's audio for the window is not known yet, the candidate waits (bounded, ``defer_limit_ms``); when it
is still not known after that, or the other track has a gap in that window, the overlap counts as unmeasured, which is also ``unknown``.

Evidence. Without ``attach_evidence`` nothing is attached and the attribution engine ends every resolved candidate ``unknown``
(``insufficient_audio``, ``no_acoustic_evidence``) for the doctor to review. With it (WP4) a SYNTHETIC measurer (``poc.voice_evidence``) gives the
candidate its ``VoiceEvidence`` and ``LeakageMatch`` and an ``EvidenceLedger`` holds a content-free record of them until the line commits. That is
simulated test evidence, never a check of a real voice: ``attach_evidence`` refuses a synthetic measurer unless the bridge is ``simulated``,
and real embeddings (M5) need their own approval. The owner is still decided by the grant alone; the evidence only lets the engine confirm or
refuse it, and anything absent or inconclusive stays ``unknown``.

A stop drops every waiting candidate under the gate's lock (with its text). The pipeline drops its own pending ones; a candidate of an epoch that
has ended is refused by the pipeline and, at the latest, by ``ConsentGate.try_commit``. Lock order: this assembler's lock is never held while the
gate, the pipeline or the bridge is called.
"""

from __future__ import annotations

import itertools
import threading
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from pydantic import ValidationError

from .consent_gate import InMemoryConsentGate, StopNotice
from .contracts import ResolvedOwner, SourceRef, TrackOwnership, UnresolvedSource, UtteranceCandidate
from .directory import InMemoryParticipantDirectory
from .evidence_ledger import AudioInfo, EvidenceBackedStore, EvidenceLedger, MeasureInfo, SttInfo, TrackInfo, safe_id
from .pipeline import CommitPipeline
from .safe_log import get_logger, log_event
from .stt_bridge import MappedResult, ResultBatch, SpeechToTextBridge


from medscribe.domain.enums import Language  # noqa: E402  (read-only reuse)
from medscribe.domain.voice import Provenance, VoiceSegment, clean_text, detect_language  # noqa: E402
from medscribe.ports.speech_to_text import SttResult  # noqa: E402

OVERLAP_MIN_MS = 90            # voiced audio of another track inside the utterance that counts as overlap (provisional: three frames)
DEFER_LIMIT_MS = 5_000         # how long a candidate waits for the other track's audio of its window
MAX_DEFERRED = 256
COVERAGE_SLACK_MS = 60         # the other track's audio may be this much short of the window and still count as covering it

_log = get_logger("medscribe_livekit.utterances")


@dataclass
class AssemblerCounts:
    batches: int = 0
    results_seen: int = 0
    rejected: Dict[str, int] = field(default_factory=dict)       # code -> count
    submitted: int = 0
    stale_epoch: int = 0
    deferred: int = 0
    deferred_dropped_at_stop: int = 0
    overlap: int = 0
    overlap_unmeasured: int = 0
    unresolved_source: int = 0
    evidence_attached: int = 0
    evidence_absent: int = 0
    evidence_refused: int = 0
    evidence_errors: int = 0
    events: List[dict] = field(default_factory=list)            # codes and counts only


@dataclass
class _Waiting:
    source: SourceRef
    epoch: int
    start_ms: int
    end_ms: int
    voiced_ms: int
    text: str = field(repr=False)
    since_ms: int = 0
    result_id: Optional[str] = None
    stream_no: int = 0


class EvidenceRefused(Exception):
    """``attach_evidence`` refused: a short code only."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class UtteranceAssembler:
    def __init__(self, *, session_ref: str, gate: InMemoryConsentGate, directory: InMemoryParticipantDirectory, pipeline: CommitPipeline,
                 now_ms: Callable[[], int], overlap_min_ms: int = OVERLAP_MIN_MS, defer_limit_ms: int = DEFER_LIMIT_MS,
                 max_deferred: int = MAX_DEFERRED) -> None:
        self.session_ref, self.gate, self.directory, self.pipeline, self.now_ms = session_ref, gate, directory, pipeline, now_ms
        self.overlap_min_ms, self.defer_limit_ms, self.max_deferred = overlap_min_ms, defer_limit_ms, max_deferred
        self.counts = AssemblerCounts()
        self._bridge: Optional[SpeechToTextBridge] = None
        self._provenance: Dict[str, object] = dict(provider="poc_unattached", model=None, synthetic=True)   # until attach(): marked synthetic
        self._lock = threading.Lock()
        self._seq = itertools.count(1)
        self._waiting: List[_Waiting] = []
        self._min_epoch = 0
        self._measurer = None
        self._ledger: Optional[EvidenceLedger] = None
        gate.on_stop(self._on_stop)

    def attach(self, bridge: SpeechToTextBridge) -> None:
        """Take the bridge's results, and its record of when each track was voiced (for the overlap check)."""
        self._bridge = bridge
        port = bridge.port
        self._provenance = dict(provider=getattr(port, "provider_name", None), model=getattr(port, "model_name", None),
                                synthetic=bool(getattr(port, "synthetic", False)) or bridge.deployment == "simulated")
        bridge.sink = self.accept

    def attach_evidence(self, measurer, ledger: EvidenceLedger) -> None:
        """Give resolved candidates acoustic evidence (WP4). Refused, changing nothing, unless every safeguard holds:
        the bridge is attached; a SYNTHETIC measurer only with a ``simulated`` bridge (simulated evidence can never sit on real transcripts); the
        ledger is this session's and is the store the pipeline commits through (so the record commits with the line and every stored attribution
        carries ``synthetic_evidence``)."""
        if self._bridge is None:
            raise EvidenceRefused("bridge_not_attached")
        declared = getattr(measurer, "synthetic", None)
        if not isinstance(declared, bool) or not callable(getattr(measurer, "measure", None)):
            raise EvidenceRefused("evidence_source_undeclared")
        if declared and self._bridge.deployment != "simulated":
            raise EvidenceRefused("synthetic_evidence_needs_simulated_stt")
        if not isinstance(ledger, EvidenceLedger) or ledger.session_ref != self.session_ref:
            raise EvidenceRefused("ledger_not_for_this_session")
        store = getattr(self.pipeline, "_store", None)
        if not isinstance(store, EvidenceBackedStore) or store.ledger is not ledger:
            raise EvidenceRefused("store_not_evidence_backed")
        self._measurer, self._ledger = measurer, ledger

    # ------------------------------------------------------------------ the bridge's sink
    def accept(self, batch: ResultBatch) -> None:
        self.counts.batches += 1
        ready: List[Tuple[_Waiting, bool, bool]] = []
        for item in batch.items:
            self.counts.results_seen += 1
            text = self._check(item)
            if text is None:
                continue
            w = _Waiting(batch.source, batch.epoch, item.start_ms, item.end_ms, item.voiced_ms, text, self.now_ms(),
                         safe_id(getattr(item.result, "result_id", None)), int(batch.stream_no))
            verdict = self._overlap(w, final=False)
            if verdict is None:
                with self._lock:
                    if w.epoch < self._min_epoch:
                        self.counts.stale_epoch += 1
                        continue
                    if len(self._waiting) < self.max_deferred:
                        self._waiting.append(w)
                        self.counts.deferred += 1
                        continue
                verdict = (True, True)                            # no room to wait: the overlap is unmeasured, which ends it unknown
            ready.append((w, *verdict))
        for w, overlap, unmeasured in ready:
            self._submit(w, overlap, unmeasured)

    def advance(self) -> int:
        """Submit every waiting candidate whose overlap can now be decided (or has waited long enough). Returns how many were submitted."""
        with self._lock:
            waiting, self._waiting = self._waiting, []
        keep: List[_Waiting] = []
        ready: List[Tuple[_Waiting, bool, bool]] = []
        for w in waiting:
            verdict = self._overlap(w, final=self.now_ms() - w.since_ms >= self.defer_limit_ms)
            if verdict is None:
                keep.append(w)
            else:
                ready.append((w, *verdict))
        with self._lock:
            self._waiting = [w for w in keep if w.epoch >= self._min_epoch] + self._waiting
        for w, overlap, unmeasured in ready:
            self._submit(w, overlap, unmeasured)
        return len(ready)

    def waiting_count(self) -> int:
        with self._lock:
            return len(self._waiting)

    def waiting_for(self, src: SourceRef, epoch: Optional[int] = None) -> int:
        """WP5: how many candidates of ``src`` (of ``epoch`` when given) still wait for an overlap decision. A number only."""
        with self._lock:
            return sum(1 for w in self._waiting if w.source == src and (epoch is None or w.epoch == epoch))

    # ------------------------------------------------------------------ checks (the component's, read-only)
    def _reject(self, code: str) -> None:
        with self._lock:
            self.counts.rejected[code] = self.counts.rejected.get(code, 0) + 1

    def _check(self, item: object) -> Optional[str]:
        if not isinstance(item, MappedResult) or not isinstance(item.result, SttResult):
            self._reject("not_a_result")
            return None
        r = item.result
        if not r.is_final:
            self._reject("partial")                               # shown at most, never stored or used
            return None
        if not (0 <= item.start_ms < item.end_ms):
            self._reject("bad_times")
            return None
        try:
            text = clean_text(r.text)
            language = r.language if r.language not in (None, Language.AUTO) else detect_language(text)
            VoiceSegment(seq=1, text=text, original_text=text, speaker_label=None, start_ms=item.start_ms, end_ms=item.end_ms, language=language,
                         asr_confidence=r.confidence, provenance=Provenance(result_id=r.result_id, **self._provenance))
        except (ValidationError, ValueError, TypeError, AttributeError):
            self._reject("invalid_segment")
            return None
        return text

    # ------------------------------------------------------------------ the owner: only the directory
    def _owner(self, src: SourceRef, start_ms: int, end_ms: int) -> TrackOwnership:
        first = self.directory.resolve(src, start_ms)
        last = self.directory.resolve(src, max(start_ms, end_ms - 1))
        if isinstance(first, ResolvedOwner) and isinstance(last, ResolvedOwner) and (first.participant_seq, first.track_seq) == (
                last.participant_seq, last.track_seq):
            return first
        return first if isinstance(first, UnresolvedSource) else last if isinstance(last, UnresolvedSource) else UnresolvedSource(src, "unknown_identity")

    # ------------------------------------------------------------------ overlap with the other tracks (timing only)
    def _overlap(self, w: _Waiting, *, final: bool) -> Optional[Tuple[bool, bool]]:
        """(overlap, unmeasured), or None when it cannot be decided yet."""
        bridge = self._bridge
        if bridge is None:
            return (False, False)
        length = w.end_ms - w.start_ms
        for other in bridge.tracks(w.epoch):
            if other == w.source:
                continue
            acts = bridge.activity(other, w.epoch) or []
            known_until = max((b for _, b, _ in acts), default=None)
            if known_until is None or known_until < w.end_ms:
                if not final:
                    return None
                return (True, True)
            covered = voiced = 0.0
            for a, b, v in acts:
                inter = min(b, w.end_ms) - max(a, w.start_ms)
                if inter > 0:
                    covered += inter
                    voiced += v * inter / (b - a)
            if covered < length - COVERAGE_SLACK_MS:
                return (True, True)                               # a gap in the other track's audio here: cannot be shown to be clear
            if voiced >= self.overlap_min_ms:
                return (True, False)
        return (False, False)

    # ------------------------------------------------------------------ out
    def _submit(self, w: _Waiting, overlap: bool, unmeasured: bool) -> None:
        with self._lock:
            if w.epoch < self._min_epoch:
                self.counts.stale_epoch += 1
                return
            seq = next(self._seq)
        source = self._owner(w.source, w.start_ms, w.end_ms)
        evidence, leakage = self._evidence(seq, w, source, overlap, unmeasured)
        c = UtteranceCandidate(seq, w.epoch, source, w.start_ms, w.end_ms, w.voiced_ms, w.text, evidence=evidence, leakage=leakage, overlap=overlap,
                               second_device=False)
        self.pipeline.submit(c)                                   # outside this lock: the pipeline asks the gate
        with self._lock:
            self.counts.submitted += 1
            self.counts.overlap += int(overlap)
            self.counts.overlap_unmeasured += int(unmeasured)
            self.counts.unresolved_source += int(isinstance(source, UnresolvedSource))
        log_event(_log, "utterance_submitted", epoch=w.epoch, utterance_seq=seq, start_ms=w.start_ms, end_ms=w.end_ms,
                  status="overlap" if overlap else "clear")

    # ------------------------------------------------------------------ acoustic evidence (WP4; only with attach_evidence)
    def _evidence(self, seq: int, w: _Waiting, source: TrackOwnership, overlap: bool, unmeasured: bool) -> Tuple[Optional[object], Optional[object]]:
        """(VoiceEvidence, LeakageMatch) for a RESOLVED candidate, or (None, None). No gate call and no assembler lock is held here. Anything that
        goes wrong means no evidence, which ends the candidate ``unknown``; it never raises into the bridge's sink."""
        measurer, ledger, bridge = self._measurer, self._ledger, self._bridge
        if measurer is None or ledger is None or bridge is None or not isinstance(source, ResolvedOwner):
            return None, None
        try:
            m = measurer.measure(source=w.source, epoch=w.epoch, start_ms=w.start_ms, end_ms=w.end_ms, overlap=overlap and not unmeasured)
            if m is None:
                with self._lock:
                    self.counts.evidence_absent += 1
                return None, None
            ev, lk = m.evidence, m.leakage
            ok = ledger.reserve(
                utterance_seq=seq, epoch=w.epoch, start_ms=w.start_ms, end_ms=w.end_ms, text=w.text,
                track=TrackInfo(source.participant_seq, source.track_seq, source.role),
                stt=SttInfo(safe_id(self._provenance.get("provider")), safe_id(self._provenance.get("model")), bridge.deployment,
                            bool(self._provenance.get("synthetic")), w.result_id, w.stream_no),
                audio=AudioInfo(m.covered_ms, m.voiced_ms, m.gap_ms),
                measures=MeasureInfo(m.model, m.synthetic, ev.measured_ms if ev is not None else 0,
                                     getattr(ev, "doctor", None), getattr(ev, "patient", None), getattr(ev, "head_doctor", None),
                                     getattr(ev, "head_patient", None), getattr(ev, "tail_doctor", None), getattr(ev, "tail_patient", None),
                                     overlap and not unmeasured, getattr(lk, "correlation", None), getattr(lk, "lag_ms", None),
                                     getattr(lk, "level_gap_db", None), tuple(c for c in m.codes if isinstance(c, str))))
        except Exception:  # noqa: BLE001 - a measurer or ledger fault: no evidence, never a guess
            with self._lock:
                self.counts.evidence_errors += 1
            return None, None
        with self._lock:
            if ok:
                self.counts.evidence_attached += 1
            else:
                self.counts.evidence_refused += 1
        return (ev, lk) if ok else (None, None)

    # ------------------------------------------------------------------ a stop (gate listener: under the gate's lock, any thread)
    def _on_stop(self, notice: StopNotice) -> int:
        with self._lock:
            self._min_epoch = max(self._min_epoch, notice.new_epoch)
            n = len(self._waiting)
            self._waiting.clear()
            self.counts.deferred_dropped_at_stop += n
            self.counts.events.append({"event": "assembler_stopped", "reason": notice.reason, "dropped": n})
        return n
