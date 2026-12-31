"""Draft / review contracts: the object the doctor portal and backend exchange.

Invariants enforced here (state-transition *logic* lives in the review service):

* A note is created by the AI and must start as ``draft``.
* Only a clinician (with a reference) can edit, approve, reject or request
  regeneration. The AI author can only appear on the ``generated`` event.
* ``approved`` requires an approval record that points at the latest version,
  was made by a clinician, and acknowledges every blocking flag on that version.
* A note is tied to the exact transcript it came from by a SHA-256 hash.
"""
from __future__ import annotations

from typing import Dict, FrozenSet, List, Literal, Optional

from pydantic import AwareDatetime, Field, field_validator, model_validator

from .base import DomainModel
from .consultation import ProcessedTranscript
from .enums import NoteStatus, OutputLanguage, ReviewAction, Speaker
from .soap import SOAPNote
from .types import SCHEMA_VERSION, Ref, new_id, utcnow
from .validation import ValidationReport


class Author(DomainModel):
    kind: Literal["ai", "clinician"]
    ref: Optional[Ref] = None  # clinician reference; not used for the AI author

    @model_validator(mode="after")
    def _clinician_needs_ref(self) -> "Author":
        if self.kind == "clinician" and self.ref is None:
            raise ValueError("a clinician author requires a reference")
        if self.kind == "ai" and self.ref is not None:
            raise ValueError("the AI author must not carry a clinician reference")
        return self


class GenerationMetadata(DomainModel):
    """How the draft was produced. Measured values only, never estimates."""

    model_name: Optional[str] = Field(default=None, max_length=100)
    provider: Optional[str] = Field(default=None, max_length=100)
    prompt_version: str = Field(min_length=1, max_length=50)
    schema_version: str = SCHEMA_VERSION
    llm_calls: int = Field(default=0, ge=0)
    repair_retries: int = Field(default=0, ge=0)
    prompt_tokens: Optional[int] = Field(default=None, ge=0)  # as reported by the provider
    completion_tokens: Optional[int] = Field(default=None, ge=0)
    stage_latency_ms: Dict[str, float] = Field(default_factory=dict)

    @field_validator("stage_latency_ms")
    @classmethod
    def _non_negative(cls, v: Dict[str, float]) -> Dict[str, float]:
        if any(x < 0 for x in v.values()):
            raise ValueError("latencies must be non-negative")
        return v


class NoteVersion(DomainModel):
    version: int = Field(ge=1)
    soap: SOAPNote
    validation: ValidationReport
    author: Author
    created_at: AwareDatetime = Field(default_factory=utcnow)
    change_summary: Optional[str] = Field(default=None, max_length=500, repr=False)


_ACTION_STATUS = {
    ReviewAction.GENERATED: NoteStatus.DRAFT,
    ReviewAction.EDITED: NoteStatus.DRAFT,
    ReviewAction.APPROVED: NoteStatus.APPROVED,
    ReviewAction.REJECTED: NoteStatus.REJECTED,
    ReviewAction.REGENERATION_REQUESTED: NoteStatus.REGENERATION_REQUESTED,
}


class ReviewEvent(DomainModel):
    """Append-only audit entry for a note."""

    event_id: str = Field(default_factory=lambda: new_id("evt"), min_length=1, max_length=64)
    action: ReviewAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[NoteStatus] = None
    to_status: NoteStatus
    version: int = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=1000, repr=False)

    @model_validator(mode="after")
    def _consistent(self) -> "ReviewEvent":
        if self.to_status is not _ACTION_STATUS[self.action]:
            raise ValueError("to_status does not match the action")
        if self.action is ReviewAction.GENERATED:
            if self.actor.kind != "ai" or self.from_status is not None:
                raise ValueError("'generated' must be an AI event with no previous status")
        else:
            if self.actor.kind != "clinician":
                raise ValueError("only a clinician can perform this action")
            if self.from_status is None:
                raise ValueError("from_status is required")
        if self.action in (ReviewAction.REJECTED, ReviewAction.REGENERATION_REQUESTED):
            if not (self.reason and self.reason.strip()):
                raise ValueError("a reason is required for this action")
        return self


class ApprovalRecord(DomainModel):
    """Who approved which version.

    ``chart_checked_at`` and ``chart_fingerprint`` are set when the chart was read again at approval (see
    ``ReviewService``): the time of that read and a fingerprint of the allergies and medications found. Both or neither.
    """

    approved_by_ref: Ref
    approved_at: AwareDatetime = Field(default_factory=utcnow)
    version: int = Field(ge=1)
    acknowledged_flag_ids: List[str] = Field(default_factory=list)
    chart_checked_at: Optional[AwareDatetime] = None
    chart_fingerprint: Optional[str] = Field(default=None, min_length=64, max_length=64)

    @model_validator(mode="after")
    def _chart_check_is_complete(self) -> "ApprovalRecord":
        if (self.chart_checked_at is None) != (self.chart_fingerprint is None):
            raise ValueError("chart_checked_at and chart_fingerprint go together")
        return self


