"""H4b: persistent consultation sessions and their recording consent, in the existing tables of MedMind_1213_Integration (schema ``clinical_notes``, integer keys).

Until now a consultation existed only in memory: the Consultation PoC's ``ConsultationAccessService`` kept its clinical sessions and consent rows
in dictionaries, and B1 named the PoC side through a fixed synthetic map. This module stores both, so they survive a restart:

    consultation_sessions   one row per recorded consultation. Its ``id`` is the ``consultation_id`` the clinical-notes routes name. It holds
                            the five MedMind references (provider, doctor, patient, appointment, optional encounter: real foreign keys to the
                            existing tables), the provider's tenant key at opening, the transcript session reference the Consultation PoC uses
                            (``session_ref``), the PoC names of tenant, patient, doctor and appointment (the persisted reference map), the
                            status (open / closing / closed / failed) and the session timeline origin that consent times are measured from.
    consultation_consents   append-only history of recording consent: the patient's consent and the doctor's acknowledgement, each granted or
                            withdrawn. A withdrawal is a NEW row; no row is ever changed or removed (INSTEAD OF UPDATE, DELETE trigger).

Security boundaries (the service in ``consultation_sessions`` decides WHO may do what; this module only stores and reads):
  * Every read of a session by a caller filters on the verified provider AND doctor as well as the id: another provider's or doctor's session is
    simply not found. A lookup by transcript reference validates the reference's exact form first (SQL Server's = ignores trailing blanks).
  * The ids written are the ones the B1 resolver proved; the database checks them again (trigger: the appointment really is this provider's,
    doctor's and patient's; the encounter, when given, too; the tenant key is the provider's; references cannot change after opening).
  * At most one UNFINISHED session per appointment (filtered unique index); every status change is a compare-and-set on ``revision``.
  * ``closing``: the doctor ended the call and the notes agent is still writing down what was said BEFORE that moment. Consent stays evaluated (a
    withdrawal still stops it), nobody can join, and nothing said after ``close_requested_at`` is stored. The agent's host then makes it ``closed``.
  * Nothing here logs, and no transcript text, name or phone is stored. The appointment phone is read only to compare keyed hashes.

SQL Server notes (the tables exist already; a test compares them with the inspected schema):
  * Either table may have triggers, so they are declared ``implicit_returning=False`` and no statement uses OUTPUT. A status change sets a fresh
    ``change_token`` and reads it back in the same transaction: the change is ours only if the token is (rowcount is never trusted: SET NOCOUNT).
  * Text ids use ``Latin1_General_BIN2`` in the DDL; offline tests run on SQLite and do NOT prove SQL Server behaviour.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Optional, Sequence
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, Column, DateTime, Integer, MetaData, Table, Unicode, Uuid, and_, func, insert, select, update
from sqlalchemy.orm import Session

from app.clinical_notes.agent_leases import AgentLeaseRepository, consultation_agent_leases
from app.clinical_notes.booking_tables import appointments as _appointments
from app.clinical_notes.booking_tables import slots as _slots
from app.clinical_notes.entity_ids import entity_id as _eid

CLINICAL_SCHEMA = "clinical_notes"

consultation_metadata = MetaData()   # foreign keys to providers, doctors, patients, appointments, ehr_encounters live in the SQL migration

SESSION_STATUSES = ("open", "closing", "closed", "failed")
FINISHED_STATUSES = ("closed", "failed")
CONSENT_ROLES = ("patient", "doctor")
CONSENT_ACTIONS = ("granted", "withdrawn")
CONSENT_METHODS = ("in_call_button", "pre_call_form")
PURPOSE_BY_ROLE = {"patient": "consultation_recording", "doctor": "recording_acknowledgement"}     # the PoC's two purposes
ACTOR_KIND_BY_ROLE = {"patient": "patient_session", "doctor": "staff"}
# (patient_session = the patient's own verified session, a phone credential or the signed-in portal account; the join grant says which)
CONSENT_APPOINTMENT_STATUS = "confirmed"            # the PoC's rule: recording only while the appointment is still confirmed
RECORDABLE_MODE = "online"                          # ... and is an ONLINE consultation (H4b IT, 2026-12-07: the PoC's rule, kept)
SESSION_REF = re.compile(r"cs-[0-9a-f]{20}")        # the PoC's own form ("cs-" + 10 random bytes as hex)
TEXT_VERSION = re.compile(r"[A-Za-z0-9_.:-]{1,32}")

# These are MAPPINGS of tables that already exist: the columns this code reads and writes, nothing else. Keys, checks and foreign keys live in the database
# (tests/clinical_notes/actual_schema holds its inspected definition, and a test compares it with every mapping). Columns the database has and this code
# leaves alone: consultation_sessions.language, dialect_hint, appointment_display_number.
consultation_sessions = Table(
    "consultation_sessions", consultation_metadata,
    Column("id", Integer, primary_key=True),                           # int IDENTITY = consultation_id of the routes
    Column("provider_id", Integer, nullable=False),
    Column("doctor_id", Integer, nullable=False),
    Column("patient_id", Integer, nullable=False),
    Column("appointment_id", Integer, nullable=True),
    Column("encounter_id", Integer, nullable=True),
    Column("tenant_key", Unicode(100), nullable=False),                # providers.tenant_key when the session was opened
    Column("session_ref", Unicode(64), nullable=False),                # the transcript session of the notes agent
    Column("poc_tenant_id", Unicode(100), nullable=True),              # how the notes agent names this consultation (rows older than the integer keys may hold
    Column("poc_patient_ref", Unicode(36), nullable=False),            # their old ids here: they are names, never used to find a row)
    Column("poc_doctor_ref", Unicode(36), nullable=False),
    Column("poc_appointment_ref", Unicode(36), nullable=False),
    Column("status", Unicode(16), nullable=False),                     # open | closed | failed in the database; "closing" is open + a requested close
    Column("revision", Integer, nullable=False),
    Column("change_token", Uuid(as_uuid=True), nullable=False),
    Column("timeline_origin", DateTime(timezone=True), nullable=False),  # consent at_ms are milliseconds after this instant
    Column("opened_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("closed_at", DateTime(timezone=True), nullable=True),
    schema=CLINICAL_SCHEMA,
    implicit_returning=False,                                          # no OUTPUT: SQL Server refuses it on a table with triggers
)

consultation_consents = Table(                                         # append-only: INSERT only
    "consultation_consents", consultation_metadata,
    Column("consultation_session_id", Integer, primary_key=True, autoincrement=False),
    Column("seq", Integer, primary_key=True, autoincrement=False),
    Column("consent_id", Uuid(as_uuid=True), nullable=False),
    Column("provider_id", Integer, nullable=False),
    Column("patient_id", Integer, nullable=False),
    Column("role", Unicode(16), nullable=False),
    Column("action", Unicode(16), nullable=False),
    Column("purpose", Unicode(40), nullable=False),
    Column("text_version", Unicode(32), nullable=True),                # the consent text shown (grants only)
    Column("method", Unicode(24), nullable=False),
    Column("at_ms", BigInteger, nullable=False),                       # on the session timeline (ms after timeline_origin)
    Column("actor_kind", Unicode(20), nullable=False),
    Column("actor_doctor_id", Integer, nullable=True),                 # the session's doctor, for the doctor's rows only
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    schema=CLINICAL_SCHEMA,
    implicit_returning=False,
)

# The effective consultation mode is the appointment's own value when it has one, else its booked slot's (the slot of the SAME provider): older bookings
# left appointments.consultation_mode NULL. Read only; an appointment is never changed here.


class SessionConflict(Exception):
    """The session changed (or another one was opened) since it was read. A fixed message: no id, no value."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    """SQL Server returns datetimeoffset with its offset; SQLite returns naive values that were written as UTC."""
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def valid_session_ref(value: Any) -> bool:
    return isinstance(value, str) and SESSION_REF.fullmatch(value) is not None


def new_session_ref() -> str:
    return "cs-" + uuid4().hex[:20]


@dataclass(frozen=True)
class PocNames:
    tenant_id: str
    patient_ref: str = field(repr=False)
    doctor_ref: str = field(repr=False)
    appointment_ref: str = field(repr=False)


@dataclass(frozen=True)
class ConsultationSessionRecord:
    """One stored session. Identifiers only (no name, phone, transcript); hidden in repr."""

    id: int
    provider_id: int
    doctor_id: int
    patient_id: int
    appointment_id: Optional[int]
    encounter_id: Optional[int]
    tenant_key: str
    session_ref: str
    poc: PocNames
    status: str
    revision: int
    timeline_origin: datetime
    opened_at: datetime
    closed_at: Optional[datetime]
    close_requested_at: Optional[datetime] = None

    def __repr__(self) -> str:
        return f"ConsultationSessionRecord(<identifiers hidden>, status={self.status!r}, revision={self.revision})"

    @property
    def is_open(self) -> bool:
        return self.status == "open"

    @property
    def is_unfinished(self) -> bool:
        """Open, or ended by the doctor while the agent still writes down what was said before the end."""
        return self.status in ("open", "closing")


@dataclass(frozen=True)
class ConsentRecord:
    seq: int
    consent_id: UUID
    role: str
    action: str
    purpose: str
    text_version: Optional[str]
    method: str
    at_ms: int
    actor_kind: str
    recorded_at: datetime

    def __repr__(self) -> str:
        return f"ConsentRecord(seq={self.seq}, role={self.role!r}, action={self.action!r}, at_ms={self.at_ms})"


@dataclass(frozen=True)
class ConsentState:
    """The answer the Consultation PoC's ConsentGate expects from its ``ConsentSource`` (same three fields as ``poc.consent_gate.ConsentCheck``)."""

    active: bool
    granted_at_ms: Optional[int]
    withdrawn_at_ms: Optional[int]


