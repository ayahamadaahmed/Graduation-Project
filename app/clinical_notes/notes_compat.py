"""What the Backend's SQL note store (B3) and binding used to import from the missing ``clinical_notes_agent`` package, rebuilt on the Clinical Notes
folder that IS in the project (``medscribe``: ReviewService, NoteGenerator, ConsultationInput, ReviewerContext). (MedMind integration, 2026-12-07.)

Nothing of the working review logic is rewritten: SOAP generation, grounding, review, edit, reject, speaker correction and approval stay in
``medscribe.core``. This module only supplies the thin glue those names stood for:

    ReviewRefused          a short code (the store uses it for a missing link, a mismatch, a duplicate)
    IdentityBinding        the verified references of ONE consultation (checked here: non-empty references, nothing else is accepted)
    ConsultationSidecar    codes, numbers and references that travel with a note WITHOUT text (how each transcript line was attributed, completeness)
    NoteLink               a note's one link to its consultation, stored in the same transaction as the note
    AuditLog               codes-only events (no text, no id of a person)
    ConsultationReviewWorkflow.start_draft   consent check -> identity check -> ``ReviewService.create_draft`` -> link -> audit
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

_FORBIDDEN_IN_AUDIT = ("text", "note", "soap", "transcript", "name", "phone", "content")


class ReviewRefused(Exception):
    """A short public code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class IdentityBinding:
    tenant_id: str
    doctor_ref: str = field(repr=False)
    patient_ref: str = field(repr=False)
    appointment_ref: str = field(repr=False)
    encounter_ref: Optional[str] = field(repr=False)
    provider_ref: str = field(repr=False)
    poc_tenant_id: str = field(repr=False)
    poc_patient_id: str = field(repr=False)
    poc_doctor_ref: str = field(repr=False)
    poc_appointment_ref: str = field(repr=False)

    def __post_init__(self) -> None:
        for name in ("tenant_id", "doctor_ref", "patient_ref", "appointment_ref", "provider_ref", "poc_tenant_id", "poc_patient_id", "poc_doctor_ref",
                     "poc_appointment_ref"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value or value != value.strip():
                raise ValueError("a reference is not valid")
        if self.encounter_ref is not None and (not isinstance(self.encounter_ref, str) or not self.encounter_ref):
            raise ValueError("a reference is not valid")


_SEGMENT_FIELDS = ("segment_id", "utterance_seq", "epoch", "start_ms", "end_ms", "source_participant_seq", "source_track_seq", "track_owner_role",
                   "speaker_status", "note_speaker", "proposed_role", "proposal_method", "reason", "provisional_score", "attribution_seq", "decided_by",
                   "text_revised", "needs_review", "review_note")


@dataclass(frozen=True)
class SegmentSidecar:
    segment_id: str
    utterance_seq: int
    epoch: int
    start_ms: int
    end_ms: int
    source_participant_seq: Optional[int]
    source_track_seq: Optional[int]
    track_owner_role: Optional[str]
    speaker_status: str                      # attributed | unknown | confirmed_by_doctor
    note_speaker: str                        # what the note was generated with: doctor | patient | unknown
    proposed_role: Optional[str]
    proposal_method: Optional[str]
    reason: Optional[str]
    provisional_score: Optional[float]
    attribution_seq: Optional[int]
    decided_by: Optional[str]
    text_revised: bool
    needs_review: bool
    review_note: Optional[str]
    evidence_codes: tuple = ()

    def to_protected_dict(self) -> dict:
        d = {k: getattr(self, k) for k in _SEGMENT_FIELDS}
        d["evidence_codes"] = list(self.evidence_codes)
        return d


@dataclass(frozen=True)
class ConsultationSidecar:
    adapter_version: str
    policy_version: str
    time_base: str
    tenant_id: str
    session_id: str
    appointment_ref: str
    patient_ref: str
    doctor_ref: str
    encounter_ref: Optional[str]
    provider_ref: Optional[str]
    consent: dict
    completeness: dict
    excluded: tuple
    segments: tuple
    binding_digest: str

    def to_protected_dict(self) -> dict:
        return {"adapter_version": self.adapter_version, "policy_version": self.policy_version, "time_base": self.time_base, "tenant_id": self.tenant_id,
                "session_id": self.session_id, "appointment_ref": self.appointment_ref, "patient_ref": self.patient_ref, "doctor_ref": self.doctor_ref,
                "encounter_ref": self.encounter_ref, "provider_ref": self.provider_ref, "consent": dict(self.consent),
                "completeness": dict(self.completeness), "excluded": [[c, n] for c, n in self.excluded],
                "segments": [s.to_protected_dict() for s in self.segments], "binding_digest": self.binding_digest}


@dataclass(frozen=True)
class NoteLink:
    note_id: str
    tenant_id: str
    doctor_ref: str = field(repr=False)
    patient_ref: str = field(repr=False)
    sidecar: Any = field(repr=False)
    poc_tenant_id: str = field(repr=False)
    consent_epoch: int
    requires_doctor_review: bool
    review_reasons: tuple = ()
    warnings: tuple = ()


class AuditLog:
    """Codes-only events kept in memory for the request (the Backend's own audit tables are separate); a key that could carry text is refused."""

    def __init__(self) -> None:
        self.events: list = []

    def record(self, action: str, outcome: str, **kwargs: Any) -> dict:
        if any(k.lower() in _FORBIDDEN_IN_AUDIT for k in kwargs):
            raise ValueError("an audit event carries codes only")
        event = {"action": action, "outcome": outcome, **{k: v for k, v in kwargs.items() if isinstance(v, (str, int, float, bool, type(None)))}}
        self.events.append(event)
        return event


class ConsultationReviewWorkflow:
    """Draft creation around ``ReviewService``. The consent probe is REQUIRED and is the caller's: this class never answers "yes" on its own."""

    def __init__(self, *, service: Any, identity: IdentityBinding, consent: Any, links: Any, audit: AuditLog) -> None:
        if consent is None:
            raise ValueError("a consent probe is required")
        self.service, self.identity, self.consent, self.links, self.audit = service, identity, consent, links, audit

    async def start_draft(self, ctx: Any, *, segments: Sequence[Any], sidecar: ConsultationSidecar, consent_epoch: int, requires_doctor_review: bool,
                          review_reasons: tuple = (), warnings: tuple = (), language: Any = None) -> Any:
        from medscribe.domain.consultation import ConsultationInput
        from medscribe.domain.enums import Language

        ident = self.identity
        try:
            if not self.consent.allows():
                raise ReviewRefused("consent_not_active")
            if ctx.tenant_id != ident.tenant_id or ctx.doctor_ref != ident.doctor_ref:
                raise ReviewRefused("identity_mismatch")
            request = ConsultationInput(tenant_id=ident.tenant_id, provider_ref=ident.provider_ref, patient_ref=ident.patient_ref,
                                        doctor_ref=ident.doctor_ref, encounter_ref=ident.encounter_ref,
                                        language=language or Language.AUTO, segments=list(segments))
            result = await self.service.create_draft(ctx, request)
            self.links.add(NoteLink(note_id=result.draft.note_id, tenant_id=ident.tenant_id, doctor_ref=ident.doctor_ref, patient_ref=ident.patient_ref,
                                    sidecar=sidecar, poc_tenant_id=ident.poc_tenant_id, consent_epoch=int(consent_epoch),
                                    requires_doctor_review=bool(requires_doctor_review), review_reasons=tuple(review_reasons), warnings=tuple(warnings)))
            self.audit.record("start_draft", "ok", segments=len(segments))
            return result
        except ReviewRefused as refused:
            self.audit.record("start_draft", "refused", code_=refused.code)
            raise
        except Exception as error:  # noqa: BLE001 - recorded by CLASS only (a message could carry text), then re-raised unchanged
            self.audit.record("start_draft", "failed", code_=type(error).__name__)
            raise
