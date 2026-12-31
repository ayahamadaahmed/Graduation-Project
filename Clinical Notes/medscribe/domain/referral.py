"""Referral contracts: what a referral draft says, and what the doctor decides about it.

A referral here is a DOCUMENT FOR A CLINICIAN TO DECIDE ON, not an action. Nothing in this module (or anywhere in the referral code) sends a
referral, books an appointment or contacts a patient or another provider. ``approved`` means "a clinician has read this and stands behind
it"; ``sent``, ``accepted``, ``declined`` and ``completed`` are facts a person records after they happened somewhere else. The schema
enforces what must always be true, not only the service:

* a referral starts as ``draft``, with exactly one event, the draft itself, written either by the AI (from a referral the doctor stated in
  an approved note) or by the doctor;
* only a clinician (with a reference) can edit, approve, discard, record that it was sent, accepted, declined or completed, or cancel it;
* a status other than ``draft`` always names the clinician who decided and when; ``draft`` never does;
* a referral that is approved, or past approval, always names a destination specialty;
* the history is a chain: every event starts from the status the one before it ended in;
* ``declined``, ``completed``, ``cancelled`` and ``discarded`` are final, and an approved referral's content is frozen (see
  ``CONTENT_FIELDS``): to change an approved referral, cancel it and draft a new one.

These rules mirror the database constraints of ``rf.referral`` and ``rf.referral_event`` (071_rf_tables.sql), so a state that the domain
accepts is one the database accepts, and a row read back that breaks them is refused.

Clinical text (``reason``, context items, evidence quotes) is PHI: it is kept out of ``repr`` and never put in an error message.
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .review import Author
from .types import MAX_QUOTE_CHARS, Ref, utcnow

MAX_REASON_CHARS = 1_500            # the reason for the referral
MAX_EVENT_REASON_CHARS = 1_000      # why a decision was taken
MAX_CONTEXT_ITEMS = 20
MAX_CONTEXT_CHARS = 500
MAX_EVIDENCE_QUOTES = 5
MAX_SPECIALTY_HINTS = 5
MAX_EVENTS = 200


class ReferralSpecialty(str, Enum):
    """The destination specialty. A controlled list: free text is never stored in its place."""

    INTERNAL_MEDICINE = "internal_medicine"
    CARDIOLOGY = "cardiology"
    PULMONOLOGY = "pulmonology"
    GASTROENTEROLOGY = "gastroenterology"
    ENDOCRINOLOGY = "endocrinology"
    NEPHROLOGY = "nephrology"
    NEUROLOGY = "neurology"
    PSYCHIATRY = "psychiatry"
    DERMATOLOGY = "dermatology"
    OPHTHALMOLOGY = "ophthalmology"
    ENT = "ent"
    ORTHOPEDICS = "orthopedics"
    UROLOGY = "urology"
    OBSTETRICS_GYNECOLOGY = "obstetrics_gynecology"
    PEDIATRICS = "pediatrics"
    GENERAL_SURGERY = "general_surgery"
    ONCOLOGY = "oncology"
    RHEUMATOLOGY = "rheumatology"
    HEMATOLOGY = "hematology"
    INFECTIOUS_DISEASE = "infectious_disease"
    DENTISTRY = "dentistry"
    PHYSIOTHERAPY = "physiotherapy"
    NUTRITION = "nutrition"
    OTHER = "other"


class ReferralUrgency(str, Enum):
    ROUTINE = "routine"
    SOON = "soon"
    URGENT = "urgent"


class ReferralStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    SENT = "sent"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    DISCARDED = "discarded"


class ReferralAction(str, Enum):
    DRAFTED = "drafted"
    EDITED = "edited"
    APPROVED = "approved"
    DISCARDED = "discarded"
    SENT = "sent"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ReferralSource(str, Enum):
    AI = "ai"
    CLINICIAN = "clinician"


_ACTION_STATUS = {
    ReferralAction.DRAFTED: ReferralStatus.DRAFT,
    ReferralAction.APPROVED: ReferralStatus.APPROVED,
    ReferralAction.DISCARDED: ReferralStatus.DISCARDED,
    ReferralAction.SENT: ReferralStatus.SENT,
    ReferralAction.ACCEPTED: ReferralStatus.ACCEPTED,
    ReferralAction.DECLINED: ReferralStatus.DECLINED,
    ReferralAction.COMPLETED: ReferralStatus.COMPLETED,
    ReferralAction.CANCELLED: ReferralStatus.CANCELLED,
}

# What a clinician may do from each status (EDITED keeps the status). Final statuses have nothing.
ALLOWED_ACTIONS = {
    ReferralStatus.DRAFT: frozenset({ReferralAction.EDITED, ReferralAction.APPROVED, ReferralAction.DISCARDED}),
    ReferralStatus.APPROVED: frozenset({ReferralAction.SENT, ReferralAction.CANCELLED}),
    ReferralStatus.SENT: frozenset({ReferralAction.ACCEPTED, ReferralAction.DECLINED, ReferralAction.COMPLETED, ReferralAction.CANCELLED}),
    ReferralStatus.ACCEPTED: frozenset({ReferralAction.COMPLETED, ReferralAction.CANCELLED}),
    ReferralStatus.DECLINED: frozenset(),
    ReferralStatus.COMPLETED: frozenset(),
    ReferralStatus.CANCELLED: frozenset(),
    ReferralStatus.DISCARDED: frozenset(),
}

# Actions that must say why: dropping a draft, a refusal by the destination, stopping something already approved.
REASON_REQUIRED = frozenset({ReferralAction.DISCARDED, ReferralAction.DECLINED, ReferralAction.CANCELLED})

FINAL_STATUSES = frozenset({ReferralStatus.DECLINED, ReferralStatus.COMPLETED, ReferralStatus.CANCELLED, ReferralStatus.DISCARDED})

# Statuses in which a destination specialty must be named. A draft may still lack one (the doctor has to choose); a discarded draft never
# became a referral.
SPECIALTY_REQUIRED_FROM = frozenset(ReferralStatus) - {ReferralStatus.DRAFT, ReferralStatus.DISCARDED}

# The fields a clinician edits while the referral is a draft; after approval they are frozen.
CONTENT_FIELDS = ("specialty", "reason", "urgency", "destination_ref")


def resulting_status(action: ReferralAction, current: ReferralStatus) -> ReferralStatus:
    """The status after ``action`` taken in ``current`` (an edit keeps it)."""

    return current if action is ReferralAction.EDITED else _ACTION_STATUS[action]


class ReferralContextItem(DomainModel):
    """One statement of the approved note, copied word for word: the clinical context the referral travels with. Never written by a model."""

    item_id: str = Field(min_length=1, max_length=64)
    field: str = Field(min_length=1, max_length=40, pattern=r"^[a-z_]+$")  # where it sits in the note (diagnoses, allergies, ...)
    text: str = Field(min_length=1, max_length=MAX_CONTEXT_CHARS, repr=False)
    uncertain: bool = False


class ReferralEvidence(DomainModel):
    """Where a referral came from: the approved note and its version, and for an AI draft the plan item the doctor stated it in. Quotes are
    that item's own transcript evidence (never text the model wrote)."""

    note_id: str = Field(min_length=1, max_length=64)
    note_version: int = Field(ge=1)
    source_item_id: Optional[str] = Field(default=None, min_length=1, max_length=64)  # None for a referral the doctor wrote
    source_uncertain: bool = False
    quotes: List[str] = Field(default_factory=list, max_length=MAX_EVIDENCE_QUOTES, repr=False)
    context: List[ReferralContextItem] = Field(default_factory=list, max_length=MAX_CONTEXT_ITEMS)
    # When the doctor's words named more than one specialty the draft names none; these are the ones that were named, for the doctor to choose from.
    specialty_hints: List[ReferralSpecialty] = Field(default_factory=list, max_length=MAX_SPECIALTY_HINTS)

    @field_validator("quotes")
    @classmethod
    def _quotes_ok(cls, v: List[str]) -> List[str]:
        if any(not q.strip() or len(q) > MAX_QUOTE_CHARS for q in v):
            raise ValueError("a quote is blank or too long")
        return v

    @model_validator(mode="after")
    def _unique_context(self) -> "ReferralEvidence":
        ids = [c.item_id for c in self.context]
        if len(ids) != len(set(ids)):
            raise ValueError("context items must be distinct")
        if len(self.specialty_hints) != len(set(self.specialty_hints)):
            raise ValueError("specialty hints must be distinct")
        return self


