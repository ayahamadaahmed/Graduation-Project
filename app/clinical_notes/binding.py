"""Consultation binding resolver, B1.3: proves that ONE consultation belongs to the verified doctor and provider, and only then names it for Clinical Notes.

    resolve(request, auth, ids...)  ->  ResolvedConsultation  ->  .identity_binding()  ->  notes_compat.IdentityBinding

It is the only code that creates an ``IdentityBinding``. It never takes a tenant, a doctor or a permission from the request: the caller is rebuilt from the
verified Backend context by the B1.2 adapter (``build_note_identity``: doctor role, active membership, ``providers.tenant_key``, ``enforce`` policy, the
context stored on THIS request), and only the three consultation ids (patient, appointment, optional encounter) come from the client, to be PROVEN, never believed.

Rules, all checked by ONE read-only query (``ClinicalNoteBindingRepository``) before anything is built:
  1 the doctor exists, is active, is VERIFIED and belongs to the authenticated provider;
  2 the patient has an active patient-provider profile at this provider;
  3 the appointment belongs to this provider, doctor and patient, with status confirmed or completed (status alone authorizes nothing: 1 and 2 must hold too);
  4 an encounter, when given, belongs to this provider, doctor and patient, is not cancelled, is unlinked or linked to this appointment, and is at no branch
    or at a granted one;
  5 BRANCH AUTHORIZATION (B1.4.1, Option A, decided 2026-11-30): the appointment's branch is one the verified staff context was granted
    (``StaffScope.branch_ids``: active ``staff_branch_access`` grants on ACTIVE branches, read from the database on every request), that branch is active, and
    an ACTIVE ``doctor_branches`` row links this doctor to it. An empty grant, ``None`` (all branches) and any other shape refuse BEFORE a query exists;
  6 every reference satisfies Clinical Notes' reference rule, and the Consultation PoC side is named by an explicit ``PocReferenceMap`` (never assumed equal).

Any failure, a missing row, another provider's row, another doctor's row, a malformed id and an unmapped PoC reference alike, raises the SAME
``ConsultationRefused`` (the route answers one fixed 404 ``CONSULTATION_NOT_FOUND``). ``ConsultationRefused.reason`` is a short code for the server log only.
Identity failures (``IdentityRefused``, B1.2) are not hidden: they say nothing about any consultation.

``revalidate`` resolves again from the database and refuses unless the consultation is still the same one. Use it at EVERY step after the first (view, edit,
approve and reject, each with its own ``required_code``) and always at final approval (decisions D-B1-5 and B1.4.1): an appointment cancelled, reassigned or
moved to another branch, or a branch grant, doctor assignment or doctor verification revoked after the draft, stops the very next call. Nothing is cached; nothing here writes, creates an
encounter, or touches the EHR. A database error propagates (the route answers 503) and never produces a binding.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Iterable, Optional, Protocol

from app.clinical_notes.entity_ids import entity_ref, is_entity_id
from app.clinical_notes.identity import REFERENCE, NoteIdentity, build_note_identity
from app.core.config import Settings
from app.repositories.clinical_note_binding_repository import BindingFacts

logger = logging.getLogger("uvicorn.error")

PUBLIC_CODE = "CONSULTATION_NOT_FOUND"
PUBLIC_MESSAGE = "Consultation not found."
SYNTHETIC_ENVIRONMENTS = ("development", "test")
MAX_BRANCH_IDS = 100                 # the same bound as the repository (and as the Provider Admin grant route): a larger set is refused, never truncated


class ConsultationRefused(Exception):
    """One answer for every way a consultation can be unusable. ``reason`` is for the server log only and is never shown to the client."""

    def __init__(self, reason: str) -> None:
        super().__init__(PUBLIC_MESSAGE)
        self.reason = reason
        self.code = PUBLIC_CODE


def _refuse(reason: str) -> ConsultationRefused:
    logger.warning("clinical_notes_binding_refused reason=%s", reason)          # the reason code only: no id, no name, no value
    return ConsultationRefused(reason)


def parse_entity(value: Any, reason: str = "malformed_id") -> int:
    """A patient, appointment, encounter or consultation id: a positive ``int`` or its one canonical text form. Everything else is refused before a query exists."""
    try:
        return entity_ref(value)
    except ValueError:
        raise _refuse(reason) from None


# ------------------------------------------------------------------ the Consultation PoC side
@dataclass(frozen=True)
class PocReferences:
    """How the same tenant, patient, doctor and appointment are named inside the Consultation PoC's records."""

    tenant_id: str
    patient_id: str = field(repr=False)
    doctor_ref: str = field(repr=False)
    appointment_ref: str = field(repr=False)


class PocReferenceMap(Protocol):
    def lookup(self, *, tenant_id: str, patient_ref: str, doctor_ref: str, appointment_ref: str) -> Optional[PocReferences]:
        """The PoC names for these Backend references, or None. Never guess, never derive."""
        ...


