"""The consent-gated transcript of a consultation in SQL Server (MedMind integration, 2026-12-07). APPEND-ONLY.

Only the Clinical Notes agent writes here, and only lines that its consent gate committed while BOTH consents were active (the agent never hands this
module anything else). The doctor reads them and may CORRECT a speaker or the text: a correction is a NEW row (history is never overwritten, as in the
tested engine). Nothing is deleted by the application.

    consultation_transcript_lines   one row per committed utterance (text = PHI, nvarchar(max)) with its FIRST attribution, never changed.
    consultation_transcript_edits   the doctor's corrections: speaker (role) or text, append-only, newest wins when read.
    consultation_transcript_status  one row per session: completeness (codes only) and the consent stops recorded by the agent.

Exact ids: the session reference is validated before any query (SQL Server's = ignores trailing blanks). No method here logs text, ids or names.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence

from sqlalchemy import BigInteger, Boolean, Column, DateTime, Integer, MetaData, PrimaryKeyConstraint, Table, Unicode, func, insert, select
from sqlalchemy.orm import Session

transcript_metadata = MetaData()        # mappings of existing tables; keys and checks live in the database (consultation_transcript_edits also has
                                        # legacy_actor_doctor_id, an IDENTITY the database fills by itself)
SESSION_REF = re.compile(r"cs-[0-9a-f]{20}")
ROLES = ("doctor", "patient")
MIXED = "mixed"                         # the doctor's decision "two people speak in this line": nobody is named, and it can never support clinician content
EDIT_ROLES = ROLES + (MIXED,)

consultation_transcript_lines = Table(
    "consultation_transcript_lines", transcript_metadata,
    Column("consultation_session_id", Integer, nullable=False),
    Column("utterance_seq", Integer, nullable=False),
    Column("epoch", Integer, nullable=False),
    Column("start_ms", BigInteger, nullable=False),
    Column("end_ms", BigInteger, nullable=False),
    Column("text", Unicode(), nullable=False),                          # PHI
    Column("status", Unicode(12), nullable=False),                      # attributed | unknown (the agent's first decision)
    Column("role", Unicode(10), nullable=True),
    Column("method", Unicode(24), nullable=True),                       # track_owner | track_voice_checked
    Column("reason", Unicode(32), nullable=True),
    Column("evidence_codes", Unicode(200), nullable=False),             # comma-separated codes
    Column("stored_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("consultation_session_id", "utterance_seq", name="pk_consultation_transcript_lines"),
    schema="clinical_notes",
    implicit_returning=False,
)

consultation_transcript_edits = Table(
    "consultation_transcript_edits", transcript_metadata,
    Column("consultation_session_id", Integer, nullable=False),
    Column("utterance_seq", Integer, nullable=False),
    Column("edit_seq", Integer, nullable=False),
    Column("doctor_id", Integer, nullable=False),
    Column("role", Unicode(10), nullable=True),                         # the doctor's speaker decision (NULL: unchanged)
    Column("text", Unicode(), nullable=True),                           # PHI: the doctor's corrected text (NULL: unchanged)
    Column("edited_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("consultation_session_id", "utterance_seq", "edit_seq", name="pk_consultation_transcript_edits"),
    schema="clinical_notes",
    implicit_returning=False,
)

consultation_transcript_status = Table(
    "consultation_transcript_status", transcript_metadata,
    Column("consultation_session_id", Integer, nullable=False),
    Column("potentially_incomplete", Boolean, nullable=False),
    Column("reasons", Unicode(400), nullable=False),                    # codes only
    Column("stops_json", Unicode(2000), nullable=False),                # [[reason code, cut_ms], ...]
    Column("reported_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("consultation_session_id", "reported_at", name="pk_consultation_transcript_status"),
    schema="clinical_notes",
    implicit_returning=False,
)

_CODE = re.compile(r"[a-z0-9_]{1,40}")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class StoredLine:
    utterance_seq: int
    epoch: int
    start_ms: int
    end_ms: int
    status: str
    role: Optional[str]
    method: Optional[str]
    reason: Optional[str]
    evidence_codes: tuple
    text: str = field(repr=False)
    speaker_confirmed_by_doctor: bool = False
    text_edited: bool = False


class TranscriptRefused(Exception):
    """A short public code only."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class TranscriptRepository:
    """SQL access only; nothing commits here (the caller owns the transaction)."""

    def __init__(self, session: Session, *, clock=_utc_now) -> None:
        self.session, self._clock = session, clock

    # ---------------------------------------------------------------- agent side
    def last_seq(self, consultation_session_id: int) -> int:
        """The highest stored utterance number (0: none). A new agent run continues after it: the engine numbers every run from 1."""
        c = consultation_transcript_lines.c
        return int(self.session.execute(select(func.max(c.utterance_seq)).where(c.consultation_session_id == consultation_session_id)).scalar() or 0)

    def append_lines(self, consultation_session_id: int, lines: Sequence[Any], *, seq_base: int = 0) -> int:
        """Insert lines the agent committed, numbered ``seq_base + utterance_seq``. The SAME line already stored (a retry after a lost answer) is
        skipped; a DIFFERENT line under a stored number is refused loudly (LINE_CONFLICT): speech is never dropped in silence."""
        if not isinstance(seq_base, int) or isinstance(seq_base, bool) or seq_base < 0:
            raise ValueError("seq_base must be a non-negative integer")
        c = consultation_transcript_lines.c
        have = {r.utterance_seq: r for r in self.session.execute(select(c.utterance_seq, c.start_ms, c.end_ms, c.text).where(
            c.consultation_session_id == consultation_session_id, c.utterance_seq > seq_base))} if lines else {}
        now, n = self._clock(), 0
        for line in lines:
            seq = seq_base + line.utterance_seq
            stored = have.get(seq)
            if stored is not None:
                if (int(stored.start_ms), int(stored.end_ms), stored.text) != (line.start_ms, line.end_ms, line.text):
                    raise TranscriptRefused("LINE_CONFLICT")
                continue
            codes = ",".join(x for x in line.evidence_codes if _CODE.fullmatch(x))[:200]
            self.session.execute(insert(consultation_transcript_lines).values(
                consultation_session_id=consultation_session_id, utterance_seq=seq, epoch=line.epoch, start_ms=line.start_ms,
                end_ms=line.end_ms, text=line.text, status=line.status, role=line.role, method=line.method, reason=line.reason,
                evidence_codes=codes, stored_at=now))
            n += 1
        return n

    def append_status(self, consultation_session_id: int, *, potentially_incomplete: bool, reasons: Sequence[str], stops: Sequence[Any]) -> None:
        clean = [r for r in reasons if _CODE.fullmatch(r)]
        s, at = consultation_transcript_status.c, self._clock()
        last = self.session.execute(select(func.max(s.reported_at)).where(s.consultation_session_id == consultation_session_id)).scalar()
        if last is not None:                                           # two reports in the same instant: the time is part of the key
            last = last if last.tzinfo is not None else last.replace(tzinfo=timezone.utc)
            at = max(at, last + timedelta(milliseconds=1))
        stops_json = json.dumps([[str(x[0]) if _CODE.fullmatch(str(x[0])) else "stop", int(x[1])] for x in list(stops)[-40:]])   # always valid JSON
        self.session.execute(insert(consultation_transcript_status).values(
            consultation_session_id=consultation_session_id, potentially_incomplete=bool(potentially_incomplete), reasons=",".join(clean)[:400],
            stops_json=stops_json, reported_at=at))

    # ---------------------------------------------------------------- doctor side
    def lines(self, consultation_session_id: int) -> list[StoredLine]:
        """The transcript as the doctor sees it: the agent's first decision, with the doctor's newest correction applied on top."""
        c, e = consultation_transcript_lines.c, consultation_transcript_edits.c
        rows = self.session.execute(select(consultation_transcript_lines).where(c.consultation_session_id == consultation_session_id)
                                    .order_by(c.start_ms, c.utterance_seq)).all()
        edits: dict[int, dict] = {}
        for r in self.session.execute(select(consultation_transcript_edits).where(e.consultation_session_id == consultation_session_id)
                                      .order_by(e.utterance_seq, e.edit_seq)):
            cur = edits.setdefault(r.utterance_seq, {"role": None, "text": None})
            if r.role is not None:
                cur["role"] = r.role
            if r.text is not None:
                cur["text"] = r.text
        out = []
        for r in rows:
            ed = edits.get(r.utterance_seq, {})
            if ed.get("role") == MIXED:                                # decided by the doctor: two speakers in one line, so nobody is named
                out.append(StoredLine(r.utterance_seq, r.epoch, r.start_ms, r.end_ms, "unknown", None, "doctor_review", "mixed_speakers",
                                      tuple(x for x in (r.evidence_codes or "").split(",") if x), ed.get("text") or r.text,
                                      speaker_confirmed_by_doctor=False, text_edited=bool(ed.get("text"))))
                continue
            role = ed.get("role") or r.role
            out.append(StoredLine(r.utterance_seq, r.epoch, r.start_ms, r.end_ms, "attributed" if role else r.status, role,
                                  "doctor_review" if ed.get("role") else r.method, None if role else r.reason,
                                  tuple(x for x in (r.evidence_codes or "").split(",") if x), ed.get("text") or r.text,
                                  speaker_confirmed_by_doctor=bool(ed.get("role")), text_edited=bool(ed.get("text"))))
        return out

    def correct(self, consultation_session_id: int, *, utterance_seq: int, doctor_id: int, role: Optional[str], text: Optional[str]) -> None:
        if role is None and text is None:
            raise TranscriptRefused("NOTHING_TO_CHANGE")
        if role is not None and role not in EDIT_ROLES:
            raise TranscriptRefused("INVALID_ROLE")
        if text is not None and not (1 <= len(text.strip()) <= 4000):
            raise TranscriptRefused("INVALID_TEXT")
        c, e = consultation_transcript_lines.c, consultation_transcript_edits.c
        if self.session.execute(select(c.utterance_seq).where(c.consultation_session_id == consultation_session_id, c.utterance_seq == utterance_seq)).first() is None:
            raise TranscriptRefused("LINE_NOT_FOUND")
        last = self.session.execute(select(func.max(e.edit_seq)).where(e.consultation_session_id == consultation_session_id,
                                                                       e.utterance_seq == utterance_seq)).scalar()
        self.session.execute(insert(consultation_transcript_edits).values(
            consultation_session_id=consultation_session_id, utterance_seq=utterance_seq, edit_seq=(last or 0) + 1, doctor_id=doctor_id, role=role,
            text=None if text is None else text.strip(), edited_at=self._clock()))

    def status(self, consultation_session_id: int) -> dict:
        """Completeness over EVERY agent run of the session: one incomplete run (a restart, a provider failure) makes the whole transcript potentially
        incomplete; a later clean run never hides it."""
        s = consultation_transcript_status.c
        rows = self.session.execute(select(consultation_transcript_status).where(s.consultation_session_id == consultation_session_id)
                                    .order_by(s.reported_at)).all()
        if not rows:
            return {"reported": False, "potentially_incomplete": None, "reasons": [], "stops": []}
        reasons: list[str] = []
        stops: list = []
        for r in rows:
            reasons.extend(x for x in r.reasons.split(",") if x and x not in reasons)
            stops.extend(json.loads(r.stops_json))
        return {"reported": True, "potentially_incomplete": any(bool(r.potentially_incomplete) for r in rows), "reasons": reasons, "stops": stops}
