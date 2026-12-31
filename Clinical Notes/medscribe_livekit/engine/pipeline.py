"""The commit path: candidate -> attribution (pure) -> pending (memory only) -> ConsentGate.try_commit -> store.

Pending utterances are invisible to everything downstream. At a stop, the gate calls ``_on_stop`` under its own lock and every pending utterance
is dropped whole, including one that began before the withdrawal and including one that ended before T_cut but after the last confirmed check W
(consent for it was never confirmed by a check; stricter than the minimum, at most one check interval of speech).

Lock order: the gate's lock may be held while this pipeline's lock is taken (in ``_on_stop``), never the other way round. ``flush`` and ``submit``
therefore never call the gate while holding the pipeline's lock. (``submit`` used to; a stop on another thread could then wait for this lock
while submit waited for the gate's: a deadlock. ``tools/repro_pipeline_lock_order.py`` forces that interleaving.)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import List, Tuple

from .attribution import TrackAttributionEngine
from .consent_gate import InMemoryConsentGate, StopNotice
from .contracts import Attribution, Dropped, UtteranceCandidate
from .store import InMemoryClinicalStore, UtteranceRow


@dataclass
class Counts:
    submitted: int = 0
    leakage_dropped: int = 0
    committed: int = 0
    dropped_at_stop: int = 0
    dropped_stale_epoch: int = 0


class CommitPipeline:
    def __init__(self, tenant_id: str, session_id: str, patient_id: str, gate: InMemoryConsentGate, engine: TrackAttributionEngine,
                 store: InMemoryClinicalStore) -> None:
        self._tenant, self._session, self._patient = tenant_id, session_id, patient_id
        self._gate, self._engine, self._store = gate, engine, store
        self._lock = threading.Lock()
        self._pending: List[Tuple[UtteranceCandidate, Attribution]] = []
        self._min_epoch = 0            # raised by every stop: a candidate from an earlier epoch is never held (see submit)
        self.counts = Counts()
        gate.on_stop(self._on_stop)

    def submit(self, c: UtteranceCandidate) -> None:
        result = self._engine.attribute(c)
        # The gate is asked BEFORE this lock is taken (lock order, see the module docstring). A stop can still land between this read and the lock;
        # ``_min_epoch`` closes that window: the stop's listener raises it under this lock, so a candidate read as current but already ended is refused below.
        current = self._gate.snapshot(self._session).epoch
        with self._lock:
            self.counts.submitted += 1
            if isinstance(result, Dropped):
                self.counts.leakage_dropped += 1
                return
            if c.epoch != current or c.epoch < self._min_epoch:
                self.counts.dropped_stale_epoch += 1      # began in an epoch that has already ended
                return
            self._pending.append((c, result))

    def pending_count(self) -> int:
        with self._lock:
            return len(self._pending)

    def flush(self) -> int:
        """Commit every pending utterance the gate now allows, in order of end time. Returns how many were committed."""
        with self._lock:
            batch = sorted(self._pending, key=lambda p: (p[0].end_ms, p[0].utterance_seq))
        committed: List[int] = []
        stale: List[int] = []
        for c, a in batch:
            row = UtteranceRow(self._tenant, self._session, c.utterance_seq, self._patient, a.source_participant_seq, a.source_track_seq,
                               c.start_ms, c.end_ms, c.epoch, c.text)
            if self._gate.try_commit(self._session, c.epoch, c.start_ms, c.end_ms, lambda row=row, a=a: self._store.add_utterance(row, a)):
                committed.append(c.utterance_seq)
            elif c.epoch != self._gate.snapshot(self._session).epoch:
                stale.append(c.utterance_seq)
        with self._lock:
            gone = set(committed) | set(stale)
            self._pending = [p for p in self._pending if p[0].utterance_seq not in gone]
            self.counts.committed += len(committed)
            self.counts.dropped_stale_epoch += len(stale)
        return len(committed)

    def _on_stop(self, notice: StopNotice) -> int:
        with self._lock:
            self._min_epoch = max(self._min_epoch, notice.new_epoch)
            n = len(self._pending)
            self._pending.clear()
            self.counts.dropped_at_stop += n
            return n
