"""H4b Phase 1: the consultation-session service. Opens, finds, finishes and records consent for PERSISTENT consultation sessions, and answers the
Consultation PoC's ConsentGate from the database.          (integer MedMind keys since 2026-12-29)

It adds no authentication and no authorization rule of its own. It reuses, unchanged:
  * B1.2 ``build_note_identity``: the caller is the verified doctor of THIS request (role, membership, permission, enforce policy, tenant key);
  * B1.3 ``ConsultationBindingResolver`` + ``ClinicalNoteBindingRepository``: the doctor, patient, appointment, optional encounter and branch grant are
    proven against the database on EVERY call that creates or uses clinical content (open, doctor acknowledgement, ``resolve`` for the notes routes);
  * the resolver's ``PocReferenceMap`` port, now answered from the stored session row instead of the synthetic map (which stays test-only).

    open(...)       resolve the consultation for the caller (clinical_notes.generate), refuse unless it is a confirmed ONLINE appointment (effective
                    mode: the appointment's own, else its slot's; NULL is not online) or if it already has an OPEN session, then store
                    the session with the proven ids, the provider's tenant key, a new transcript session reference and the PoC names. -> BoundConsultation
    resolve(...)    a stored session by its id, for the verified doctor who owns it (provider AND doctor in the query), proven AGAIN in full by the
                    resolver from the stored ids; the PoC names come from the row and must match it exactly. -> BoundConsultation (what Phase 2 uses)
    finish(...)     by its owner, compare-and-set on the revision. While a notes agent holds the session's lease a normal end is open -> closing (the agent
                    writes down what was said before the end, then its host closes it); without one, open -> closed | failed. Ownership only: a doctor
                    can always end a recording
    doctor_consent  the doctor's recording acknowledgement (full proof, session open, still a confirmed online appointment) or the doctor's stop (owner only,
                    allowed at any time). Idempotent like the PoC: a second grant returns the current one; a withdrawal with nothing active is a no-op
    patient_consent the patient's own consent or withdrawal, from the Backend's verified PATIENT credential (``VerifiedPatient``): it must carry the
                    ``join_consultation`` operation (issued by the Backend for the ``join`` intent of the phone verification), name the
                    session's provider, and its phone hash must equal the keyed hash of the appointment's own phone. Nobody consents for someone else
    SqlConsentSource.check(session_ref)  the PoC ``ConsentSource``: the stored history evaluated by the PoC's own rule (both consents active, session
                    open, still a confirmed online appointment), read fresh on every check

Refusals: anything about ownership or eligibility is the B1 ``ConsultationRefused`` (one 404, ``CONSULTATION_NOT_FOUND``), whatever the cause; identity
failures stay ``IdentityRefused``. ``SessionStateRefused`` (a short public code) is only ever raised AFTER the caller was proven to own the consultation.
Database errors propagate (the route answers 503) after a rollback. Nothing here logs an id, a name, a phone or any text: refusal reasons are codes.
"""
from __future__ import annotations

import hmac
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from uuid import uuid4

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.clinical_notes.binding import ConsultationBindingResolver, ConsultationRefused, PocReferences, ResolvedConsultation, parse_entity
from app.clinical_notes.consultation_store import (CONSENT_METHODS, ConsentRecord, ConsentState, ConsultationSessionRecord,
                                                   ConsultationSessionRepository, PocNames, SessionConflict, CONSENT_ACTIONS, _consent_record,
                                                   _session_record, evaluate_consent, latest_for_role)
from app.clinical_notes import encounter_link
from app.clinical_notes.agent_leases import AgentLeaseRepository
from app.clinical_notes.db_context import DbActor, bind
from app.clinical_notes.db_doors import CareDoor, PatientDoor
from app.clinical_notes.entity_ids import entity_ref
from app.clinical_notes.identity import REFERENCE, build_note_identity
from app.core.config import Settings
from app.repositories.clinical_note_binding_repository import ClinicalNoteBindingRepository
from app.security.patient_account import PatientAccount
from app.security.patient_auth import VerifiedPatient, hash_phone
from app.security.permissions import CLINICAL_NOTES_GENERATE

