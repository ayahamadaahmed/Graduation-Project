"""B3: persistent storage of Clinical Notes SOAP drafts in the MedMind SQL Server database.               (2026-12-01, NOT YET WIRED TO ANY ROUTE)

It implements two interfaces that already exist and are already used by the review workflow, so nothing above it changes:
  * ``medscribe.ports.note_repository.NoteRepository`` (get / add / replace / replace_and_add, every change a compare-and-set on the note's
    revision) - the port's own docstring says "the real implementation belongs to the backend (SQL Server)";
  * the Clinical Notes Agent's link store (``add`` / ``get``), today ``InMemoryLinkStore``.

Security boundaries:
  * SCOPED TO ONE RESOLVED CONSULTATION. A store is built from a ``NoteScope`` made from the B1 ``ResolvedConsultation`` (tenant, provider, doctor,
    patient, appointment, optional encounter), i.e. from what the binding proved against the database for THIS request's verified doctor. The id
    columns are written from the scope, never from the note or a request. Every read and every write of a note, of its versions and of its link
    filters on ALL SIX, the encounter included and NULL-safe (a scope without an encounter sees only notes without one, and the reverse). A note
    whose references disagree with the scope is refused; a note of another tenant, doctor or consultation reads as "not found".
  * THE APPLICATION NEVER UPDATES A NOTE. ``clinical_notes.clinical_notes`` denies UPDATE and DELETE to it, so that table gets exactly one INSERT, when the
    doctor APPROVES. Until then a note exists only in ``clinical_note_versions``: every change (generated, edited, rejected, replaced, approved) is one more
    row there, whole and append-only, and the newest row is the note. An AI draft is therefore never in the clinical table at all. Notes that were in
    ``clinical_notes`` before are shown as they are and cannot be changed here.
  * A NOTE IS NEVER STORED WITHOUT ITS LINK (review corrections 2 and 3.1). A note may only be CREATED inside a creation unit: one database
    transaction that holds the note, its first version and its consultation link. It commits only when the WHOLE operation inside the unit has
    returned successfully and every note created in it has its link; any failure at any point - link refused, database error, an error after the
    link was written, process killed, a write error swallowed by a caller - leaves nothing at all. ``build_persistent_workflow`` runs
    ``start_draft`` (the only step that creates a note) inside such a unit, and holds its audit events until the unit ends: an "ok" reaches the
    audit log only after a successful commit, otherwise it is recorded as refused (``not_stored``). Edits and rejection change one note in one
    transaction as before.
  * EXACT IDENTIFIERS (review correction 3.2). SQL Server's = ignores trailing blanks even under a BIN2 collation, so no id reaches a query unless it
    is valid first: a note id is 1-64 of ``A-Z a-z 0-9 _ . : -`` (MedScribe makes ``note_<16 hex>``) and is compared case-sensitively; the tenant id
    must equal the scope's exactly (compared in Python). An invalid id reads as "not found" without a query; a record with one is never written.
  * APPROVAL IS OFF UNLESS THE DEPLOYMENT TURNS IT ON. A record in status ``approved`` is refused here unless ``allow_approved`` (passed only when
    CLINICAL_NOTES_APPROVAL_ENABLED is true). The table accepts ``approved`` only with a clinician as the last actor (never ``ai``).
  * NO CONTENT IN LOGS. This module logs nothing. Errors carry fixed messages only. The note content is PHI and lives only in ``record_json``,
    ``clinical_note_versions.version_json``. Encryption at rest is NOT provided or assumed here.
  * Consent is NOT this module's job: the workflow asks its consent probe before making or changing content, as it does today. B3 adds no probe that
    says yes (only the tests' synthetic ``FixedConsentProbe``).

SQL Server notes (``clinical_notes.clinical_notes`` exists already; ``clinical_note_versions`` is made by migrations/clinical_notes/cn2_2_EXECUTE.sql):
  * Row-level security: every session here acts for the verified doctor (``db_context``). A row the policy hides reads as "not found".
  * Text columns are ``Unicode`` so the mssql+pyodbc dialect binds them as NVARCHAR (``String`` binds as VARCHAR and would lose non-Latin text).
  * No statement uses OUTPUT (refused on a table with triggers) or the row count (hidden by SET NOCOUNT): a change is read back in its own transaction.
  * "One live note per consultation" is decided under a lock on the consultation's row; the existing index UX_clinical_notes_one_per_session keeps one
    APPROVED note per consultation in any case.
"""
from __future__ import annotations

import hashlib
import json
import re
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Callable, Iterator, Optional

from sqlalchemy import CHAR, CheckConstraint, Column, DateTime, Integer, MetaData, Table, Unicode, and_, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clinical_notes.entity_ids import entity_ref