class NoteDraft(DomainModel):
    """A generated note plus everything needed to review it.

    ``tenant_id`` and the patient/doctor/encounter references are copied
    unchanged from the request so the backend can route and authorise it.
    """

    note_id: str = Field(default_factory=lambda: new_id("note"), min_length=1, max_length=64)
    tenant_id: Ref
    provider_ref: Optional[Ref] = None
    patient_ref: Optional[Ref] = None
    doctor_ref: Optional[Ref] = None
    encounter_ref: Optional[Ref] = None

    status: NoteStatus = NoteStatus.DRAFT
    output_language: OutputLanguage

    transcript: ProcessedTranscript
    transcript_sha256: str = Field(min_length=64, max_length=64)

    versions: List[NoteVersion] = Field(min_length=1)
    review_events: List[ReviewEvent] = Field(min_length=1)
    approval: Optional[ApprovalRecord] = None
    generation: GenerationMetadata

    created_at: AwareDatetime = Field(default_factory=utcnow)
    updated_at: AwareDatetime = Field(default_factory=utcnow)

    @property
    def current_version(self) -> NoteVersion:
        return self.versions[-1]

    @model_validator(mode="after")
    def _invariants(self) -> "NoteDraft":
        # transcript integrity
        if self.transcript_sha256 != self.transcript.sha256():
            raise ValueError("transcript_sha256 does not match the transcript")

        # versions: consecutive from 1, the first produced by the AI
        for expected, v in enumerate(self.versions, start=1):
            if v.version != expected:
                raise ValueError("versions must be numbered consecutively from 1")
        if self.versions[0].author.kind != "ai":
            raise ValueError("version 1 must be authored by the AI")
        if any(v.author.kind != "clinician" for v in self.versions[1:]):
            raise ValueError("later versions must be authored by a clinician")

        # events: start with 'generated', end in the current status
        if self.review_events[0].action is not ReviewAction.GENERATED:
            raise ValueError("the first review event must be 'generated'")
        if self.review_events[-1].to_status is not self.status:
            raise ValueError("status does not match the last review event")

        # approval record <-> status
        if self.status is NoteStatus.APPROVED:
            if self.approval is None:
                raise ValueError("an approved note requires an approval record")
            last = self.review_events[-1]
            if last.action is not ReviewAction.APPROVED or last.actor.ref != self.approval.approved_by_ref:
                raise ValueError("approval does not match the last review event")
            if self.approval.version != self.current_version.version:
                raise ValueError("approval must refer to the latest version")
            missing = set(self.current_version.validation.blocking_flag_ids) - set(
                self.approval.acknowledged_flag_ids
            )
            if missing:
                raise ValueError("blocking flags must be acknowledged before approval")
        elif self.approval is not None:
            raise ValueError("only an approved note may carry an approval record")
        return self


# ---------------------------------------------------------------------------
# Caller context and review requests (the contract with the backend / portal)
# ---------------------------------------------------------------------------


class ReviewerContext(DomainModel):
    """Identity and permissions asserted by the *authenticated backend*.

    The agent does not authenticate anyone. It only refuses to act without a
    context whose tenant matches the note and whose permissions allow the action.
    """

    tenant_id: Ref
    doctor_ref: Ref
    permissions: FrozenSet[str] = Field(default_factory=frozenset)
    request_id: Optional[Ref] = None


class EditNoteRequest(DomainModel):
    base_version: int = Field(ge=1)  # optimistic concurrency: the version being edited
    soap: SOAPNote
    change_summary: Optional[str] = Field(default=None, max_length=500, repr=False)


class ApproveNoteRequest(DomainModel):
    version: int = Field(ge=1)
    acknowledged_flag_ids: List[str] = Field(default_factory=list)


class RejectNoteRequest(DomainModel):
    reason: str = Field(min_length=3, max_length=1000, repr=False)


class RegenerationRequest(DomainModel):
    """Doctor's correction instructions. Treated as untrusted text like the transcript."""

    instructions: str = Field(min_length=3, max_length=1000, repr=False)


class CorrectSpeakersRequest(DomainModel):
    """The doctor's answer to review items: who spoke these transcript segments of the note (``doctor`` or ``patient``). ``version`` is the note
    version the doctor was looking at. The draft is made again with these segments as the doctor decided; the voice recording's own transcript and
    its automatic resolution are not changed."""

    version: int = Field(ge=1)
    segments: Dict[int, Speaker] = Field(min_length=1, max_length=50)

    @field_validator("segments")
    @classmethod
    def _doctor_or_patient(cls, v: Dict[int, Speaker]) -> Dict[int, Speaker]:
        if any(n < 1 for n in v) or any(role not in (Speaker.DOCTOR, Speaker.PATIENT) for role in v.values()):
            raise ValueError("segments are positive numbers, each given doctor or patient")

        return v