class ReferralEvent(DomainModel):
    """Append-only history entry of a referral."""

    event_id: str = Field(min_length=1, max_length=64)
    action: ReferralAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[ReferralStatus] = None
    to_status: ReferralStatus
    reason: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        return v or None

    @model_validator(mode="after")
    def _consistent(self) -> "ReferralEvent":
        if self.action is ReferralAction.DRAFTED:
            if self.from_status is not None or self.to_status is not ReferralStatus.DRAFT:
                raise ValueError("'drafted' starts a referral as a draft, with no previous status")
        else:
            if self.actor.kind != "clinician":
                raise ValueError("only a clinician can perform this action")
            if self.from_status is None:
                raise ValueError("from_status is required")
            if self.action not in ALLOWED_ACTIONS[self.from_status]:
                raise ValueError("this action is not allowed from the previous status")
            if self.to_status is not resulting_status(self.action, self.from_status):
                raise ValueError("to_status does not match the action")
        if self.action in REASON_REQUIRED and not self.reason:
            raise ValueError("a reason is required for this action")
        return self


class Referral(DomainModel):
    """One referral of a patient to a specialty, tied to the approved note it came from."""

    referral_id: str = Field(min_length=1, max_length=64)
    tenant_id: Ref
    patient_ref: Ref
    note_id: str = Field(min_length=1, max_length=64)
    doctor_ref: Ref                                   # the referring doctor
    encounter_ref: Optional[Ref] = None               # the encounter of the note, when it has one

    specialty: Optional[ReferralSpecialty] = None
    reason: str = Field(min_length=1, max_length=MAX_REASON_CHARS, repr=False)
    urgency: ReferralUrgency = ReferralUrgency.ROUTINE
    destination_ref: Optional[Ref] = None             # the destination provider, when one was chosen and found authorized

    status: ReferralStatus = ReferralStatus.DRAFT
    source: ReferralSource
    evidence: ReferralEvidence

    decided_by_ref: Optional[Ref] = None
    decided_at: Optional[AwareDatetime] = None

    events: List[ReferralEvent] = Field(min_length=1, max_length=MAX_EVENTS)

    created_at: AwareDatetime = Field(default_factory=utcnow)
    updated_at: AwareDatetime = Field(default_factory=utcnow)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("reason is blank")
        return v

    @computed_field  # type: ignore[prop-decorator]
    @property
    def revision(self) -> int:
        """Grows by one with every state change (each appends one event). The compare-and-set value, and the value the portal sends back as
        ``base_revision``."""

        return len(self.events)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def approval_blockers(self) -> List[str]:
        """Why a draft cannot be approved yet (empty for any other status). Short codes, never text."""

        if self.status is not ReferralStatus.DRAFT:
            return []

        return ["specialty_missing"] if self.specialty is None else []

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES

    @model_validator(mode="after")
    def _invariants(self) -> "Referral":
        first = self.events[0]

        if first.action is not ReferralAction.DRAFTED:
            raise ValueError("the first event must be 'drafted'")

        if self.source is ReferralSource.AI:
            if first.actor.kind != "ai":
                raise ValueError("an AI draft starts with an AI event")
            if self.evidence.source_item_id is None:
                raise ValueError("an AI draft names the plan item it came from")
        else:
            if first.actor.kind != "clinician" or first.actor.ref != self.doctor_ref:
                raise ValueError("a draft written by the doctor starts with that doctor's event")
            if self.evidence.source_item_id is not None:
                raise ValueError("a draft written by the doctor names no plan item")

        previous = first
        for event in self.events[1:]:
            if event.action is ReferralAction.DRAFTED:
                raise ValueError("'drafted' can only be the first event")
            if event.from_status is not previous.to_status:
                raise ValueError("the events do not form a chain")
            if event.at < previous.at:
                raise ValueError("events must be in time order")
            previous = event

        if previous.to_status is not self.status:
            raise ValueError("status does not match the last event")

        if self.status is ReferralStatus.DRAFT:
            if self.decided_by_ref is not None or self.decided_at is not None:
                raise ValueError("a draft has no decision")
        else:
            decisions = [e for e in self.events if e.action not in (ReferralAction.DRAFTED, ReferralAction.EDITED)]
            last = decisions[-1]
            if self.decided_by_ref != last.actor.ref or self.decided_at != last.at:
                raise ValueError("the decision does not match the last decision event")

        if self.status in SPECIALTY_REQUIRED_FROM and self.specialty is None:
            raise ValueError("an approved referral names its specialty")

        if self.evidence.note_id != self.note_id:
            raise ValueError("the evidence belongs to a different note")

        if self.created_at > self.updated_at:
            raise ValueError("created_at is after updated_at")

        return self