note_metadata = MetaData()          # foreign keys to providers, doctors, patients, appointments, ehr_encounters live in the SQL migration (b3_*.sql)

# Stored without the approval switch. "approved" needs ``allow_approved`` as well.
LIVE_STATUSES = ("draft", "approved")
STORABLE_STATUSES = ("draft", "rejected", "regeneration_requested")

clinical_notes = Table(                                             # an EXISTING table: its keys, checks and scoped foreign keys live in the database
    "clinical_notes", note_metadata,
    Column("id", Integer, primary_key=True),                         # int IDENTITY: what the other tables' foreign keys name
    Column("tenant_id", Unicode(100), nullable=True),
    Column("note_id", Unicode(64), nullable=True),                   # the note's public id (note_...), always written by this code
    Column("provider_id", Integer, nullable=False),
    Column("doctor_id", Integer, nullable=False),
    Column("patient_id", Integer, nullable=False),
    Column("appointment_id", Integer, nullable=True),
    Column("encounter_id", Integer, nullable=True),
    Column("consultation_session_id", Integer, nullable=True),       # the consultation the note was made from
    Column("approved_by_doctor_id", Integer, nullable=True),         # written with status 'approved', never before
    Column("status", Unicode(30), nullable=False),                   # this code writes ``approved`` only
    Column("revision", Integer, nullable=False),
    Column("current_version", Integer, nullable=False),
    Column("content_sha256", CHAR(64), nullable=False),              # digest of the current version's SOAP (what the doctor sees); ASCII hex
    Column("record_sha256", CHAR(64), nullable=False),               # digest of record_json (integrity of the stored blob); ASCII hex
    Column("record_json", Unicode(), nullable=False),                # PHI: the whole NoteRecord. nvarchar(max). Never logged
    Column("supersedes", Unicode(64), nullable=True),
    Column("superseded_by", Unicode(64), nullable=True),
    Column("last_action", Unicode(40), nullable=False),              # the latest review event: generated | edited | rejected | ...
    Column("last_actor_kind", Unicode(20), nullable=False),          # ai | clinician
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    schema="clinical_notes",
    implicit_returning=False,                                        # no OUTPUT: the live table may have triggers
)

clinical_note_versions = Table(                                     # NEW, append-only (trigger): every state of every note, whole
    "clinical_note_versions", note_metadata,
    Column("consultation_session_id", Integer, primary_key=True, autoincrement=False),
    Column("note_id", Unicode(64), primary_key=True),
    Column("revision", Integer, primary_key=True, autoincrement=False),
    Column("provider_id", Integer, nullable=False),                  # provider and patient: what the row-level security of every note table compares
    Column("patient_id", Integer, nullable=False),
    Column("doctor_id", Integer, nullable=False),
    Column("version", Integer, nullable=False),                      # the SOAP version that is current in this revision
    Column("status", Unicode(30), nullable=False),
    Column("action", Unicode(40), nullable=False),                   # generated | edited | rejected | approved | ...
    Column("actor_kind", Unicode(20), nullable=False),               # ai | clinician
    Column("content_sha256", CHAR(64), nullable=False),              # digest of the current SOAP
    Column("record_sha256", CHAR(64), nullable=False),               # digest of record_json
    Column("record_json", Unicode(), nullable=False),                # PHI: the whole NoteRecord with all its SOAP versions
    Column("provenance_json", Unicode(), nullable=True),             # revision 1 only: how the note came from its consultation (codes, numbers, references: who
    Column("recorded_at", DateTime(timezone=True), nullable=False),  # was taken for whom and why, completeness, review reasons). No text
    CheckConstraint("revision >= 1 AND version >= 1", name="ck_clinical_note_versions_counters"),
    CheckConstraint("status IN ('draft', 'approved', 'rejected', 'regeneration_requested')", name="ck_clinical_note_versions_status"),
    CheckConstraint("actor_kind = 'clinician' OR (actor_kind = 'ai' AND revision = 1 AND status = 'draft')", name="ck_clinical_note_versions_actor"),
    CheckConstraint("(revision = 1 AND provenance_json IS NOT NULL) OR (revision > 1 AND provenance_json IS NULL)", name="ck_clinical_note_versions_provenance"),
    schema="clinical_notes",
    implicit_returning=False,
)
_v = clinical_note_versions.c