@dataclass(frozen=True)
class SyntheticPocEntry:
    tenant_id: str
    patient_ref: str = field(repr=False)
    doctor_ref: str = field(repr=False)
    appointment_ref: str = field(repr=False)
    poc: PocReferences = field(repr=False)

    @classmethod
    def same_names(cls, *, tenant_id: str, patient_ref: str, doctor_ref: str, appointment_ref: str) -> "SyntheticPocEntry":
        """A SYNTHETIC consultation whose PoC records use the Backend's own ids. Must still be listed explicitly: nothing is mapped by default."""
        return cls(tenant_id, patient_ref, doctor_ref, appointment_ref, PocReferences(tenant_id, patient_ref, doctor_ref, appointment_ref))


class SyntheticPocReferenceMap:
    """The ONLY PocReferenceMap in B1: a fixed list of synthetic consultations. It answers exactly the combinations it was given and None for everything
    else, so a real consultation can never be mapped by accident (decision D-B1-3: real mapping is decided in B2/B3). It refuses to exist outside the
    development and test environments, rejects ambiguous entries, and is immutable."""

    def __init__(self, entries: Iterable[SyntheticPocEntry], *, settings: Settings) -> None:
        if not isinstance(settings, Settings) or settings.app_env.lower() not in SYNTHETIC_ENVIRONMENTS:
            raise RuntimeError("the synthetic PoC reference map exists only when APP_ENV is development or test")
        table: dict[tuple[str, str, str, str], PocReferences] = {}
        poc_seen: set[tuple[str, str, str, str]] = set()
        for entry in entries:
            if not isinstance(entry, SyntheticPocEntry):
                raise TypeError("SyntheticPocEntry required")
            key = (entry.tenant_id, entry.patient_ref, entry.doctor_ref, entry.appointment_ref)
            poc_key = (entry.poc.tenant_id, entry.poc.patient_id, entry.poc.doctor_ref, entry.poc.appointment_ref)
            for value in key + poc_key:
                if not isinstance(value, str) or REFERENCE.fullmatch(value) is None:
                    raise ValueError("a synthetic reference is outside the Clinical Notes reference rule")
            if key in table or poc_key in poc_seen:
                raise ValueError("ambiguous synthetic mapping: each Backend consultation and each PoC consultation may be listed once")
            table[key] = entry.poc
            poc_seen.add(poc_key)
        self._table = MappingProxyType(table)

    def lookup(self, *, tenant_id: str, patient_ref: str, doctor_ref: str, appointment_ref: str) -> Optional[PocReferences]:
        return self._table.get((tenant_id, patient_ref, doctor_ref, appointment_ref))


# ------------------------------------------------------------------ the result
@dataclass(frozen=True)
class ResolvedConsultation:
    """A consultation that passed every check for the verified caller. Holds identifiers only: no name, phone, note or transcript."""

    identity: NoteIdentity = field(repr=False)
    tenant_id: str
    provider_ref: str = field(repr=False)
    doctor_ref: str = field(repr=False)
    patient_ref: str = field(repr=False)
    appointment_ref: str = field(repr=False)
    encounter_ref: Optional[str] = field(repr=False)
    poc: PocReferences = field(repr=False)

    def __repr__(self) -> str:
        return "ResolvedConsultation(<identifiers hidden>)"

    @property
    def fingerprint(self) -> tuple:
        """What must still be true at approval: the same tenant, provider, doctor, patient, appointment and encounter."""
        return (self.tenant_id, self.provider_ref, self.doctor_ref, self.patient_ref, self.appointment_ref, self.encounter_ref)

    def identity_binding(self, binding_class: Optional[type] = None) -> Any:
        """The Clinical Notes ``IdentityBinding``. ``notes_compat.IdentityBinding`` is imported only here, only after every check has passed."""
        if binding_class is None:
            try:
                from app.clinical_notes.notes_compat import IdentityBinding as binding_class   # noqa: N813 - imported late on purpose
            except ImportError:
                raise _refuse("agent_unavailable") from None
        try:
            return binding_class(
                tenant_id=self.tenant_id, doctor_ref=self.doctor_ref, patient_ref=self.patient_ref, appointment_ref=self.appointment_ref,
                encounter_ref=self.encounter_ref, provider_ref=self.provider_ref,
                poc_tenant_id=self.poc.tenant_id, poc_patient_id=self.poc.patient_id, poc_doctor_ref=self.poc.doctor_ref,
                poc_appointment_ref=self.poc.appointment_ref)
        except Exception:                                  # the Agent's ContractViolation: any reference outside its rule
            raise _refuse("binding_rejected") from None


# ------------------------------------------------------------------ the resolver
class BindingReader(Protocol):
    def check(self, *, provider_id: int, doctor_id: int, patient_id: int, appointment_id: int, branch_ids: frozenset,
              encounter_id: Optional[int] = None) -> BindingFacts:
        ...


