"""In-memory store shaped like the design's section 2 tables, with the same keys enforced in code (Phase 0 has no SQL Server).

It enforces exactly the rules the Phase 1 constraints are meant to enforce, so test R1 can later run unchanged against a disposable database:
* every child row carries tenant_id and patient_id, and every link is checked on the full composite key (no cross-tenant, cross-session or
  cross-patient link can be made);
* at most one OPEN clinical session per appointment; closed, reviewed and failed sessions never block a new one;
* utterance text and speaker attribution are append-only: a correction is a new row, the first row never changes.

Transcript text is PHI: it is never in a repr.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Dict, List, Literal, Optional, Tuple

from .contracts import Attribution

SessionStatus = Literal["open", "closed", "reviewed", "failed"]


class ConstraintViolation(Exception):
    """A row the Phase 1 constraints would refuse. The message names the constraint, never a value."""


@dataclass(frozen=True)
class SessionRow:
    tenant_id: str
    session_id: str
    patient_id: str
    appointment_ref: str
    status: SessionStatus


@dataclass(frozen=True)
class ParticipantRow:
    tenant_id: str
    session_id: str
    participant_seq: int
    role: Literal["doctor", "patient"]
    patient_id: str


@dataclass(frozen=True)
class TrackRow:
    tenant_id: str
    session_id: str
    participant_seq: int
    track_seq: int
    patient_id: str
    published_ms: int


@dataclass(frozen=True)
class UtteranceRow:
    tenant_id: str
    session_id: str
    utterance_seq: int
    patient_id: str
    source_participant_seq: Optional[int]
    source_track_seq: Optional[int]
    start_ms: int
    end_ms: int
    epoch: int
    text: str = field(repr=False)


@dataclass(frozen=True)
class AttributionRow:
    tenant_id: str
    session_id: str
    utterance_seq: int
    attribution_seq: int
    patient_id: str
    status: str
    participant_seq: Optional[int]
    role: Optional[str]
    method: Optional[str]
    reason: Optional[str]
    provisional_score: Optional[float]
    evidence_codes: Tuple[str, ...]
    decided_by: str                       # "engine:<version>" or an opaque doctor ref


@dataclass(frozen=True)
class TextRevisionRow:
    tenant_id: str
    session_id: str
    utterance_seq: int
    revision_seq: int
    patient_id: str
    revised_by: str
    text: str = field(repr=False)


@dataclass(frozen=True)
class NoteRow:
    tenant_id: str
    note_id: str
    patient_id: str
    source_session_id: Optional[str]


@dataclass(frozen=True)
class NoteSegmentRow:
    tenant_id: str
    note_id: str
    segment_id: int
    patient_id: str
    source_session_id: Optional[str]
    source_utterance_seq: Optional[int]


@dataclass(frozen=True)
class StatementSourceRow:
    tenant_id: str
    note_id: str
    version: int
    statement_id: str
    segment_id: int
    patient_id: str


class InMemoryClinicalStore:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.sessions: Dict[Tuple[str, str], SessionRow] = {}
        self.participants: Dict[Tuple[str, str, int], ParticipantRow] = {}
        self.tracks: Dict[Tuple[str, str, int, int], TrackRow] = {}
        self.utterances: Dict[Tuple[str, str, int], UtteranceRow] = {}
        self.attributions: Dict[Tuple[str, str, int, int], AttributionRow] = {}
        self.text_revisions: Dict[Tuple[str, str, int, int], TextRevisionRow] = {}
        self.notes: Dict[Tuple[str, str], NoteRow] = {}
        self.note_versions: set[Tuple[str, str, int]] = set()
        self.note_segments: Dict[Tuple[str, str, int], NoteSegmentRow] = {}
        self.statement_sources: Dict[Tuple[str, str, int, str, int], StatementSourceRow] = {}

    # --- sessions ---
    def open_session(self, tenant_id: str, session_id: str, patient_id: str, appointment_ref: str) -> SessionRow:
        with self._lock:
            if (tenant_id, session_id) in self.sessions:
                raise ConstraintViolation("pk_voice_session")
            for s in self.sessions.values():
                # the filtered unique index: (tenant_id, appointment_ref) WHERE status = 'open'
                if s.tenant_id == tenant_id and s.appointment_ref == appointment_ref and s.status == "open":
                    raise ConstraintViolation("ux_voice_session_open_appointment")
            row = SessionRow(tenant_id, session_id, patient_id, appointment_ref, "open")
            self.sessions[(tenant_id, session_id)] = row
            return row

    def set_session_status(self, tenant_id: str, session_id: str, status: SessionStatus) -> SessionRow:
        with self._lock:
            row = self._session(tenant_id, session_id)
            if status == "open":
                for s in self.sessions.values():
                    if s is not row and s.tenant_id == tenant_id and s.appointment_ref == row.appointment_ref and s.status == "open":
                        raise ConstraintViolation("ux_voice_session_open_appointment")
            new = SessionRow(row.tenant_id, row.session_id, row.patient_id, row.appointment_ref, status)
            self.sessions[(tenant_id, session_id)] = new
            return new

    def _session(self, tenant_id: str, session_id: str) -> SessionRow:
        row = self.sessions.get((tenant_id, session_id))
        if row is None:
            raise ConstraintViolation("fk_session")
        return row

    # --- participants and tracks ---
    def add_participant(self, tenant_id: str, session_id: str, participant_seq: int, role: str, patient_id: str) -> None:
        with self._lock:
            s = self._session(tenant_id, session_id)
            if s.patient_id != patient_id:
                raise ConstraintViolation("fk_participant_session_patient")
            key = (tenant_id, session_id, participant_seq)
            if key in self.participants:
                raise ConstraintViolation("pk_voice_participant")
            self.participants[key] = ParticipantRow(tenant_id, session_id, participant_seq, role, patient_id)  # type: ignore[arg-type]

    def add_track(self, tenant_id: str, session_id: str, participant_seq: int, track_seq: int, patient_id: str, published_ms: int) -> None:
        with self._lock:
            p = self.participants.get((tenant_id, session_id, participant_seq))
            if p is None or p.patient_id != patient_id:
                raise ConstraintViolation("fk_participant_track_participant")
            key = (tenant_id, session_id, participant_seq, track_seq)
            if key in self.tracks:
                raise ConstraintViolation("pk_voice_participant_track")
            self.tracks[key] = TrackRow(tenant_id, session_id, participant_seq, track_seq, patient_id, published_ms)

    # --- utterances (called only inside ConsentGate.try_commit) ---
    def add_utterance(self, row: UtteranceRow, first: Attribution) -> None:
        with self._lock:
            s = self._session(row.tenant_id, row.session_id)
            if s.patient_id != row.patient_id:
                raise ConstraintViolation("fk_utterance_session_patient")
            if s.status != "open":
                raise ConstraintViolation("ck_utterance_session_open")
            if (row.source_participant_seq is None) != (row.source_track_seq is None):
                raise ConstraintViolation("ck_utterance_source")
            if row.source_participant_seq is not None and (row.tenant_id, row.session_id, row.source_participant_seq, row.source_track_seq) not in self.tracks:
                raise ConstraintViolation("fk_utterance_track")
            key = (row.tenant_id, row.session_id, row.utterance_seq)
            if key in self.utterances:
                raise ConstraintViolation("pk_voice_utterance")
            if first.utterance_seq != row.utterance_seq:
                raise ConstraintViolation("fk_attribution_utterance")
            self._check_attribution_participant(row.tenant_id, row.session_id, row.patient_id, first.participant_seq, first.role)
            self.utterances[key] = row
            self._append_attribution(row.tenant_id, row.session_id, row.utterance_seq, row.patient_id, first, f"engine:{first.engine_version}")

    def correct_attribution(self, tenant_id: str, session_id: str, utterance_seq: int, patient_id: str, decision: Attribution, doctor_ref: str) -> AttributionRow:
        """The doctor's correction: a NEW attribution row. Earlier rows and the text are never changed."""
        with self._lock:
            u = self.utterances.get((tenant_id, session_id, utterance_seq))
            if u is None or u.patient_id != patient_id:
                raise ConstraintViolation("fk_attribution_utterance")
            if decision.method != "doctor_review":
                raise ConstraintViolation("ck_attribution_correction_method")
            self._check_attribution_participant(tenant_id, session_id, patient_id, decision.participant_seq, decision.role)
            return self._append_attribution(tenant_id, session_id, utterance_seq, patient_id, decision, doctor_ref)

    def _check_attribution_participant(self, tenant_id: str, session_id: str, patient_id: str, participant_seq: Optional[int], role: Optional[str]) -> None:
        if participant_seq is None:
            return
        p = self.participants.get((tenant_id, session_id, participant_seq))
        if p is None or p.patient_id != patient_id or p.role != role:
            raise ConstraintViolation("fk_attribution_participant")

    def _append_attribution(self, tenant_id: str, session_id: str, utterance_seq: int, patient_id: str, a: Attribution, by: str) -> AttributionRow:
        seq = 1 + max((k[3] for k in self.attributions if k[:3] == (tenant_id, session_id, utterance_seq)), default=0)
        row = AttributionRow(tenant_id, session_id, utterance_seq, seq, patient_id, a.status, a.participant_seq, a.role, a.method, a.reason,
                             a.provisional_score, a.evidence_codes, by)
        self.attributions[(tenant_id, session_id, utterance_seq, seq)] = row
        return row

    def revise_text(self, tenant_id: str, session_id: str, utterance_seq: int, patient_id: str, text: str, by: str) -> TextRevisionRow:
        with self._lock:
            u = self.utterances.get((tenant_id, session_id, utterance_seq))
            if u is None or u.patient_id != patient_id:
                raise ConstraintViolation("fk_text_revision_utterance")
            seq = 1 + max((k[3] for k in self.text_revisions if k[:3] == (tenant_id, session_id, utterance_seq)), default=0)
            row = TextRevisionRow(tenant_id, session_id, utterance_seq, seq, patient_id, by, text)
            self.text_revisions[(tenant_id, session_id, utterance_seq, seq)] = row
            return row

    def attribution_history(self, tenant_id: str, session_id: str, utterance_seq: int) -> List[AttributionRow]:
        with self._lock:
            return [self.attributions[k] for k in sorted(k for k in self.attributions if k[:3] == (tenant_id, session_id, utterance_seq))]

    def current_text(self, tenant_id: str, session_id: str, utterance_seq: int) -> str:
        with self._lock:
            revs = sorted(k for k in self.text_revisions if k[:3] == (tenant_id, session_id, utterance_seq))
            return self.text_revisions[revs[-1]].text if revs else self.utterances[(tenant_id, session_id, utterance_seq)].text

    # --- notes and citations ---
    def add_note(self, tenant_id: str, note_id: str, patient_id: str, source_session_id: Optional[str]) -> None:
        with self._lock:
            if (tenant_id, note_id) in self.notes:
                raise ConstraintViolation("pk_cn_note")
            if source_session_id is not None:
                s = self.sessions.get((tenant_id, source_session_id))
                if s is None or s.patient_id != patient_id:
                    raise ConstraintViolation("fk_cn_note_session")
            self.notes[(tenant_id, note_id)] = NoteRow(tenant_id, note_id, patient_id, source_session_id)
            self.note_versions.add((tenant_id, note_id, 1))

    def add_note_segment(self, row: NoteSegmentRow) -> None:
        with self._lock:
            note = self.notes.get((row.tenant_id, row.note_id))
            # fk_cn_note_segment_note_session: (tenant_id, note_id, source_session_id, patient_id) -> cn.note
            if note is None or note.patient_id != row.patient_id:
                raise ConstraintViolation("fk_cn_note_segment_note")
            if (row.source_session_id is None) != (row.source_utterance_seq is None):
                raise ConstraintViolation("ck_cn_note_segment_source")
            if row.source_session_id is not None:
                if row.source_session_id != note.source_session_id:
                    raise ConstraintViolation("fk_cn_note_segment_note_session")
                u = self.utterances.get((row.tenant_id, row.source_session_id, row.source_utterance_seq))  # type: ignore[arg-type]
                # fk_cn_note_segment_utterance: (tenant_id, source_session_id, source_utterance_seq, patient_id) -> voice.utterance
                if u is None or u.patient_id != row.patient_id:
                    raise ConstraintViolation("fk_cn_note_segment_utterance")
            key = (row.tenant_id, row.note_id, row.segment_id)
            if key in self.note_segments:
                raise ConstraintViolation("pk_cn_note_segment")
            self.note_segments[key] = row

    def add_statement_source(self, row: StatementSourceRow) -> None:
        with self._lock:
            if (row.tenant_id, row.note_id, row.version) not in self.note_versions:
                raise ConstraintViolation("fk_cn_nss_version")
            if (row.tenant_id, row.note_id, row.segment_id) not in self.note_segments:
                raise ConstraintViolation("fk_cn_nss_segment")
            note = self.notes.get((row.tenant_id, row.note_id))
            if note is None or note.patient_id != row.patient_id:
                raise ConstraintViolation("fk_cn_nss_note")
            key = (row.tenant_id, row.note_id, row.version, row.statement_id, row.segment_id)
            if key in self.statement_sources:
                raise ConstraintViolation("pk_cn_note_statement_source")
            self.statement_sources[key] = row