def evaluate_consent(rows: Sequence[ConsentRecord], *, session_open: bool, appointment_recordable: bool) -> ConsentState:
    """The PoC's rule (``ConsultationAccessService.check``) over the stored history: active only while the session is open, the appointment is
    still a confirmed ONLINE appointment and the LATEST row of BOTH roles is a grant. A withdrawal by either role reports the earliest withdrawal time; a missing
    consent reports inactive with no time."""
    if not session_open or not appointment_recordable:
        return ConsentState(False, None, None)
    latest: dict[str, ConsentRecord] = {}
    for row in sorted(rows, key=lambda r: r.seq):
        latest[row.role] = row
    withdrawn = [r.at_ms for r in latest.values() if r.action == "withdrawn"]
    if withdrawn:
        return ConsentState(False, None, min(withdrawn))
    if any(role not in latest for role in CONSENT_ROLES):
        return ConsentState(False, None, None)
    return ConsentState(True, max(latest[role].at_ms for role in CONSENT_ROLES), None)


def latest_for_role(rows: Sequence[ConsentRecord], role: str) -> Optional[ConsentRecord]:
    mine = [r for r in rows if r.role == role]
    return max(mine, key=lambda r: r.seq) if mine else None


_READ = select(consultation_sessions, consultation_agent_leases.c.close_requested_at).select_from(consultation_sessions.outerjoin(
    consultation_agent_leases, consultation_agent_leases.c.consultation_session_id == consultation_sessions.c.id))