def lock_consultation(session: Session, consultation_session_id: Optional[int]) -> None:
    """Serialize what follows in this transaction on ONE consultation, so "check, then insert" cannot race. SQL Server: an update lock held to the end of the
    transaction; it needs SELECT only and changes nothing. Elsewhere (the tests' SQLite): a no-op write. A consultation this caller may not see: not found."""
    from app.clinical_notes.consultation_store import consultation_sessions as table

    seen = None
    if consultation_session_id is not None:
        if session.get_bind().dialect.name == "mssql":
            seen = session.execute(select(table.c.id).with_hint(table, "WITH (UPDLOCK, HOLDLOCK, ROWLOCK)", "mssql").where(table.c.id == consultation_session_id)).first()
        else:
            session.execute(update(table).where(table.c.id == consultation_session_id).values(change_token=table.c.change_token))
            seen = session.execute(select(table.c.id).where(table.c.id == consultation_session_id)).first()
    if seen is None:
        raise _refuse("NOT_FOUND", "Consultation not found.")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _eid(value: Any) -> int:
    """One spelling of a MedMind id: the integer key, or its canonical text (how a note carries its references). Anything else is refused."""
    return entity_ref(value)


def _text_id(value: Any, limit: int) -> bool:
    """A tenant id the database compares exactly: a non-empty printable string, no surrounding blanks (SQL Server ignores trailing ones)."""
    return isinstance(value, str) and 0 < len(value) <= limit and value == value.strip() and value.isprintable()


_NOTE_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def _note_id(value: Any) -> bool:
    """A note id: 1-64 characters of A-Z a-z 0-9 _ . : - (no blank anywhere, so SQL Server's padding rule cannot make two ids equal)."""
    return isinstance(value, str) and _NOTE_ID.fullmatch(value) is not None


# ------------------------------------------------------------------------------------------------ the scope
@dataclass(frozen=True)
class NoteScope:
    """The one consultation a store may touch, as the B1 binding proved it for this request's doctor. Holds identifiers only."""

    tenant_id: str
    provider_id: int
    doctor_id: int
    patient_id: int
    appointment_id: int
    encounter_id: Optional[int] = None
    consultation_session_id: Optional[int] = None      # written with a new note; not part of the read scope (the six ids above are)

    def __post_init__(self) -> None:
        if not _text_id(self.tenant_id, 100):
            raise ValueError("invalid tenant id")
        for name in ("provider_id", "doctor_id", "patient_id", "appointment_id"):
            object.__setattr__(self, name, _eid(getattr(self, name)))
        if self.encounter_id is not None:
            object.__setattr__(self, "encounter_id", _eid(self.encounter_id))

    def __repr__(self) -> str:
        return "NoteScope(<identifiers hidden>)"

    @classmethod
    def from_resolved(cls, resolved: Any, *, consultation_session_id: Optional[int] = None) -> "NoteScope":
        """From ``app.clinical_notes.binding.ResolvedConsultation`` - the only supported source of a scope outside tests."""
        return cls(tenant_id=str(resolved.tenant_id), provider_id=resolved.provider_ref, doctor_id=resolved.doctor_ref,
                   patient_id=resolved.patient_ref, appointment_id=resolved.appointment_ref, encounter_id=resolved.encounter_ref or None,
                   consultation_session_id=consultation_session_id)


def _in_scope(table: Table, scope: NoteScope):
    """All six identifiers of the consultation; the encounter compared NULL-safe."""
    c = table.c
    encounter = c.encounter_id.is_(None) if scope.encounter_id is None else c.encounter_id == scope.encounter_id
    return and_(c.tenant_id == scope.tenant_id, c.provider_id == scope.provider_id, c.doctor_id == scope.doctor_id,
                c.patient_id == scope.patient_id, c.appointment_id == scope.appointment_id, encounter)


def _same_encounter(ref: Any, scope: NoteScope) -> bool:
    return (ref is None and scope.encounter_id is None) or (ref is not None and scope.encounter_id is not None and _eid(ref) == scope.encounter_id)


def _errors():
    from medscribe.domain.enums import ErrorCode
    from medscribe.domain.errors import WorkflowError
    return ErrorCode, WorkflowError


def _refuse(code_name: str, message: str):
    ErrorCode, WorkflowError = _errors()
    return WorkflowError(getattr(ErrorCode, code_name), message)