# --- requests (the contract with the portal) -------------------------------------------------------------------------------


class ReferralDecisionRequest(DomainModel):
    """Approve, discard, record sent / accepted / declined / completed, or cancel. ``base_revision`` is the revision the doctor was looking
    at: a decision is only taken on exactly what was reviewed."""

    base_revision: int = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)


class CreateReferralRequest(DomainModel):
    """A referral the doctor writes for an approved note of their own. It is a draft like any other and goes through the same review."""

    specialty: ReferralSpecialty
    reason: str = Field(min_length=3, max_length=MAX_REASON_CHARS, repr=False)
    urgency: ReferralUrgency = ReferralUrgency.ROUTINE
    destination_ref: Optional[Ref] = None

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("reason is too short")
        return v


class EditReferralRequest(DomainModel):
    """Change a draft. Only the fields that are sent change; ``specialty`` and ``destination_ref`` can be cleared by sending ``null``. The note,
    the patient and the evidence cannot be edited."""

    base_revision: int = Field(ge=1)
    specialty: Optional[ReferralSpecialty] = None
    reason: Optional[str] = Field(default=None, min_length=1, max_length=MAX_REASON_CHARS, repr=False)
    urgency: Optional[ReferralUrgency] = None
    destination_ref: Optional[Ref] = None
    note: Optional[str] = Field(default=None, max_length=MAX_EVENT_REASON_CHARS, repr=False)  # why it was changed (kept in the history)

    @model_validator(mode="after")
    def _something_changes(self) -> "EditReferralRequest":
        changed = self.model_fields_set & set(CONTENT_FIELDS)
        if not changed:
            raise ValueError("an edit must change at least one field")
        if "reason" in changed and (self.reason is None or not self.reason.strip()):
            raise ValueError("reason cannot be cleared or blank")
        if "urgency" in changed and self.urgency is None:
            raise ValueError("urgency cannot be cleared")
        return self

    def changes(self) -> dict:
        """Only the fields that were sent, with their values (``None`` means clear)."""

        return {name: getattr(self, name) for name in CONTENT_FIELDS if name in self.model_fields_set}