def _session_record(row: Any) -> ConsultationSessionRecord:
    status = "closing" if row.status == "open" and row.close_requested_at is not None else row.status
    return ConsultationSessionRecord(
        id=row.id, provider_id=row.provider_id, doctor_id=row.doctor_id, patient_id=row.patient_id, appointment_id=row.appointment_id,
        encounter_id=row.encounter_id, tenant_key=row.tenant_key, session_ref=row.session_ref,
        poc=PocNames(row.poc_tenant_id or row.tenant_key, row.poc_patient_ref, row.poc_doctor_ref, row.poc_appointment_ref), status=status,
        revision=row.revision, timeline_origin=_aware(row.timeline_origin), opened_at=_aware(row.opened_at), closed_at=_aware(row.closed_at),
        close_requested_at=_aware(row.close_requested_at))


def _consent_record(row: Any) -> ConsentRecord:
    return ConsentRecord(seq=row.seq, consent_id=row.consent_id, role=row.role, action=row.action, purpose=row.purpose, text_version=row.text_version,
                         method=row.method, at_ms=int(row.at_ms), actor_kind=row.actor_kind, recorded_at=_aware(row.recorded_at))


class ConsultationSessionRepository:
    """SQL access only: no authorization decision is made here (the service proves the caller first). Nothing commits here."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------ sessions
    def insert_open(self, *, provider_id: int, doctor_id: int, patient_id: int, appointment_id: int, encounter_id: Optional[int],
                    tenant_key: str, poc: PocNames, now: datetime) -> ConsultationSessionRecord:
        for name, value in (("provider_id", provider_id), ("doctor_id", doctor_id), ("patient_id", patient_id), ("appointment_id", appointment_id)):
            _eid(name, value)
        if encounter_id is not None:
            _eid("encounter_id", encounter_id)
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        values = dict(provider_id=provider_id, doctor_id=doctor_id, patient_id=patient_id, appointment_id=appointment_id,
                      encounter_id=encounter_id, tenant_key=tenant_key, session_ref=new_session_ref(), poc_tenant_id=poc.tenant_id,
                      poc_patient_ref=poc.patient_ref, poc_doctor_ref=poc.doctor_ref, poc_appointment_ref=poc.appointment_ref, status="open",
                      revision=1, change_token=uuid4(), timeline_origin=now, opened_at=now, updated_at=now, closed_at=None)
        self.session.execute(insert(consultation_sessions).inline().values(**values))
        record = self.get_by_session_ref(values["session_ref"])        # the database gave the id; read back by our own unique reference
        if record is None:
            raise SessionConflict("SESSION_CHANGED")
        return record

    def get_owned(self, *, consultation_id: int, provider_id: int, doctor_id: int) -> Optional[ConsultationSessionRecord]:
        c = consultation_sessions.c
        row = self.session.execute(_READ.where(
            c.id == _eid("consultation_id", consultation_id), c.provider_id == _eid("provider_id", provider_id),
            c.doctor_id == _eid("doctor_id", doctor_id))).first()
        return None if row is None else _session_record(row)

    def get_by_session_ref(self, session_ref: str) -> Optional[ConsultationSessionRecord]:
        if not valid_session_ref(session_ref):
            return None                                            # never reaches a query: "= N'cs-... '" would match the unpadded row
        row = self.session.execute(_READ.where(consultation_sessions.c.session_ref == session_ref)).first()
        if row is None or row.session_ref != session_ref:          # exact, in Python as well
            return None
        return _session_record(row)

    def lock_appointment(self, *, provider_id: int, appointment_id: int) -> None:
        """Two requests to open the same consultation go one after the other from here to the end of the transaction; without this they could deadlock on each
        other's new visit. SQL Server: an update lock on the booking's row, which needs SELECT only and changes nothing. (SQLite, in the tests: one writer.)"""
        if self.session.get_bind().dialect.name == "mssql":
            a = _appointments.c
            self.session.execute(select(a.id).with_hint(_appointments, "WITH (UPDLOCK, ROWLOCK)", "mssql").where(
                a.id == _eid("appointment_id", appointment_id), a.provider_id == _eid("provider_id", provider_id))).first()

    def open_for_appointment(self, *, provider_id: int, appointment_id: int) -> Optional[ConsultationSessionRecord]:
        c = consultation_sessions.c
        row = self.session.execute(_READ.where(
            c.provider_id == _eid("provider_id", provider_id), c.appointment_id == _eid("appointment_id", appointment_id),
            c.status == "open")).first()
        return None if row is None else _session_record(row)

    def list_owned_for_appointment(self, *, provider_id: int, doctor_id: int, appointment_id: int) -> list[ConsultationSessionRecord]:
        c = consultation_sessions.c
        rows = self.session.execute(_READ.where(
            c.provider_id == _eid("provider_id", provider_id), c.doctor_id == _eid("doctor_id", doctor_id),
            c.appointment_id == _eid("appointment_id", appointment_id)).order_by(c.opened_at, c.id)).all()
        return [_session_record(r) for r in rows]

    def _still(self, record: ConsultationSessionRecord, expected_revision: int) -> None:
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool) or expected_revision < 1:
            raise ValueError("expected_revision must be a positive integer")
        now = self.get_by_session_ref(record.session_ref)
        if now is None or now.revision != expected_revision or now.status != "open":
            raise SessionConflict("SESSION_CHANGED")

    def begin_close(self, record: ConsultationSessionRecord, *, expected_revision: int, now: datetime) -> ConsultationSessionRecord:
        """open -> closing: the call is over; the agent finishes the words said before ``now``. Kept on the agent's lease (see ``agent_leases``)."""
        self._still(record, expected_revision)
        if not AgentLeaseRepository(self.session).request_close(record.id, now):
            raise SessionConflict("SESSION_CHANGED")
        return self.get_by_session_ref(record.session_ref)

    def finish(self, record: ConsultationSessionRecord, *, expected_revision: int, status: str, now: datetime) -> ConsultationSessionRecord:
        """open | closing -> closed | failed, only from ``expected_revision``. Raises SessionConflict when the row was not ours to change."""
        if status not in FINISHED_STATUSES:
            raise ValueError("a session is finished as closed or failed")
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool) or expected_revision < 1:
            raise ValueError("expected_revision must be a positive integer")
        c, token = consultation_sessions.c, uuid4()
        self.session.execute(update(consultation_sessions).where(
            c.id == record.id, c.provider_id == record.provider_id, c.doctor_id == record.doctor_id, c.revision == expected_revision,
            c.status == "open").values(status=status, revision=expected_revision + 1, change_token=token, updated_at=now, closed_at=now))
        row = self.session.execute(select(c.change_token).where(c.id == record.id)).first()       # never the row count: SET NOCOUNT hides it
        if row is None or row.change_token != token:
            raise SessionConflict("SESSION_CHANGED")
        return self.get_by_session_ref(record.session_ref)

    # ------------------------------------------------------------------ consent
    def consents(self, consultation_session_id: int) -> list[ConsentRecord]:
        c = consultation_consents.c
        rows = self.session.execute(select(consultation_consents).where(
            c.consultation_session_id == _eid("consultation_session_id", consultation_session_id)).order_by(c.seq)).all()
        return [_consent_record(r) for r in rows]

    def append_consent(self, record: ConsultationSessionRecord, *, role: str, action: str, method: str, text_version: Optional[str], at_ms: int,
                       now: datetime, actor_kind: Optional[str] = None) -> ConsentRecord:
        if role not in CONSENT_ROLES or action not in CONSENT_ACTIONS or method not in CONSENT_METHODS:
            raise ValueError("invalid consent row")
        if action == "granted" and (not isinstance(text_version, str) or TEXT_VERSION.fullmatch(text_version) is None):
            raise ValueError("a grant names the consent text version")
        if action == "withdrawn":
            text_version = None
        if not isinstance(at_ms, int) or isinstance(at_ms, bool) or at_ms < 0:
            raise ValueError("at_ms must be a non-negative integer")
        if actor_kind is None:
            actor_kind = ACTOR_KIND_BY_ROLE[role]
        if actor_kind != ACTOR_KIND_BY_ROLE[role]:
            raise ValueError("invalid consent actor")
        c = consultation_consents.c
        seq = (self.session.execute(select(func.max(c.seq)).where(c.consultation_session_id == record.id)).scalar() or 0) + 1
        values = dict(consultation_session_id=record.id, seq=seq, consent_id=uuid4(), provider_id=record.provider_id, patient_id=record.patient_id,
                      role=role, action=action, purpose=PURPOSE_BY_ROLE[role], text_version=text_version, method=method, at_ms=at_ms,
                      actor_kind=actor_kind, actor_doctor_id=record.doctor_id if role == "doctor" else None, recorded_at=now)
        self.session.execute(insert(consultation_consents).values(**values))     # a concurrent append with the same seq fails on the primary key
        return _consent_record(SimpleNamespace(**values))

    # ------------------------------------------------------------------ the appointment, re-read every time
    def recording_refusal(self, *, provider_id: int, doctor_id: int, patient_id: int, appointment_id: int) -> Optional[str]:
        """None when THIS appointment (this provider's, doctor's and patient's) may be recorded now; otherwise a public reason code:
        APPOINTMENT_NOT_FOUND, APPOINTMENT_NOT_CONFIRMED or APPOINTMENT_NOT_ONLINE. The values are compared in Python, exactly: SQL Server's =
        ignores trailing blanks. An effective mode of NULL (neither the appointment nor its slot names one) is NOT online: refused."""
        a, s = _appointments.c, _slots.c
        row = self.session.execute(
            select(a.status, a.consultation_mode, s.consultation_mode.label("slot_mode"))
            .select_from(_appointments.outerjoin(_slots, and_(s.id == a.slot_id, s.provider_id == a.provider_id)))
            .where(a.id == _eid("appointment_id", appointment_id), a.provider_id == _eid("provider_id", provider_id),
                   a.doctor_id == _eid("doctor_id", doctor_id), a.patient_id == _eid("patient_id", patient_id))).first()
        if row is None:
            return "APPOINTMENT_NOT_FOUND"
        if row.status != CONSENT_APPOINTMENT_STATUS:
            return "APPOINTMENT_NOT_CONFIRMED"
        mode = row.consultation_mode if row.consultation_mode is not None else row.slot_mode
        if mode != RECORDABLE_MODE:
            return "APPOINTMENT_NOT_ONLINE"
        return None

    def appointment_recordable(self, record: ConsultationSessionRecord) -> bool:
        if record.appointment_id is None:                              # the column allows it (older rows): no appointment, no recording
            return False
        return self.recording_refusal(provider_id=record.provider_id, doctor_id=record.doctor_id, patient_id=record.patient_id,
                                      appointment_id=record.appointment_id) is None

    def providers_of_patient(self, patient_id: int) -> list[int]:
        """The providers this patient has bookings with."""
        a = _appointments.c
        return list(self.session.execute(select(a.provider_id).where(a.patient_id == patient_id).distinct().order_by(a.provider_id).limit(50)).scalars())

    def online_appointment_phones(self, *, provider_id: int, around: Any) -> list[tuple]:
        """(patient id, normalized phone) of this provider's confirmed appointments from the day before to the day after, ONLY to compare keyed hashes."""
        a = _appointments.c
        return [(r.patient_id, r.phone) for r in self.session.execute(select(a.patient_id, a.phone).where(
            a.provider_id == provider_id, a.status == CONSENT_APPOINTMENT_STATUS, a.patient_id.is_not(None),
            a.scheduled_date.between(around - timedelta(days=1), around + timedelta(days=1))).distinct())]

    def appointment_phone(self, record: ConsultationSessionRecord) -> Optional[str]:
        """The appointment's own (normalized) phone, ONLY to compare keyed hashes with a verified patient credential. Never logged or returned."""
        a = _appointments.c
        return self.session.execute(select(a.phone).where(
            a.id == record.appointment_id, a.provider_id == record.provider_id, a.patient_id == record.patient_id)).scalar()