# ------------------------------------------------------------------------------------------------ transactions and the creation unit
class _Unit:
    """One transaction shared by every store built on the same session factory, for the duration of ``creation_unit``."""

    def __init__(self, factory: Callable[[], Session]) -> None:
        self.factory = factory
        self.session: Optional[Session] = None
        self.created: set = set()          # (tenant_id, note_id) of notes inserted in this unit
        self.linked: set = set()           # ... and of those whose first revision was stored with its provenance
        self.pending: dict = {}            # (tenant_id, note_id) -> (record, time): the first revision waits for the provenance that is written with it
        self.failed = False                # a write failed inside the unit (even if a caller swallowed the error): never commit
        self.done = False                  # committed or abandoned
        self.audit: list = []              # audit events held until the unit ends (see _unit_audit_log_class)

    def open(self) -> Session:
        if self.session is None:           # opened lazily: no connection is held while the model generates the draft
            self.session = self.factory()
            self.session.begin()
        return self.session

    def finish(self, ok: bool) -> None:
        """The ONLY place a unit commits: after the whole operation returned (ok), with every created note linked and no write failed."""
        if self.done:
            return
        self.done = True
        session, self.session = self.session, None
        committed = False
        try:
            if ok:
                if self.failed or self.created - self.linked:
                    raise _refuse("INTERNAL_ERROR", "The note could not be stored with its consultation link; nothing was stored.")
                if session is not None:
                    session.commit()
                committed = True
        finally:
            if session is not None:
                session.close()            # closing an uncommitted transaction rolls it back
            for log, action, outcome, kwargs in self.audit:
                if outcome == "ok" and not committed:          # the step looked fine but nothing was kept: say so
                    outcome, kwargs = "refused", {**{k: v for k, v in kwargs.items() if k != "counts"}, "code_": "not_stored"}
                log.release(action, outcome, kwargs)
            self.audit.clear()


_ACTIVE_UNIT: ContextVar[Optional[_Unit]] = ContextVar("b3_note_creation_unit", default=None)


def _unit_for(factory: Callable[[], Session]) -> Optional[_Unit]:
    unit = _ACTIVE_UNIT.get()
    return unit if unit is not None and unit.factory is factory and not unit.done else None


@asynccontextmanager
async def creation_unit(session_factory: Callable[[], Session]):
    """Note, versions and link in ONE transaction: committed only when every note created inside has its link; otherwise nothing is kept."""
    if _ACTIVE_UNIT.get() is not None:
        raise RuntimeError("creation units do not nest")
    unit = _Unit(session_factory)
    token = _ACTIVE_UNIT.set(unit)
    ok = False
    try:
        yield
        ok = True
    finally:
        _ACTIVE_UNIT.reset(token)
        unit.finish(ok)


class _Store:
    def __init__(self, session_factory: Callable[[], Session], scope: NoteScope, clock: Callable[[], datetime]) -> None:
        if not isinstance(scope, NoteScope):
            raise TypeError("a NoteScope is required")
        self._sessions, self._scope, self._clock = session_factory, scope, clock

    @contextmanager
    def _reading(self) -> Iterator[Session]:
        unit = _unit_for(self._sessions)
        if unit is not None:                                   # see the unit's own uncommitted writes
            yield unit.open()
            return
        with self._sessions() as session:
            yield session

    @contextmanager
    def _writing(self) -> Iterator[Session]:
        unit = _unit_for(self._sessions)
        if unit is not None:
            try:
                yield unit.open()
            except BaseException:
                unit.failed = True
                raise
            return
        with self._sessions() as session, session.begin():
            yield session


# ------------------------------------------------------------------------------------------------ (de)serialization
def record_to_json(record: Any) -> str:
    chart = record.chart
    return _canonical({
        "format": 1,
        "draft": record.draft.model_dump(mode="json"),
        "clinical_context": record.clinical_context.model_dump(mode="json") if record.clinical_context is not None else None,
        "supersedes": record.supersedes, "superseded_by": record.superseded_by,
        "chart": {"fetched_at": chart.fetched_at.isoformat(), "fingerprint": chart.fingerprint} if chart is not None else None,
    })


def record_from_json(text: str) -> Any:
    from medscribe.domain.consultation import ClinicalContext
    from medscribe.domain.review import NoteDraft
    from medscribe.ports.chart_context import ChartStamp
    from medscribe.ports.note_repository import NoteRecord

    data = json.loads(text)
    if data.get("format") != 1:
        raise _refuse("INTERNAL_ERROR", "Stored note has an unknown format.")
    chart = data.get("chart")
    return NoteRecord(
        draft=NoteDraft.model_validate(data["draft"]),
        clinical_context=ClinicalContext.model_validate(data["clinical_context"]) if data.get("clinical_context") is not None else None,
        supersedes=data.get("supersedes"), superseded_by=data.get("superseded_by"),
        chart=ChartStamp(fetched_at=datetime.fromisoformat(chart["fetched_at"]), fingerprint=chart["fingerprint"]) if chart else None,
    )


def content_sha256(draft: Any) -> str:
    return _sha(_canonical(draft.current_version.soap.model_dump(mode="json")))