class ConsultationBindingResolver:
    __slots__ = ("_reader", "_poc")

    def __init__(self, reader: BindingReader, poc_map: PocReferenceMap) -> None:
        self._reader = reader
        self._poc = poc_map

    @staticmethod
    def _granted_branches(auth: Any) -> frozenset:
        """The branches this VERIFIED request may touch: ``auth.scope.branch_ids``, which the trust layer rebuilt from the database for this request. ``None``
        (every branch: a Provider Admin) is not accepted here, an empty set means no grant, and anything that is not a bounded frozenset of integer ids is refused."""
        granted = getattr(getattr(auth, "scope", None), "branch_ids", None)
        if granted is None:
            raise _refuse("branch_scope_not_a_doctor_grant")
        if not isinstance(granted, frozenset) or any(not is_entity_id(item) for item in granted):
            raise _refuse("branch_scope_invalid")
        if not granted:
            raise _refuse("no_branch_grant")
        if len(granted) > MAX_BRANCH_IDS:
            raise _refuse("branch_scope_too_large")
        return granted

    def resolve(self, request: Any, auth: Any, *, request_id: str, policy: str, settings: Settings, required_code: str,
                patient_id: Any, appointment_id: Any, encounter_id: Any = None) -> ResolvedConsultation:
        # 1 the caller: rebuilt from the verified Backend context (doctor role, tenant, enforce, this request). Raises IdentityRefused, not ConsultationRefused.
        identity = build_note_identity(request, auth, request_id=request_id, policy=policy, settings=settings, required_code=required_code)
        # 2 the ids the client named: parsed before any query exists
        patient = parse_entity(patient_id)
        appointment = parse_entity(appointment_id)
        encounter = None if encounter_id is None else parse_entity(encounter_id)
        provider, doctor = entity_ref(identity.provider_ref), entity_ref(identity.doctor_ref)
        # 3 the branches this verified caller was granted, from the context the trust layer stored on THIS request (never from the client); empty refuses here
        branches = self._granted_branches(auth)
        # 4 one read-only query, every condition bound to the verified provider, doctor and branch grants
        facts = self._reader.check(provider_id=provider, doctor_id=doctor, patient_id=patient, appointment_id=appointment, branch_ids=branches,
                                   encounter_id=encounter)
        if not isinstance(facts, BindingFacts):
            raise _refuse("invalid_facts")
        if not facts.doctor_active:
            raise _refuse("doctor_not_active_in_provider")
        if not facts.doctor_verified:
            raise _refuse("doctor_not_verified")
        if not facts.profile_active:
            raise _refuse("patient_profile_not_active")
        if not facts.appointment_eligible:
            raise _refuse("appointment_not_eligible")
        if not facts.branch_in_scope:
            raise _refuse("branch_not_granted")
        if not facts.branch_active:
            raise _refuse("branch_not_active")
        if not facts.doctor_assigned:
            raise _refuse("doctor_not_assigned_to_branch")
        if encounter is not None and facts.encounter_ok is not True:
            raise _refuse("encounter_not_eligible")
        if encounter is None and facts.encounter_ok is not None:
            raise _refuse("invalid_facts")
        # 5 the PoC side, only now, and only from the explicit map
        patient_ref, appointment_ref = str(patient), str(appointment)
        poc = self._poc.lookup(tenant_id=identity.tenant_id, patient_ref=patient_ref, doctor_ref=identity.doctor_ref, appointment_ref=appointment_ref)
        if not isinstance(poc, PocReferences):
            raise _refuse("poc_reference_unmapped")
        for value in (poc.tenant_id, poc.patient_id, poc.doctor_ref, poc.appointment_ref):
            if not isinstance(value, str) or REFERENCE.fullmatch(value) is None:
                raise _refuse("poc_reference_invalid")
        return ResolvedConsultation(
            identity=identity, tenant_id=identity.tenant_id, provider_ref=identity.provider_ref, doctor_ref=identity.doctor_ref,
            patient_ref=patient_ref, appointment_ref=appointment_ref, encounter_ref=None if encounter is None else str(encounter), poc=poc)

    def revalidate(self, request: Any, auth: Any, *, request_id: str, policy: str, settings: Settings, required_code: str,
                   resolved: ResolvedConsultation) -> ResolvedConsultation:
        """At every step after the first and always at final approval: prove it all again from the database for THIS request's caller (including the branch
        grant, the doctor's assignment to the branch and the doctor's verification); refuse unless it is still the same consultation."""
        if not isinstance(resolved, ResolvedConsultation):
            raise _refuse("invalid_previous_binding")
        again = self.resolve(request, auth, request_id=request_id, policy=policy, settings=settings, required_code=required_code,
                             patient_id=resolved.patient_ref, appointment_id=resolved.appointment_ref, encounter_id=resolved.encounter_ref)
        if again.fingerprint != resolved.fingerprint:
            raise _refuse("consultation_changed")
        return again
