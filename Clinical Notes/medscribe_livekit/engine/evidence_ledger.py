"""Evidence ledger (M4, work package 4c): a content-free record that ties each committed utterance to the evidence it was judged on.

A record names, for ONE utterance: the track and owner (from MedMind's grant), its session times, the speech-to-text result it came from (opaque
id, provider, model, deployment, stream number), how much audio was covered and voiced, the measures the attribution engine was given (numbers
only) with their model name and the flag ``synthetic``, the consent state at the moment of commit, the outcome that was stored, and a binding.
It holds no text, no audio, no feature vector, no MedMind id.

SIMULATED EVIDENCE. In WP4 every record is ``synthetic = True`` (see ``poc.voice_evidence``). Every attribution committed with a record also
carries the code ``synthetic_evidence``, so a stored line can never be read as a check of a real person's voice.

Lifecycle
  reserve  (assembler, before ``CommitPipeline.submit``)  -> a PENDING record, with its binding. It is not an evidence of anything yet.
  commit   (inside ``ConsentGate.try_commit``, through ``EvidenceBackedStore.add_utterance``) -> the record becomes COMMITTED, only after the store
           accepted the utterance. Prepare (can refuse), store write (can raise), finish (a dictionary move that cannot fail), in that order.
  stop     (gate listener, under the gate's lock) -> every PENDING record is dropped at once and later reservations of an ended epoch are refused.
           COMMITTED records stay, like the committed lines they belong to.
  sweep    a pending record older than ``pending_ttl_ms`` is dropped (its utterance was refused or dropped by the pipeline, which does not say so).

What this is NOT. It is an in-process, in-memory, ordered sequence under the gate's lock. It is not a database transaction and not durable: nothing
here survives the process, and no atomicity beyond the process is claimed. If the store raises, the record stays pending and the exception goes
on to the caller exactly as before (the pipeline's own behaviour is unchanged).

Fail-soft, never fail-open. The ledger refuses to let evidence it cannot vouch for decide anything: when an ATTRIBUTED line reaches the commit without
a matching pending record (expired, lost, wrong times, wrong text), it is committed as ``unknown`` (``insufficient_audio``, code
``evidence_record_missing`` or ``evidence_binding_mismatch``). A refusal never raises into the commit path.

The binding. ``binding`` is HMAC-SHA256, keyed with a random 32-byte key that this ledger creates when it is built, over the session, utterance
number, epoch, times and the utterance's text. The text itself is never kept: only its keyed digest, which cannot be guessed offline without the
key. The key lives in this process's memory only (a ``bytearray``), is never written, logged or returned, and is overwritten by ``close()``.
What that gives: while the ledger lives, ``verify`` can show that a committed line's text and times are the ones its evidence was measured for.
What it does not give: after ``close()`` or a restart the key is gone, so NO binding can be verified any more (and nothing is persisted that
could be). It is an integrity check against mix-ups inside a session, not a signature, not tamper-proof against someone who can read this
process's memory, and not a proof for a third party. Persisting or exporting verifiable records needs key management, which is not part of WP4.

Lock order: ``reserve``, ``prepare_commit`` and ``finish_commit`` take this ledger's lock only; none of them calls the gate under it. The commit
path runs under the gate's lock (gate -> ledger), as does the stop listener (gate -> ledger); the consent snapshot recorded at commit is read by
``EvidenceBackedStore`` BEFORE the ledger's lock is taken.
"""

from __future__ import annotations

import dataclasses
import hmac
import json
import re
import secrets
import threading
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from .consent_gate import InMemoryConsentGate, StopNotice
from .contracts import Attribution
from .safe_log import get_logger, log_event
from .store import UtteranceRow

RECORD_VERSION = 1
SYNTHETIC_CODE = "synthetic_evidence"
MAX_PENDING = 1_024
MAX_RECORDS = 20_000
PENDING_TTL_MS = 120_000

_log = get_logger("medscribe_livekit.evidence_ledger")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.:\-]{1,64}$")


def safe_id(value: object) -> Optional[str]:
    """An opaque id or name that is safe to keep (letters, digits and ``_ . : -``, at most 64 characters), else None."""
    return value if isinstance(value, str) and _SAFE_ID.fullmatch(value) else None