def sidecar_from_protected_dict(d: dict) -> Any:
    """The inverse of ``ConsultationSidecar.to_protected_dict`` (the Agent writes that form; nothing reads it back today)."""
    from app.clinical_notes.notes_compat import ConsultationSidecar, SegmentSidecar

    fields = ("segment_id", "utterance_seq", "epoch", "start_ms", "end_ms", "source_participant_seq", "source_track_seq", "track_owner_role",
              "speaker_status", "note_speaker", "proposed_role", "proposal_method", "reason", "provisional_score", "attribution_seq", "decided_by",
              "text_revised", "needs_review", "review_note")
    segments = tuple(SegmentSidecar(evidence_codes=tuple(s["evidence_codes"]), **{k: s[k] for k in fields}) for s in d["segments"])
    return ConsultationSidecar(
        adapter_version=d["adapter_version"], policy_version=d["policy_version"], time_base=d["time_base"], tenant_id=d["tenant_id"],
        session_id=d["session_id"], appointment_ref=d["appointment_ref"], patient_ref=d["patient_ref"], doctor_ref=d["doctor_ref"],
        encounter_ref=d["encounter_ref"], provider_ref=d["provider_ref"], consent=dict(d["consent"]), completeness=dict(d["completeness"]),
        excluded=tuple((str(c), int(n)) for c, n in d["excluded"]), segments=segments, binding_digest=d["binding_digest"])