logger = logging.getLogger("uvicorn.error")

JOIN_CONSULTATION_OPERATION = "join_consultation"     # PROPOSED patient operation (Consultation PoC M2); not issued by the Backend yet
DEFAULT_CONSENT_TEXT_VERSION = "syn-consent-v1"       # synthetic until the real consent text is versioned


class SessionStateRefused(Exception):
    """The caller owns the consultation, but the session cannot do this now. ``code`` is public and names no id."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ConsentSourceUnavailable(Exception):
    """The consent history could not be read. Never a reason to keep capturing."""


def _refuse(reason: str) -> ConsultationRefused:
    logger.warning("consultation_session_refused reason=%s", reason)           # the reason code only
    return ConsultationRefused(reason)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ the persisted reference map (replaces the synthetic map outside tests)
def _canonical(value: str) -> bool:
    try:
        return str(entity_ref(value)) == value
    except (TypeError, ValueError):
        return False


class NewSessionReferences:
    """The PoC names of a session being OPENED: the provider's tenant key and three new random UUIDs, which is the form the database's rule
    ck_consultation_sessions_refs asks for. They are pseudonyms: what the notes agent sees names no patient, doctor or appointment. Stored with the row, once."""

    def lookup(self, *, tenant_id: str, patient_ref: str, doctor_ref: str, appointment_ref: str) -> Optional[PocReferences]:
        if not all(_canonical(v) for v in (patient_ref, doctor_ref, appointment_ref)):
            return None
        if not isinstance(tenant_id, str) or REFERENCE.fullmatch(tenant_id) is None:
            return None
        return PocReferences(tenant_id, str(uuid4()), str(uuid4()), str(uuid4()))


class PersistedSessionReferences:
    """The PoC names stored in ONE session row: answered only for exactly that row's tenant, patient, doctor and appointment."""

    def __init__(self, record: ConsultationSessionRecord) -> None:
        self._key = (record.tenant_key, str(record.patient_id), str(record.doctor_id), str(record.appointment_id))
        self._poc = PocReferences(record.poc.tenant_id, record.poc.patient_ref, record.poc.doctor_ref, record.poc.appointment_ref)

    def lookup(self, *, tenant_id: str, patient_ref: str, doctor_ref: str, appointment_ref: str) -> Optional[PocReferences]:
        return self._poc if (tenant_id, patient_ref, doctor_ref, appointment_ref) == self._key else None


@dataclass(frozen=True)
class BoundConsultation:
    """A stored session AND the B1 proof made for this request. Identifiers only."""

    session: ConsultationSessionRecord = field(repr=False)
    resolved: ResolvedConsultation = field(repr=False)
    actor: DbActor = field(repr=False, compare=False)            # the verified doctor of THIS request, for the row-level security

    def __repr__(self) -> str:
        return "BoundConsultation(<identifiers hidden>)"

    @property
    def consultation_id(self) -> int:
        return self.session.id

    def transcript_session(self) -> dict:
        """The arguments of the Consultation PoC's ``open_session`` for this consultation's transcript (no text)."""
        poc = self.session.poc
        return {"tenant_id": poc.tenant_id, "session_id": self.session.session_ref, "patient_id": poc.patient_ref, "appointment_ref": poc.appointment_ref}