# ---------------------------------------------------------------------------------------------------------------- the record
@dataclass(frozen=True)
class TrackInfo:
    participant_seq: int
    track_seq: int
    role: str                                  # from MedMind's grant through the directory, never from audio or text


@dataclass(frozen=True)
class SttInfo:
    provider: Optional[str]
    model: Optional[str]
    deployment: str                            # "simulated" | "local"
    synthetic: bool
    result_id: Optional[str]                   # the adapter's opaque result id
    stream_no: int


@dataclass(frozen=True)
class AudioInfo:
    covered_ms: int
    voiced_ms: int
    gap_ms: int


@dataclass(frozen=True)
class MeasureInfo:
    model: str
    synthetic: bool
    measured_ms: int
    doctor: Optional[float]
    patient: Optional[float]
    head_doctor: Optional[float]
    head_patient: Optional[float]
    tail_doctor: Optional[float]
    tail_patient: Optional[float]
    overlap: bool
    leak_correlation: Optional[float]
    leak_lag_ms: Optional[int]
    leak_level_gap_db: Optional[float]
    codes: Tuple[str, ...]


@dataclass(frozen=True)
class ConsentInfo:
    state: str
    epoch: int
    capture_from_ms: Optional[int]
    watermark_ms: int


@dataclass(frozen=True)
class UtteranceEvidenceRecord:
    session_ref: str
    utterance_seq: int
    epoch: int
    start_ms: int
    end_ms: int
    track: TrackInfo
    stt: SttInfo
    audio: AudioInfo
    measures: MeasureInfo
    binding: str = field(repr=False)
    consent: Optional[ConsentInfo] = None           # set at commit
    outcome_status: Optional[str] = None            # what was stored: "attributed" | "unknown"
    outcome_reason: Optional[str] = None
    outcome_codes: Tuple[str, ...] = ()
    version: int = RECORD_VERSION

    def to_dict(self) -> dict:
        """Plain numbers, short codes and ids; JSON-ready. There is nothing else in a record to leave out."""
        return dataclasses.asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))


@dataclass
class LedgerCounts:
    reserved: int = 0
    refused: Dict[str, int] = field(default_factory=dict)
    committed: int = 0
    expired: int = 0
    dropped_at_stop: int = 0
    downgraded: Dict[str, int] = field(default_factory=dict)
    passed_through: int = 0
    verify_ok: int = 0
    verify_failed: int = 0
    events: List[dict] = field(default_factory=list)      # codes and counts only


@dataclass
class _Pending:
    record: UtteranceEvidenceRecord
    created_ms: int


@dataclass
class Prepared:
    """What ``prepare_commit`` decided: the attribution to store and the record to commit once the store accepted the utterance."""

    attribution: Attribution
    record: Optional[UtteranceEvidenceRecord]
    downgraded: Optional[str] = None