# ------------------------------------------------------------------------------------------------ the note repository
class SqlNoteRepository(_Store):
    """``NoteRepository`` on SQL Server, scoped to one resolved consultation. Each change is one transaction (or part of a creation unit)."""

    def __init__(self, session_factory: Callable[[], Session], scope: NoteScope, *, clock: Callable[[], datetime] = _utc_now,
                 allow_approved: bool = False) -> None:
        super().__init__(session_factory, scope, clock)
        # MedMind integration (2026-12-07): False (the default) keeps B3 exactly as it was: a note in status 'approved' is refused here AND by the table's
        # CHECK. True is only ever passed by the notes service when CLINICAL_NOTES_APPROVAL_ENABLED is on; the database accepts it only from a clinician.
        self._allow_approved = bool(allow_approved)

    def __repr__(self) -> str:
        return "SqlNoteRepository(<scoped>)"

    # --- the scope rule
    def _where(self, tenant_id: str, note_id: str):
        return and_(clinical_notes.c.tenant_id == tenant_id, clinical_notes.c.note_id == note_id, _in_scope(clinical_notes, self._scope))

    def _check_record(self, record: Any) -> None:
        """The note must describe the scoped consultation, and may not be approved (disabled until G5)."""
        draft, s = record.draft, self._scope
        try:
            same = (draft.tenant_id == s.tenant_id and _note_id(draft.note_id) and _eid(draft.doctor_ref) == s.doctor_id
                    and all(ref is None or _note_id(ref) for ref in (record.supersedes, record.superseded_by))
                    and _eid(draft.patient_ref) == s.patient_id and (draft.provider_ref is None or _eid(draft.provider_ref) == s.provider_id)
                    and _same_encounter(draft.encounter_ref, s))
        except (TypeError, ValueError, AttributeError):
            same = False
        if not same:
            raise _refuse("NOT_AUTHORIZED", "The note does not belong to this consultation.")
        status = getattr(draft.status, "value", draft.status)
        if status not in STORABLE_STATUSES and not (self._allow_approved and status == "approved"):
            raise _refuse("INVALID_TRANSITION", "Final approval is not available yet.")

    def _creation_unit(self) -> _Unit:
        unit = _unit_for(self._sessions)
        if unit is None:
            raise _refuse("INTERNAL_ERROR", "A note can only be created together with its consultation link.")
        return unit

    def _state(self, record: Any) -> dict:
        """What a revision and the approved row have in common."""
        text, draft = record_to_json(record), record.draft
        return {"status": getattr(draft.status, "value", draft.status), "revision": record.revision, "content_sha256": content_sha256(draft),
                "record_sha256": _sha(text), "record_json": text}

    def _history(self) -> tuple:
        s = self._scope
        return (_v.consultation_session_id == s.consultation_session_id, _v.provider_id == s.provider_id, _v.patient_id == s.patient_id, _v.doctor_id == s.doctor_id)

    def _newest(self, session: Session, *where: Any) -> list:
        """The newest revision of each note of this consultation, oldest note first."""
        if self._scope.consultation_session_id is None:
            return []
        last = select(_v.note_id, func.max(_v.revision).label("revision")).where(*self._history()).group_by(_v.note_id).subquery()
        first = clinical_note_versions.alias("first")
        return list(session.execute(select(clinical_note_versions, first.c.recorded_at.label("created_at")).join(
            last, (last.c.note_id == _v.note_id) & (last.c.revision == _v.revision)).join(first, (first.c.consultation_session_id == _v.consultation_session_id) & (
                first.c.note_id == _v.note_id) & (first.c.revision == 1)).where(*self._history(), *where).order_by(first.c.recorded_at, _v.note_id)))

    def _approved(self, session: Session) -> Any:
        c = clinical_notes.c
        return session.execute(select(c.note_id).where(_in_scope(clinical_notes, self._scope), c.consultation_session_id == self._scope.consultation_session_id,
                                                       c.status == "approved", c.superseded_by.is_(None))).first()

    def store_revision(self, session: Session, record: Any, now: datetime, provenance_json: Optional[str] = None) -> None:
        draft, s = record.draft, self._scope
        last = draft.review_events[-1]
        session.execute(insert(clinical_note_versions).values(
            consultation_session_id=s.consultation_session_id, note_id=draft.note_id, provider_id=s.provider_id, patient_id=s.patient_id, doctor_id=s.doctor_id,
            version=draft.current_version.version, action=getattr(last.action, "value", last.action), actor_kind=last.actor.kind, provenance_json=provenance_json,
            recorded_at=now, **self._state(record)))

    def _insert(self, session: Session, record: Any, now: datetime) -> None:
        draft, unit = record.draft, self._creation_unit()
        lock_consultation(session, self._scope.consultation_session_id)          # one consultation has at most ONE live note: decided under its lock
        notes = self._newest(session)
        if self._approved(session) is not None or any(r.status in LIVE_STATUSES for r in notes):
            raise _refuse("VERSION_CONFLICT", "This consultation already has a note.")
        if any(r.note_id == draft.note_id for r in notes) or record.revision != 1:
            raise _refuse("INVALID_INPUT", "A note with this id already exists.")
        unit.pending[(draft.tenant_id, draft.note_id)] = (record, now)            # written with its provenance, in SqlNoteLinkStore

    def _compare_and_set(self, session: Session, record: Any, expected_revision: int, now: datetime) -> None:
        draft, s = record.draft, self._scope
        lock_consultation(session, s.consultation_session_id)
        found = self._newest(session, _v.note_id == draft.note_id)
        if not found:
            c = clinical_notes.c
            old = session.execute(select(c.id).where(self._where(draft.tenant_id, draft.note_id))).first()
            raise _refuse(*(("NOT_FOUND", "Note not found.") if old is None else ("INVALID_TRANSITION", "This note was recorded earlier and can only be read.")))
        if found[0].revision != expected_revision or record.revision != expected_revision + 1:
            raise _refuse("VERSION_CONFLICT", "The note was changed by someone else. Reload it and try again.")
        before = json.loads(found[0].record_json)["draft"]["versions"]
        if json.loads(_canonical(draft.model_dump(mode="json")))["versions"][:len(before)] != before:
            raise _refuse("INVALID_INPUT", "A stored version may not change.")
        state = self._state(record)
        try:
            self.store_revision(session, record, now)
            if state["status"] == "approved":                          # the ONE row this application ever writes into the clinical table, and never changes
                last = draft.review_events[-1]
                if last.actor.kind != "clinician" or draft.approval is None:
                    raise _refuse("INVALID_TRANSITION", "Only a clinician approves a note.")
                session.execute(insert(clinical_notes).inline().values(
                    tenant_id=draft.tenant_id, note_id=draft.note_id, provider_id=s.provider_id, doctor_id=s.doctor_id, patient_id=s.patient_id,
                    appointment_id=s.appointment_id, encounter_id=s.encounter_id, consultation_session_id=s.consultation_session_id,
                    approved_by_doctor_id=s.doctor_id, current_version=draft.current_version.version, supersedes=record.supersedes, superseded_by=record.superseded_by,
                    last_action=getattr(last.action, "value", last.action), last_actor_kind=last.actor.kind, created_at=now, updated_at=now, **state))
                if session.execute(select(clinical_notes.c.id).where(self._where(draft.tenant_id, draft.note_id))).first() is None:
                    raise _refuse("INTERNAL_ERROR", "The approved note could not be read back; nothing was stored.")
        except IntegrityError:                                         # the same revision, or a second approved note, was written first; or a scoped key refused
            raise _refuse("VERSION_CONFLICT", "The note was changed by someone else. Reload it and try again.") from None

    # --- the port
    async def get(self, tenant_id: str, note_id: str) -> Any:
        if tenant_id != self._scope.tenant_id or not _note_id(note_id):  # exact ids before any query (SQL Server pads trailing blanks)
            return None
        with self._reading() as session:
            row = next(iter(self._newest(session, _v.note_id == note_id)), None)
            if row is None:                                             # a note from before the history: shown as it is
                row = session.execute(select(clinical_notes.c.record_json, clinical_notes.c.record_sha256).where(self._where(tenant_id, note_id))).first()
        if row is None:
            return None
        if _sha(row.record_json) != row.record_sha256:
            raise _refuse("INTERNAL_ERROR", "Stored note failed its integrity check.")
        return record_from_json(row.record_json)

    async def add(self, record: Any) -> None:
        self._check_record(record)
        unit = self._creation_unit()
        now = self._clock()
        with self._writing() as session:
            self._insert(session, record, now)
        unit.created.add((record.draft.tenant_id, record.draft.note_id))

    async def replace(self, record: Any, *, expected_revision: int) -> None:
        self._check_record(record)
        now = self._clock()
        with self._writing() as session:
            self._compare_and_set(session, record, expected_revision, now)

    async def replace_and_add(self, replaced: Any, *, expected_revision: int, added: Any) -> None:
        self._check_record(replaced)
        self._check_record(added)
        unit = self._creation_unit()                                 # the added note also needs its link
        now = self._clock()
        with self._writing() as session:                             # both writes or neither
            self._compare_and_set(session, replaced, expected_revision, now)
            self._insert(session, added, now)
        unit.created.add((added.draft.tenant_id, added.draft.note_id))

    # --- read-only helpers
    def live_note_id(self) -> Optional[str]:
        """The one live note (draft or approved) of the scoped consultation session, or None. An old draft in the clinical table is not one: nobody can finish it."""
        if self._scope.consultation_session_id is None:
            return None
        with self._reading() as session:
            row = next((r for r in self._newest(session) if r.status in LIVE_STATUSES), None) or self._approved(session)
        return None if row is None else row.note_id

    def listing(self) -> list[dict]:
        """The notes of the scoped consultation, newest change first (no content)."""
        c = clinical_notes.c
        with self._reading() as session:
            out = [dict(note_id=r.note_id, status=r.status, current_version=r.version, revision=r.revision, updated_at=r.recorded_at, last_action=r.action)
                   for r in self._newest(session)]
            known = {n["note_id"] for n in out}
            out += [dict(r) for r in session.execute(select(c.note_id, c.status, c.current_version, c.revision, c.updated_at, c.last_action).where(
                _in_scope(clinical_notes, self._scope), or_(c.consultation_session_id == self._scope.consultation_session_id, c.consultation_session_id.is_(None))))
                .mappings() if r["note_id"] not in known]
        return sorted(out, key=lambda n: n["updated_at"].isoformat(), reverse=True)

    def note_ids(self) -> list[str]:
        return [n["note_id"] for n in reversed(self.listing())]

    def stored_versions(self, note_id: str) -> list[int]:
        """The stored revisions of one note."""
        if not _note_id(note_id) or self._scope.consultation_session_id is None:
            return []
        with self._reading() as session:
            return [r.revision for r in session.execute(select(_v.revision).where(*self._history(), _v.note_id == note_id).order_by(_v.revision))]


