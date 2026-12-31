"""Storage of the five supporting agents (care plan, follow-up, referral, patient instructions, coding suggestions) in MedMind_1213_Integration.

  * ``clinical_notes.care_plan``, ``follow_up_item`` and ``referral`` are EXISTING tables and stay the place other parts of MedMind read: one row per record,
    its current state, joined to the note, patient, provider, doctor and visit by the scoped foreign keys they already have;
  * ``referral`` there is the CLINIC'S WORK LIST: it accepts only ``pending``, ``booked``, ``completed`` and ``cancelled``, always with who decided and when. So a
    referral gets its row when the doctor approves it (``approved`` here = ``pending`` there), never as a draft. What booking does with that row afterwards is
    not undone: a referral that was booked can no longer be cancelled from here;
  * once a care plan or referral left its draft, only its status changes in the existing table (its triggers freeze the content); who acted then is in the
    history;
  * ``clinical_notes.clinical_agent_history`` (new, append-only) holds every revision of all five as it was, with who acted. The existing tables keep no
    history, and patient instructions and coding suggestions have no table at all: for those two the newest revision here IS the record.

The rules are not here: what may change, who may decide and in which state is the Clinical Notes folder's (each port's ``check_replacement`` and its service).
Every read and write is bound to one proven consultation (``NoteScope``) and one of its notes. A change locks the consultation's row first, so two requests cannot
both write revision n, and the primary key (kind, record, revision) refuses it in any case. Nothing here logs text."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Optional

from sqlalchemy import CHAR, Boolean, CheckConstraint, Column, Date, DateTime, Integer, MetaData, String, Table, Unicode, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.clinical_notes.entity_ids import entity_ref
from app.clinical_notes.note_store import NoteScope, _in_scope, _refuse, clinical_notes, lock_consultation

agent_metadata = MetaData()
_S = "clinical_notes"
_common = lambda: (Column("id", Integer, primary_key=True), Column("patient_id", Integer), Column("provider_id", Integer),  # noqa: E731
                   Column("clinical_note_id", Integer), Column("status", Unicode(16), nullable=False), Column("decided_by_ref", Unicode(128)),
                   Column("decided_at", DateTime()), Column("revision", Integer, nullable=False), Column("created_at", DateTime(), nullable=False),
                   Column("updated_at", DateTime(), nullable=False))
care_plan = Table("care_plan", agent_metadata, *_common(), Column("doctor_id", Integer), Column("encounter_id", Integer), Column("note_version", Integer, nullable=False),
                  Column("items_json", Unicode(), nullable=False), Column("context_json", Unicode(), nullable=False), Column("approved_by_doctor_id", Integer),
                  schema=_S, implicit_returning=False)
follow_up_item = Table("follow_up_item", agent_metadata, *_common(), Column("doctor_id", Integer), Column("kind", Unicode(24), nullable=False),
                       Column("title", Unicode(200), nullable=False), Column("detail", Unicode()), Column("priority", Unicode(12), nullable=False),
                       Column("timeframe_days", Integer), Column("due_on", Date), Column("source_type", Unicode(16), nullable=False),
                       Column("evidence_json", Unicode(), nullable=False), schema=_S, implicit_returning=False)
referral = Table("referral", agent_metadata, *_common(), Column("referring_doctor_id", Integer), Column("encounter_id", Integer),
                 Column("specialty_id", Integer, nullable=False), Column("reason", Unicode(1500), nullable=False), Column("urgency", Unicode(12), nullable=False),
                 Column("source_type", Unicode(16), nullable=False), Column("evidence_json", Unicode(), nullable=False),
                 Column("referred_provider_id", Integer), schema=_S, implicit_returning=False)
clinical_agent_history = Table(
    "clinical_agent_history", agent_metadata,
    Column("record_kind", Unicode(24), primary_key=True), Column("record_key", Unicode(64), primary_key=True),
    Column("revision", Integer, primary_key=True, autoincrement=False),
    Column("clinical_note_id", Integer, nullable=False), Column("provider_id", Integer, nullable=False), Column("patient_id", Integer, nullable=False),
    Column("doctor_id", Integer, nullable=False), Column("record_id", Integer, nullable=True),        # the row in care_plan / follow_up_item / referral, when it has one
    Column("status", Unicode(16), nullable=False), Column("action", Unicode(16), nullable=False), Column("actor_kind", Unicode(16), nullable=False),
    Column("snapshot_sha256", CHAR(64), nullable=False), Column("snapshot_json", Unicode(), nullable=False),        # PHI
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("revision >= 1", name="ck_clinical_agent_history_revision"),
    CheckConstraint("actor_kind IN ('ai', 'clinician')", name="ck_clinical_agent_history_actor"),
    CheckConstraint("actor_kind = 'clinician' OR (revision = 1 AND status IN ('draft', 'proposed'))", name="ck_clinical_agent_history_clinician"),      # no AI decision
    schema=_S, implicit_returning=False)
_specialties = Table("specialties", MetaData(), Column("id", Integer, primary_key=True), Column("provider_id", Integer), Column("code", String(100)),
                     Column("name_en", Unicode(150)), Column("is_active", Boolean), schema="booking_ai")
h = clinical_agent_history.c

# the clinic's own specialty list -> the agent's fixed names; anything not matched stays without a specialty until the doctor picks one the clinic has
_REFERRAL_ROW = {"approved": "pending", "completed": "completed", "cancelled": "cancelled"}       # this workflow's state -> the existing table's
_SPECIALTY_ALIASES = {"ent": ("ear_nose_throat", "ear_nose_and_throat", "otolaryngology"), "orthopedics": ("orthopaedics", "orthopedic", "orthopaedic"),
                      "obstetrics_gynecology": ("obstetrics_and_gynecology", "gynecology", "obgyn", "ob_gyn"), "pediatrics": ("paediatrics",),
                      "dentistry": ("dental",), "physiotherapy": ("physical_therapy",), "infectious_disease": ("infectious_diseases",)}
_slug = lambda t: re.sub(r"[^a-z0-9]+", "_", (t or "").lower()).strip("_")  # noqa: E731


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _db_time(value: Optional[datetime]) -> Optional[datetime]:
    """The existing three tables keep ``datetime2``: UTC without an offset."""
    return None if value is None else value.astimezone(timezone.utc).replace(tzinfo=None)


class _Kind:
    """What differs between the five: the model, its key, and what makes a second record a duplicate."""

    def __init__(self, name: str, module: str, model: str, key: str, port: str, live: tuple, group: Optional[Callable[[Any], tuple]], head: Optional[Table]) -> None:
        self.name, self.module, self.model_name, self.key, self.port, self.live, self.group, self.head = name, module, model, key, port, live, group, head

    def model(self) -> Any:
        return getattr(__import__(self.module, fromlist=["x"]), self.model_name)

    def check_replacement(self, *args: Any, **kwargs: Any) -> None:
        __import__(self.port, fromlist=["x"]).check_replacement(*args, **kwargs)


_D, _P = "medscribe.domain.", "medscribe.ports."
CARE_PLAN = _Kind("care_plan", _D + "care_plan", "CarePlan", "care_plan_id", _P + "care_plan_repository", ("draft", "approved"), lambda r: (), care_plan)
FOLLOW_UP = _Kind("follow_up", _D + "follow_up", "FollowUpItem", "item_id", _P + "follow_up_repository", (), None, follow_up_item)
REFERRAL = _Kind("referral", _D + "referral", "Referral", "referral_id", _P + "referral_repository", (), None, referral)
INSTRUCTIONS = _Kind("patient_instructions", _D + "patient_instructions", "PatientInstructions", "instruction_id", _P + "patient_instructions_repository",
                     ("draft", "approved"), lambda r: (r.care_plan_id, r.language), None)
CODING = _Kind("coding_suggestions", _D + "coding", "CodingSuggestions", "set_id", _P + "coding_repository", ("draft", "confirmed"), lambda r: (), None)
KINDS = (CARE_PLAN, FOLLOW_UP, REFERRAL, INSTRUCTIONS, CODING)


class AgentRecordStore:
    """One kind of record of one proven consultation. It answers every method the five ports ask for (``add``, ``add_all``, ``replace``, ``get``, lists)."""

    def __init__(self, session_factory: Callable[[], Session], scope: NoteScope, kind: _Kind, *,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        if not isinstance(scope, NoteScope):
            raise TypeError("a NoteScope is required")
        self._sessions, self._scope, self._kind, self._clock = session_factory, scope, kind, clock

    # ------------------------------------------------------------------ reading
    def _mine(self) -> tuple:
        s = self._scope
        return (h.record_kind == self._kind.name, h.provider_id == s.provider_id, h.patient_id == s.patient_id, h.doctor_id == s.doctor_id)

    def _parse(self, row: Any) -> Any:
        if hashlib.sha256(row.snapshot_json.encode("utf-8")).hexdigest() != row.snapshot_sha256:
            raise _refuse("INTERNAL_ERROR", "A stored record failed its integrity check.")
        return self._kind.model().model_validate_json(row.snapshot_json)

    def _newest(self, db: Session, *where: Any) -> list:
        latest = select(h.record_key, func.max(h.revision).label("revision")).where(*self._mine()).group_by(h.record_key).subquery()
        rows = db.execute(select(clinical_agent_history).join(latest, (latest.c.record_key == h.record_key) & (latest.c.revision == h.revision))
                          .where(*self._mine(), *where)).all()
        return sorted((self._parse(r) for r in rows), key=lambda r: (r.created_at, getattr(r, self._kind.key)))

    def _note_row(self, db: Session, note_id: str) -> int:
        row = db.execute(select(clinical_notes.c.id).where(clinical_notes.c.note_id == note_id, _in_scope(clinical_notes, self._scope))).first()
        if row is None:
            raise _refuse("NOT_FOUND", "Note not found.")
        return row.id

    async def get(self, tenant_id: str, key: str) -> Any:
        if tenant_id != self._scope.tenant_id or not isinstance(key, str) or re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", key) is None:
            return None
        with self._sessions() as db:
            found = self._newest(db, h.record_key == key)
        return found[0] if found else None

    async def list_for_note(self, tenant_id: str, note_id: str) -> list:
        if tenant_id != self._scope.tenant_id:
            return []
        with self._sessions() as db:
            return self._newest(db, h.clinical_note_id == self._note_row(db, note_id))

    async def list_for_care_plan(self, tenant_id: str, care_plan_id: str) -> list:
        return [r for r in await self.list_for_doctor(tenant_id, str(self._scope.doctor_id)) if r.care_plan_id == care_plan_id][::-1]

    async def list_for_doctor(self, tenant_id: str, doctor_ref: str, *, status: Any = None, limit: int = 100) -> list:
        """This doctor's records of THIS patient (the scope never widens to other patients), newest first."""
        if tenant_id != self._scope.tenant_id or doctor_ref != str(self._scope.doctor_id):
            return []
        with self._sessions() as db:
            found = self._newest(db)
        return [r for r in reversed(found) if status is None or r.status is status][:limit]

    # ------------------------------------------------------------------ writing
    def _check(self, r: Any) -> None:
        s = self._scope
        try:
            same = (r.tenant_id == s.tenant_id and entity_ref(r.patient_ref) == s.patient_id and entity_ref(r.doctor_ref) == s.doctor_id
                    and (getattr(r, "encounter_ref", None) is None or entity_ref(r.encounter_ref) == s.encounter_id))
        except ValueError:
            same = False
        if not same:
            raise _refuse("NOT_AUTHORIZED", "The record does not belong to this consultation.")

    def _append(self, db: Session, r: Any, note_row: int, record_id: Optional[int]) -> None:
        s, last, text = self._scope, r.events[-1], _json(r.model_dump(mode="json"))
        db.execute(insert(clinical_agent_history).values(
            record_kind=self._kind.name, record_key=getattr(r, self._kind.key), revision=r.revision, clinical_note_id=note_row, provider_id=s.provider_id,
            patient_id=s.patient_id, doctor_id=s.doctor_id, record_id=record_id, status=r.status.value, action=last.action.value, actor_kind=last.actor.kind,
            snapshot_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(), snapshot_json=text, recorded_at=self._clock()))

    def _write(self, note_id: str, work: Callable[[Session, int], None]) -> None:
        try:
            with self._sessions() as db, db.begin():
                note_row = self._note_row(db, note_id)
                lock_consultation(db, self._scope.consultation_session_id)
                work(db, note_row)
        except IntegrityError:                                         # a race the lock did not see, or a scoped foreign key or check of the database
            raise _refuse("VERSION_CONFLICT", "The record was changed by someone else, or the database refused it. Reload it and try again.") from None

    async def add(self, record: Any) -> None:
        await self.add_all([record])

    async def add_all(self, records: Iterable[Any]) -> None:
        records = list(records)
        if not records:
            return
        for r in records:
            self._check(r)
        if len({r.note_id for r in records}) != 1 or any(r.revision != 1 for r in records):
            raise _refuse("INVALID_INPUT", "New records belong to one note and have one event.")

        def work(db: Session, note_row: int) -> None:
            for r in records:
                if self._newest(db, h.record_key == getattr(r, self._kind.key)):
                    raise _refuse("INVALID_INPUT", "This record exists already.")
                if self._kind.group is not None and any(
                        o.status.value in self._kind.live and self._kind.group(o) == self._kind.group(r) for o in self._newest(db, h.clinical_note_id == note_row)):
                    raise _refuse("VERSION_CONFLICT", "This note already has a live record of this kind.")
                self._append(db, r, note_row, self._new_head(db, r, note_row))
        self._write(records[0].note_id, work)

    async def replace(self, record: Any, *, expected_revision: int) -> None:
        self._check(record)

        def work(db: Session, note_row: int) -> None:
            key = getattr(record, self._kind.key)
            stored = self._newest(db, h.record_key == key, h.clinical_note_id == note_row)
            if not stored:
                raise _refuse("NOT_FOUND", "Record not found.")
            if stored[0].revision != expected_revision:
                raise _refuse("VERSION_CONFLICT", "The record was changed by someone else. Reload it and try again.")
            self._kind.check_replacement(stored[0], record, expected_revision=expected_revision)
            record_id = db.execute(select(func.max(h.record_id)).where(*self._mine(), h.record_key == key)).scalar()
            if record_id is None:
                record_id = self._new_head(db, record, note_row)
            else:
                self._update_head(db, record, record_id, expected_revision)
            self._append(db, record, note_row, record_id)
        self._write(record.note_id, work)

    # ------------------------------------------------------------------ the existing tables
    def _specialty_id(self, db: Session, r: Any) -> int:
        """The clinic's own row for this specialty."""
        if r.specialty is not None:
            names = {r.specialty.value, *_SPECIALTY_ALIASES.get(r.specialty.value, ())}
            t = _specialties.c
            for row in db.execute(select(t.id, t.code, t.name_en).where(t.provider_id == self._scope.provider_id, t.is_active == True).order_by(t.id)):  # noqa: E712
                if _slug(row.code) in names or _slug(row.name_en) in names:
                    return row.id
        raise _refuse("INVALID_INPUT", "Choose a specialty that this clinic has in its list before approving the referral.")

    def _head_values(self, db: Session, r: Any) -> Optional[dict]:
        status = r.status.value if self._kind is not REFERRAL else _REFERRAL_ROW.get(r.status.value)
        if status is None:
            return None                                                 # a draft (or dropped draft) referral: in the history only
        values = dict(status=status, decided_by_ref=r.decided_by_ref, decided_at=_db_time(r.decided_at), revision=r.revision, updated_at=_db_time(r.updated_at))
        if self._kind is CARE_PLAN:
            approved = any(e.action.value == "approved" for e in r.events)
            values.update(items_json=_json([i.model_dump(mode="json") for i in r.items]), approved_by_doctor_id=self._scope.doctor_id if approved else None)
        elif self._kind is FOLLOW_UP:
            values.update(title=r.title, detail=r.detail, priority=r.priority.value, timeframe_days=r.timeframe_days, due_on=r.due_on)
        else:
            values.update(specialty_id=self._specialty_id(db, r), reason=r.reason, urgency=r.urgency.value,
                          referred_provider_id=None if r.destination_ref is None else entity_ref(r.destination_ref))
        return values

    def _new_head(self, db: Session, r: Any, note_row: int) -> Optional[int]:
        table, s = self._kind.head, self._scope
        values = None if table is None else self._head_values(db, r)
        if values is None:
            return None
        values.update(provider_id=s.provider_id, patient_id=s.patient_id, clinical_note_id=note_row, created_at=_db_time(r.created_at))
        if self._kind is CARE_PLAN:
            values.update(doctor_id=s.doctor_id, encounter_id=s.encounter_id, note_version=r.note_version, context_json=_json([c.model_dump(mode="json") for c in r.context]))
        elif self._kind is FOLLOW_UP:
            values.update(doctor_id=s.doctor_id, kind=r.kind.value, source_type=r.source.value, evidence_json=_json(r.evidence.model_dump(mode="json")))
        else:
            values.update(referring_doctor_id=s.doctor_id, encounter_id=s.encounter_id, source_type=r.source.value, evidence_json=_json(r.evidence.model_dump(mode="json")))
        db.execute(insert(table).inline().values(**values))
        # the id the database gave: the newest row of this note, whose lock this transaction holds
        return db.execute(select(func.max(table.c.id)).where(table.c.clinical_note_id == note_row, table.c.provider_id == s.provider_id)).scalar_one()

    def _update_head(self, db: Session, r: Any, record_id: int, expected_revision: int) -> None:
        table, c = self._kind.head, self._kind.head.c
        mine = (c.id == record_id, c.provider_id == self._scope.provider_id, c.patient_id == self._scope.patient_id)
        now = db.execute(select(c.status, c.revision).where(*mine)).first()
        allowed = {"pending"} if self._kind is REFERRAL else {"draft", "approved"} if self._kind is CARE_PLAN else {"proposed", "accepted"}
        if now is None or now.revision != expected_revision or now.status not in allowed:
            raise _refuse("VERSION_CONFLICT", "The record was changed outside this workflow. Reload it and try again.")
        values = self._head_values(db, r)
        if self._kind in (CARE_PLAN, REFERRAL) and now.status != "draft":
            values = {k: values[k] for k in ("status", "revision", "updated_at")}
        db.execute(update(table).where(*mine, c.revision == expected_revision, c.status == now.status).values(**values))
        if db.execute(select(c.revision).where(c.id == record_id)).scalar() != r.revision:
            raise _refuse("VERSION_CONFLICT", "The record was changed outside this workflow. Reload it and try again.")