# ---------------------------------------------------------------------------------------------------------------- the ledger
class EvidenceLedger:
    def __init__(self, *, session_ref: str, gate: InMemoryConsentGate, now_ms: Callable[[], int], max_pending: int = MAX_PENDING,
                 max_records: int = MAX_RECORDS, pending_ttl_ms: int = PENDING_TTL_MS) -> None:
        if not (1 <= max_pending <= max_records and pending_ttl_ms > 0):
            raise ValueError("ledger settings out of range")
        self.session_ref, self.now_ms = session_ref, now_ms
        self.max_pending, self.max_records, self.pending_ttl_ms = max_pending, max_records, pending_ttl_ms
        self.counts = LedgerCounts()
        self._lock = threading.Lock()
        self._key: Optional[bytearray] = bytearray(secrets.token_bytes(32))     # per ledger (= per session), memory only, never exposed
        self._pending: Dict[int, _Pending] = {}
        self._records: Dict[int, UtteranceEvidenceRecord] = {}
        self._min_epoch = 0
        self._closed = False
        gate.on_stop(self._on_stop)

    # ------------------------------------------------------------------ the binding
    def _bind(self, seq: int, epoch: int, start_ms: int, end_ms: int, text: str) -> Optional[str]:
        """(lock held) HMAC over the identifying fields and the text. None when the key is gone."""
        if self._key is None:
            return None
        head = json.dumps([RECORD_VERSION, self.session_ref, seq, epoch, start_ms, end_ms], separators=(",", ":")).encode()
        body = text.encode("utf-8", "replace")
        msg = len(head).to_bytes(4, "big") + head + body
        return hmac.new(bytes(self._key), msg, "sha256").hexdigest()

    def verify(self, utterance_seq: int, text: str) -> bool:
        """True only when a COMMITTED record exists, the key is still alive, and the binding matches this text and these times. After
        ``close()`` (or in another process) this is always False: the key is gone."""
        with self._lock:
            rec = self._records.get(utterance_seq)
            expected = None if rec is None else self._bind(rec.utterance_seq, rec.epoch, rec.start_ms, rec.end_ms, text)
            ok = expected is not None and hmac.compare_digest(expected, rec.binding)
            if ok:
                self.counts.verify_ok += 1
            else:
                self.counts.verify_failed += 1
            return ok

    def key_alive(self) -> bool:
        with self._lock:
            return self._key is not None

    # ------------------------------------------------------------------ reserve (before the pipeline)
    def reserve(self, *, utterance_seq: int, epoch: int, start_ms: int, end_ms: int, text: str, track: TrackInfo, stt: SttInfo, audio: AudioInfo,
                measures: MeasureInfo) -> bool:
        """Hold the evidence of one utterance until it commits. False (and counted) when it cannot be held; the caller then submits the
        candidate WITHOUT evidence, which ends it ``unknown``."""
        with self._lock:
            refusal = self._refusal(utterance_seq, epoch)
            if refusal is None:
                binding = self._bind(utterance_seq, epoch, start_ms, end_ms, text)
                if binding is None:
                    refusal = "key_destroyed"
            if refusal is not None:
                self.counts.refused[refusal] = self.counts.refused.get(refusal, 0) + 1
                return False
            rec = UtteranceEvidenceRecord(self.session_ref, utterance_seq, epoch, start_ms, end_ms, track, stt, audio, measures, binding)
            self._pending[utterance_seq] = _Pending(rec, self.now_ms())
            self.counts.reserved += 1
            return True

    def _refusal(self, seq: int, epoch: int) -> Optional[str]:
        """(lock held)"""
        if self._closed:
            return "closed"
        if epoch < self._min_epoch:
            return "stale_epoch"
        self._sweep_locked()
        if seq in self._pending or seq in self._records:
            return "duplicate"
        if len(self._pending) >= self.max_pending:
            return "pending_full"
        if len(self._pending) + len(self._records) >= self.max_records:
            return "records_full"
        return None

    def _sweep_locked(self) -> None:
        horizon = self.now_ms() - self.pending_ttl_ms
        gone = [s for s, p in self._pending.items() if p.created_ms < horizon]
        for s in gone:
            del self._pending[s]
        self.counts.expired += len(gone)

    # ------------------------------------------------------------------ commit (inside the gate's compare-and-set)
    def prepare_commit(self, row: UtteranceRow, first: Attribution, consent: ConsentInfo) -> Prepared:
        """Decide what is stored for this utterance. Never raises for an evidence problem; changes nothing (the pending record stays pending)."""
        with self._lock:
            p = self._pending.get(row.utterance_seq)
            if p is None:
                if first.status == "attributed":
                    return self._downgrade(first, "evidence_record_missing")
                self.counts.passed_through += 1
                return Prepared(first, None)
            rec = p.record
            expected = self._bind(row.utterance_seq, row.epoch, row.start_ms, row.end_ms, row.text)
            same = (rec.epoch == row.epoch and rec.start_ms == row.start_ms and rec.end_ms == row.end_ms and expected is not None
                    and hmac.compare_digest(expected, rec.binding)
                    and (rec.track.participant_seq, rec.track.track_seq) == (row.source_participant_seq, row.source_track_seq))
            if not same:
                del self._pending[row.utterance_seq]
                if first.status == "attributed":
                    return self._downgrade(first, "evidence_binding_mismatch")
                self.counts.passed_through += 1
                return Prepared(first, None)
            codes = first.evidence_codes + ((SYNTHETIC_CODE,) if rec.measures.synthetic and SYNTHETIC_CODE not in first.evidence_codes else ())
            stored = dataclasses.replace(first, evidence_codes=codes)
            final = dataclasses.replace(rec, consent=consent, outcome_status=stored.status, outcome_reason=stored.reason,
                                        outcome_codes=stored.evidence_codes)
            return Prepared(stored, final)

    def _downgrade(self, first: Attribution, code: str) -> Prepared:
        """(lock held) An attributed line whose evidence cannot be vouched for is stored as unknown."""
        self.counts.downgraded[code] = self.counts.downgraded.get(code, 0) + 1
        unknown = Attribution(utterance_seq=first.utterance_seq, status="unknown", participant_seq=None, role=None,
                              source_participant_seq=first.source_participant_seq, source_track_seq=first.source_track_seq, method=None,
                              provisional_score=None, reason="insufficient_audio", evidence_codes=(code,), engine_version=first.engine_version)
        return Prepared(unknown, None, downgraded=code)

    def finish_commit(self, prepared: Prepared) -> None:
        """After the store accepted the utterance: pending -> committed. A dictionary move; it does not raise."""
        rec = prepared.record
        if rec is None:
            return
        with self._lock:
            self._pending.pop(rec.utterance_seq, None)
            self._records[rec.utterance_seq] = rec
            self.counts.committed += 1

    # ------------------------------------------------------------------ reading
    def get(self, utterance_seq: int) -> Optional[UtteranceEvidenceRecord]:
        with self._lock:
            return self._records.get(utterance_seq)

    def records(self) -> List[UtteranceEvidenceRecord]:
        with self._lock:
            return [self._records[k] for k in sorted(self._records)]

    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    # ------------------------------------------------------------------ end of the session / a stop
    def close(self) -> None:
        """End of the session: pending records are dropped and the key is overwritten and released. Committed records stay readable but can no
        longer be verified."""
        with self._lock:
            self._closed = True
            self._pending.clear()
            if self._key is not None:
                self._key[:] = bytes(len(self._key))
                self._key = None

    def _on_stop(self, notice: StopNotice) -> int:
        """(gate listener: under the gate's lock, any thread) Pending evidence of an epoch that has ended is gone before the stop returns."""
        with self._lock:
            self._min_epoch = max(self._min_epoch, notice.new_epoch)
            n = len(self._pending)
            self._pending.clear()
            self.counts.dropped_at_stop += n
            self.counts.events.append({"event": "ledger_stopped", "reason": notice.reason, "dropped": n})
        log_event(_log, "evidence_ledger_stopped", reason=notice.reason, dropped=n, new_epoch=notice.new_epoch)
        return 0


# ---------------------------------------------------------------------------------------------------------------- the store wrapper
class EvidenceBackedStore:
    """Stands in for the store inside ``CommitPipeline`` (which only calls ``add_utterance``). It runs inside the gate's compare-and-set.

    Order: (1) read the consent snapshot (the gate's lock is already held by ``try_commit`` and is re-entrant; no component lock is held),
    (2) ``ledger.prepare_commit``, (3) the real store's ``add_utterance`` (may raise: then nothing of the ledger has changed), (4)
    ``ledger.finish_commit``. Everything else is passed to the real store unchanged."""

    def __init__(self, store, ledger: EvidenceLedger, gate: InMemoryConsentGate) -> None:
        self._store, self.ledger, self._gate = store, ledger, gate

    def add_utterance(self, row: UtteranceRow, first: Attribution) -> None:
        snap = self._gate.snapshot(row.session_id)
        consent = ConsentInfo(snap.state, snap.epoch, snap.capture_from_ms, snap.watermark_ms)
        prepared = self.ledger.prepare_commit(row, first, consent)
        self._store.add_utterance(row, prepared.attribution)
        self.ledger.finish_commit(prepared)

    def __getattr__(self, name: str):
        return getattr(self._store, name)