# ------------------------------------------------------------------------------------------------ the link store
class SqlNoteLinkStore(_Store):
    """The Agent's link store. The link itself is ``clinical_notes.consultation_session_id``, an existing column; what the link CARRIES (how each speaker was
    decided, completeness, consent, review reasons) is stored once, with revision 1 of the note, in the append-only history. No table of its own."""

    def __repr__(self) -> str:
        return "SqlNoteLinkStore(<scoped>)"

    @staticmethod
    def _refused(code: str) -> Exception:
        from app.clinical_notes.notes_compat import ReviewRefused
        return ReviewRefused(code)

    def add(self, link: Any) -> None:
        s, sidecar = self._scope, link.sidecar
        try:
            same = (link.tenant_id == s.tenant_id and _note_id(link.note_id) and _eid(link.doctor_ref) == s.doctor_id
                    and _eid(link.patient_ref) == s.patient_id and _eid(sidecar.appointment_ref) == s.appointment_id
                    and (sidecar.provider_ref is None or _eid(sidecar.provider_ref) == s.provider_id) and _same_encounter(sidecar.encounter_ref, s))
        except (TypeError, ValueError, AttributeError):
            same = False
        if not same:
            raise self._refused("identity_mismatch")
        key, unit = (link.tenant_id, link.note_id), _unit_for(self._sessions)
        if unit is not None and key in unit.linked:
            raise self._refused("link_exists")
        if unit is None or key not in unit.pending:                  # provenance is written with the note, in its creation unit, or never
            raise self._refused("unknown_note")
        payload = _canonical({"format": 1, "poc_tenant_id": link.poc_tenant_id, "consent_epoch": int(link.consent_epoch),
                              "requires_doctor_review": bool(link.requires_doctor_review), "review_reasons": list(link.review_reasons),
                              "warnings": list(link.warnings), "sidecar": sidecar.to_protected_dict()})
        record, now = unit.pending.pop(key)
        with self._writing() as session:
            try:
                SqlNoteRepository(self._sessions, s).store_revision(session, record, now, payload)
            except IntegrityError:
                raise self._refused("link_exists") from None
        unit.linked.add(key)                                         # committed by the unit, when the whole operation has succeeded

    def get(self, *, tenant_id: str, doctor_ref: str, note_id: str) -> Any:
        """The provenance of a note of this scope. ``unknown_note``: no such note, or one older than the history (it has no recorded provenance)."""
        from app.clinical_notes.notes_compat import NoteLink

        s = self._scope
        if tenant_id != s.tenant_id or not _note_id(note_id):          # exact ids before any query (SQL Server pads trailing blanks)
            raise self._refused("unknown_note")
        try:
            doctor = _eid(doctor_ref)
        except (TypeError, ValueError):
            raise self._refused("unknown_note") from None
        with self._reading() as session:
            row = session.execute(select(_v.note_id, _v.provenance_json).where(
                *SqlNoteRepository(self._sessions, s)._history(), _v.note_id == note_id, _v.revision == 1, _v.doctor_id == doctor)).first()
        data = None if row is None or row.provenance_json is None else json.loads(row.provenance_json)
        if data is None or "sidecar" not in data:
            raise self._refused("unknown_note")
        sidecar = sidecar_from_protected_dict(data["sidecar"])
        return NoteLink(note_id=row.note_id, tenant_id=tenant_id, doctor_ref=doctor_ref, patient_ref=sidecar.patient_ref, sidecar=sidecar,
                        poc_tenant_id=data["poc_tenant_id"], consent_epoch=data["consent_epoch"], requires_doctor_review=bool(data["requires_doctor_review"]),
                        review_reasons=tuple(data["review_reasons"]), warnings=tuple(data["warnings"]))