# ------------------------------------------------------------------ the service
class ConsultationSessionService:
    def __init__(self, db: Session, *, settings: Settings, clock: Callable[[], datetime] = _utc_now) -> None:
        if not isinstance(settings, Settings):
            raise TypeError("settings must be the Backend Settings")
        self._db = db
        self._settings = settings
        self._clock = clock
        self._repo = ConsultationSessionRepository(db)

    def _now(self) -> datetime:
        now = self._clock()
        if not isinstance(now, datetime) or now.tzinfo is None:
            raise RuntimeError("the clock must return a timezone-aware datetime")
        return now

    def _resolver(self, poc_map: Any) -> ConsultationBindingResolver:
        return ConsultationBindingResolver(ClinicalNoteBindingRepository(self._db), poc_map)

    def _identity(self, request: Any, auth: Any, *, request_id: str, policy: str, required_code: str):
        return build_note_identity(request, auth, request_id=request_id, policy=policy, settings=self._settings, required_code=required_code)

    def _act_for(self, auth: Any, tenant_key: str) -> DbActor:
        """From here on the database decides for THIS verified doctor (row-level security)."""
        actor = DbActor.doctor(auth.staff, tenant_key)
        bind(self._db, actor)
        return actor

    def _owned(self, identity: Any, auth: Any, consultation_id: Any) -> ConsultationSessionRecord:
        self._act_for(auth, identity.tenant_id)
        record = self._repo.get_owned(consultation_id=parse_entity(consultation_id), provider_id=entity_ref(identity.provider_ref),
                                      doctor_id=entity_ref(identity.doctor_ref))
        if record is None:
            raise _refuse("session_not_found")
        if record.tenant_key != identity.tenant_id:
            raise _refuse("tenant_changed")
        return record

    def _commit(self) -> None:
        try:
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise

    # --- open ---------------------------------------------------------------------------------------------------------------------------
    def open(self, request: Any, auth: Any, *, request_id: str, policy: str, patient_id: Any, appointment_id: Any,
             encounter_id: Any = None) -> BoundConsultation:
        try:
            resolved = self._resolver(NewSessionReferences()).resolve(
                request, auth, request_id=request_id, policy=policy, settings=self._settings, required_code=CLINICAL_NOTES_GENERATE,
                patient_id=patient_id, appointment_id=appointment_id, encounter_id=encounter_id)
            provider, appointment = entity_ref(resolved.provider_ref), entity_ref(resolved.appointment_ref)
            doctor, patient = entity_ref(resolved.doctor_ref), entity_ref(resolved.patient_ref)
            reason = self._repo.recording_refusal(provider_id=provider, doctor_id=doctor, patient_id=patient, appointment_id=appointment)
            if reason is not None:
                raise SessionStateRefused(reason)                          # only a confirmed ONLINE appointment is recorded (the PoC's rule)
            care = CareDoor(self._db, auth.staff).open(appointment)        # without an active care relationship the database shows this doctor nothing
            if care not in ("active", "opened"):
                if care == "approval_required":
                    raise SessionStateRefused("CARE_RELATIONSHIP_APPROVAL_REQUIRED")
                raise _refuse("care_relationship_refused")
            actor = self._act_for(auth, resolved.tenant_id)
            self._repo.lock_appointment(provider_id=provider, appointment_id=appointment)        # after CareDoor: its own connection locks the same row
            if self._repo.open_for_appointment(provider_id=provider, appointment_id=appointment) is not None:
                raise SessionStateRefused("SESSION_ALREADY_OPEN")
            now = self._now()
            if resolved.encounter_ref is None:                             # the visit this consultation belongs to: proven again like one the caller named
                encounter = encounter_link.link_or_create(self._db, provider_id=provider, doctor_id=doctor, patient_id=patient,
                                                          appointment_id=appointment, now=now)
                if encounter is not None:
                    resolved = self._resolver(NewSessionReferences()).resolve(
                        request, auth, request_id=request_id, policy=policy, settings=self._settings, required_code=CLINICAL_NOTES_GENERATE,
                        patient_id=patient, appointment_id=appointment, encounter_id=encounter)
            record = self._repo.insert_open(
                provider_id=provider, doctor_id=doctor, patient_id=patient, appointment_id=appointment,
                encounter_id=None if resolved.encounter_ref is None else entity_ref(resolved.encounter_ref), tenant_key=resolved.tenant_id,
                poc=PocNames(resolved.poc.tenant_id, resolved.poc.patient_id, resolved.poc.doctor_ref, resolved.poc.appointment_ref), now=now)
            self._db.commit()
        except IntegrityError:                                              # ux_consultation_sessions_open_appointment: another open won the race
            self._db.rollback()
            raise SessionStateRefused("SESSION_ALREADY_OPEN") from None
        except BaseException:
            self._db.rollback()
            raise
        return BoundConsultation(record, resolved, actor)

    # --- resolve (every later step, and every notes route in Phase 2) -------------------------------------------------------------------
    def resolve(self, request: Any, auth: Any, *, request_id: str, policy: str, consultation_id: Any, required_code: str) -> BoundConsultation:
        try:
            identity = self._identity(request, auth, request_id=request_id, policy=policy, required_code=required_code)
            record = self._owned(identity, auth, consultation_id)
            resolved = self._resolver(PersistedSessionReferences(record)).resolve(
                request, auth, request_id=request_id, policy=policy, settings=self._settings, required_code=required_code,
                patient_id=record.patient_id, appointment_id=record.appointment_id, encounter_id=record.encounter_id)
            expected = (record.tenant_key, str(record.provider_id), str(record.doctor_id), str(record.patient_id), str(record.appointment_id),
                        None if record.encounter_id is None else str(record.encounter_id))
            if resolved.fingerprint != expected:
                raise _refuse("consultation_changed")
            if (resolved.poc.tenant_id, resolved.poc.patient_id, resolved.poc.doctor_ref, resolved.poc.appointment_ref) != (
                    record.poc.tenant_id, record.poc.patient_ref, record.poc.doctor_ref, record.poc.appointment_ref):
                raise _refuse("poc_reference_changed")
            return BoundConsultation(record, resolved, DbActor.doctor(auth.staff, resolved.tenant_id))
        finally:
            self._db.rollback()                                                # read only: release whatever the reads held

    def list_for_appointment(self, request: Any, auth: Any, *, request_id: str, policy: str, patient_id: Any, appointment_id: Any,
                             required_code: str) -> list[ConsultationSessionRecord]:
        """The caller's stored sessions of ONE consultation that the resolver proves for this request (no session of anyone else's)."""
        try:
            resolved = self._resolver(NewSessionReferences()).resolve(
                request, auth, request_id=request_id, policy=policy, settings=self._settings, required_code=required_code,
                patient_id=patient_id, appointment_id=appointment_id)
            self._act_for(auth, resolved.tenant_id)
            rows = self._repo.list_owned_for_appointment(provider_id=entity_ref(resolved.provider_ref),
                                                         doctor_id=entity_ref(resolved.doctor_ref),
                                                         appointment_id=entity_ref(resolved.appointment_ref))
            return [r for r in rows if r.patient_id == entity_ref(resolved.patient_ref) and r.tenant_key == resolved.tenant_id]
        finally:
            self._db.rollback()

    # --- finish -------------------------------------------------------------------------------------------------------------------------
    def finish(self, request: Any, auth: Any, *, request_id: str, policy: str, consultation_id: Any, expected_revision: int,
               status: str = "closed") -> ConsultationSessionRecord:
        try:
            identity = self._identity(request, auth, request_id=request_id, policy=policy, required_code=CLINICAL_NOTES_GENERATE)
            record = self._owned(identity, auth, consultation_id)
            if not record.is_open:
                raise SessionStateRefused("SESSION_NOT_OPEN")
            try:
                now = self._now()
                lease = AgentLeaseRepository(self._db).get(record.id) if self._settings.consultation_agent_enabled else None
                if status == "closed" and lease is not None and lease.live(now):
                    done = self._repo.begin_close(record, expected_revision=expected_revision, now=now)
                else:
                    done = self._repo.finish(record, expected_revision=expected_revision, status=status, now=now)
                    encounter_link.complete(self._db, encounter_id=record.encounter_id, provider_id=record.provider_id,
                                            appointment_id=record.appointment_id, now=now)
            except SessionConflict as conflict:
                raise SessionStateRefused(conflict.code) from None
            self._db.commit()
            return done
        except BaseException:
            self._db.rollback()
            raise

    # --- consent ------------------------------------------------------------------------------------------------------------------------
    def _at_ms(self, record: ConsultationSessionRecord, now: datetime) -> int:
        at = int((now - record.timeline_origin).total_seconds() * 1000)
        if at < 0:
            raise SessionStateRefused("CLOCK_BEFORE_SESSION")
        return at

    def _append(self, record: ConsultationSessionRecord, *, role: str, action: str, method: str, text_version: Optional[str],
                actor_kind: Optional[str] = None) -> Optional[ConsentRecord]:
        if method not in CONSENT_METHODS:
            raise ValueError("unknown consent method")
        current = latest_for_role(self._repo.consents(record.id), role)
        if action == "granted":
            if not record.is_open:
                raise SessionStateRefused("SESSION_NOT_OPEN")
            reason = self._repo.recording_refusal(provider_id=record.provider_id, doctor_id=record.doctor_id, patient_id=record.patient_id,
                                                  appointment_id=record.appointment_id)
            if reason is not None:
                raise SessionStateRefused(reason)
            if current is not None and current.action == "granted":
                return current                                             # already active: the same consent, no new row
        elif current is None or current.action != "granted":
            return None                                                    # nothing active to withdraw
        now = self._now()
        try:
            row = self._repo.append_consent(record, role=role, action=action, method=method, text_version=text_version,
                                            at_ms=self._at_ms(record, now), now=now, actor_kind=actor_kind)
            self._db.commit()
        except IntegrityError:
            self._db.rollback()
            raise SessionStateRefused("CONSENT_CHANGED") from None             # a concurrent consent row took the same position: read again
        return row

    def doctor_consent(self, request: Any, auth: Any, *, request_id: str, policy: str, consultation_id: Any, action: str,
                       method: str = "in_call_button", text_version: str = DEFAULT_CONSENT_TEXT_VERSION) -> Optional[ConsentRecord]:
        """``granted``: the doctor's recording acknowledgement (full proof). ``withdrawn``: the doctor stops recording (owner only, any time)."""
        if action not in ("granted", "withdrawn"):
            raise ValueError("action is granted or withdrawn")
        try:
            if action == "granted":
                record = self.resolve(request, auth, request_id=request_id, policy=policy, consultation_id=consultation_id,
                                      required_code=CLINICAL_NOTES_GENERATE).session
            else:
                identity = self._identity(request, auth, request_id=request_id, policy=policy, required_code=CLINICAL_NOTES_GENERATE)
                record = self._owned(identity, auth, consultation_id)
            return self._append(record, role="doctor", action=action, method=method, text_version=text_version)
        except BaseException:
            self._db.rollback()
            raise

    # --- the patient --------------------------------------------------------------------------------------------------------------------
    def patient_access(self, patient: Any, *, consultation_id: Any) -> tuple[PatientDoor, ConsultationSessionRecord]:
        """The one consultation of a VERIFIED patient, and the door it was read through. Every mismatch is the same refusal. Used by consent and by the room join,
        so the two can never disagree about who the patient is. Two proofs are accepted: a verified phone credential for joining (the agents' channel), or a
        signed-in patient ACCOUNT (the patient portal). Who the patient is, and at which provider he has bookings, is decided first, from the bookings; the
        database is then asked as exactly that patient, and answers only for his own consultations."""
        cid = parse_entity(consultation_id)
        for provider_id, patient_id in self._patient_scopes(patient):
            door = PatientDoor(self._db, provider_id=provider_id, patient_id=patient_id)
            rows = door.sessions(cid)
            record = _session_record(rows[0]) if rows else None
            if record is not None and (record.id, record.provider_id, record.patient_id) == (cid, provider_id, patient_id) and (
                    isinstance(patient, PatientAccount) or self._phone_matches(self._repo.appointment_phone(record), patient)):
                return door, record
        raise _refuse("patient_not_participant")

    def patient_session(self, patient: Any, *, consultation_id: Any) -> ConsultationSessionRecord:
        return self.patient_access(patient, consultation_id=consultation_id)[1]

    def open_for_patient(self, account: PatientAccount) -> list[tuple[ConsultationSessionRecord, list[ConsentRecord]]]:
        """The signed-in patient's open consultations at every provider he has bookings with, newest first, each with its consent history."""
        out = []
        for provider_id, patient_id in self._patient_scopes(account):
            door = PatientDoor(self._db, provider_id=provider_id, patient_id=patient_id)
            out += [(_session_record(r), [_consent_record(c) for c in door.consents(r.id)]) for r in door.sessions()]
        return sorted(out, key=lambda x: x[0].opened_at, reverse=True)[:20]

    def _patient_scopes(self, patient: Any) -> list[tuple[int, int]]:
        if isinstance(patient, PatientAccount):
            return [(p, patient.patient_id) for p in self._repo.providers_of_patient(patient.patient_id)]
        if not isinstance(patient, VerifiedPatient):
            raise _refuse("not_a_verified_patient")
        if JOIN_CONSULTATION_OPERATION not in patient.operations:
            raise _refuse("patient_operation_missing")
        return [(patient.provider_id, p) for p in self._patients_of_phone(patient)]

    def _phone_matches(self, phone: Any, patient: VerifiedPatient) -> bool:
        return (isinstance(phone, str) and bool(phone) and isinstance(patient.phone_hash, str)
                and hmac.compare_digest(hash_phone(self._settings, phone), patient.phone_hash))

    def _patients_of_phone(self, patient: VerifiedPatient) -> list[int]:
        """The patients whose confirmed appointment, around today at this provider, carries the proven phone (a family may share one)."""
        rows = self._repo.online_appointment_phones(provider_id=patient.provider_id, around=self._now().date())
        return sorted({pid for pid, phone in rows if self._phone_matches(phone, patient)})[:10]

    def patient_consent(self, patient: Any, *, consultation_id: Any, action: str, method: str = "in_call_button",
                        text_version: str = DEFAULT_CONSENT_TEXT_VERSION) -> Optional[ConsentRecord]:
        """The patient's own consent (``granted``) or withdrawal, from a verified patient credential. Every mismatch is the same refusal. The same rules as the
        doctor's, checked here for a clear answer and again by the procedure that writes the row."""
        if action not in CONSENT_ACTIONS or method not in CONSENT_METHODS:
            raise ValueError("invalid consent")
        door, record = self.patient_access(patient, consultation_id=consultation_id)
        if action == "granted":
            if not record.is_open:
                raise SessionStateRefused("SESSION_NOT_OPEN")
            reason = self._repo.recording_refusal(provider_id=record.provider_id, doctor_id=record.doctor_id, patient_id=record.patient_id,
                                                  appointment_id=record.appointment_id)
            if reason is not None:
                raise SessionStateRefused(reason)
        now = self._now()
        self._at_ms(record, now)
        try:
            row = door.add_consent(record.id, action=action, text_version=text_version if action == "granted" else None, method=method, consent_id=uuid4(), now=now)
        except IntegrityError:
            raise SessionStateRefused("CONSENT_CHANGED") from None             # a concurrent consent row took the same position: read again
        return None if row is None else _consent_record(row)


# ------------------------------------------------------------------ the PoC ConsentGate's source
class SqlConsentSource:
    """``poc.consent_gate.ConsentSource`` over the stored history. Each check opens its own session, reads, and ends: a check that starts after a
    withdrawal was committed sees it (read committed, one database). A database failure raises ``unavailable`` (pass the PoC's
    ``ConsentUnavailable`` when wiring the gate), never an "active" answer."""

    def __init__(self, session_factory: Callable[[], Session], *, unavailable: type[Exception] = ConsentSourceUnavailable) -> None:
        self._factory = session_factory
        self._unavailable = unavailable

    def check(self, session_ref: str) -> ConsentState:
        try:
            db = self._factory()
            try:
                repo = ConsultationSessionRepository(db)
                record = repo.get_by_session_ref(session_ref)
                if record is None:
                    return ConsentState(False, None, None)
                # closing counts as open HERE only: what was said before the doctor's end is still finished (a withdrawal still stops it at once)
                return evaluate_consent(repo.consents(record.id), session_open=record.is_unfinished,
                                        appointment_recordable=repo.appointment_recordable(record))
            finally:
                db.rollback()
                db.close()
        except SQLAlchemyError:
            raise self._unavailable("consent source unavailable") from None