# ------------------------------------------------------------------------------------------------ wiring
@lru_cache(maxsize=1)
def _unit_audit_log_class() -> type:
    from app.clinical_notes.notes_compat import AuditLog

    class UnitAuditLog(AuditLog):
        """The Agent's audit log; while a creation unit is open its events are held and written when the unit ends (an "ok" only if it committed)."""

        def __init__(self, session_factory: Callable[[], Session]) -> None:
            super().__init__()
            self._b3_session_factory = session_factory

        def record(self, action: str, outcome: str, **kwargs: Any) -> Any:
            unit = _unit_for(self._b3_session_factory)
            if unit is not None:
                unit.audit.append((self, action, outcome, kwargs))
                return None
            return super().record(action, outcome, **kwargs)

        def release(self, action: str, outcome: str, kwargs: dict) -> Any:
            return AuditLog.record(self, action, outcome, **kwargs)

    return UnitAuditLog


@lru_cache(maxsize=1)
def _persistent_workflow_class() -> type:
    from app.clinical_notes.notes_compat import ConsultationReviewWorkflow

    class PersistentReviewWorkflow(ConsultationReviewWorkflow):
        """The Agent's workflow, unchanged, except that ``start_draft`` - the one step that creates a note - runs in a creation unit, so the note,
        its first version and its link are stored together, only if the whole step succeeds (a draft refused by the workflow's own checks, or
        any error after the link was written, keeps nothing)."""

        b3_session_factory: Callable[[], Session]

        async def start_draft(self, *args: Any, **kwargs: Any) -> Any:
            async with creation_unit(self.b3_session_factory):
                return await super().start_draft(*args, **kwargs)

    return PersistentReviewWorkflow


def build_persistent_workflow(*, session_factory: Callable[[], Session], scope: NoteScope, identity: Any, consent: Any, model: Any,
                              allow_approved: bool = False, extractor_timeout_seconds: Optional[float] = None, chart: Any = None) -> Any:
    """The workflow exactly as the earlier isolated workflow builds it, but on the SQL stores above.
    ``consent`` is REQUIRED and is the caller's real probe: B3 provides none that answers yes."""
    from medscribe.core.clinical_extractor import ClinicalExtractor
    from medscribe.core.note_generator import NoteGenerator
    from medscribe.core.review_service import ReviewService

    if consent is None:
        raise ValueError("a consent probe is required")
    repository = SqlNoteRepository(session_factory, scope, allow_approved=allow_approved)
    extractor = ClinicalExtractor(model) if extractor_timeout_seconds is None else ClinicalExtractor(model, timeout_seconds=extractor_timeout_seconds)
    service = ReviewService(repository, NoteGenerator(extractor), chart=chart)
    flow = _persistent_workflow_class()(service=service, identity=identity, consent=consent, links=SqlNoteLinkStore(session_factory, scope, _utc_now),
                                        audit=_unit_audit_log_class()(session_factory))
    flow.b3_session_factory = session_factory
    flow.repository = repository            # type: ignore[attr-defined]
    return flow
