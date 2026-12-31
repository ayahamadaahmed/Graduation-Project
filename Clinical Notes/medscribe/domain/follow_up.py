"""Follow-up contracts: what the Follow-Up agent proposes and what the doctor decides.

The agent only PROPOSES. Nothing in this module (or anywhere in the follow-up code) sends a message, books an
appointment or contacts a patient: an item is a record of "this should happen", and every step after the proposal is a
decision by a clinician. The schema enforces what must always be true, not only the service:

* an item is created by the AI, as ``proposed``, with exactly one event: the AI's ``proposed`` event;
* only a clinician (with a reference) can edit, accept, dismiss, complete or cancel;
* a status other than ``proposed`` always names the clinician who decided and when; ``proposed`` never does;
* the history is a chain: every event starts from the status the one before it ended in;
* ``dismissed``, ``completed`` and ``cancelled`` are final.

These rules mirror the database constraints of ``fu.follow_up_item`` and ``fu.follow_up_event`` (057_fu_tables.sql), so a
state that the domain accepts is one the database accepts, and a row read back that breaks them is refused.

Clinical text (``title``, ``detail``, evidence quotes) is PHI: it is kept out of ``repr`` and never put in an error message.
"""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import List, Optional

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .review import Author
from .types import MAX_QUOTE_CHARS, Ref, utcnow

MAX_TITLE_CHARS = 200
MAX_DETAIL_CHARS = 2_000
MAX_REASON_CHARS = 1_000
MAX_TIMEFRAME_DAYS = 3_650
MAX_EVIDENCE_QUOTES = 5
MAX_EVENTS = 200


class FollowUpKind(str, Enum):
    VISIT = "visit"
    LAB_TEST = "lab_test"
    IMAGING = "imaging"
    MEDICATION_REVIEW = "medication_review"
    PHONE_CALL = "phone_call"
    REFERRAL_CHECK = "referral_check"
    OTHER = "other"


class FollowUpPriority(str, Enum):
    ROUTINE = "routine"
    SOON = "soon"
    URGENT = "urgent"


class FollowUpStatus(str, Enum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class FollowUpAction(str, Enum):
    PROPOSED = "proposed"
    EDITED = "edited"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class FollowUpSource(str, Enum):
    AI = "ai"
    CLINICIAN = "clinician"


# The status each action ends in. An edit does not change the status (it is checked against from_status below).
_ACTION_STATUS = {
    FollowUpAction.PROPOSED: FollowUpStatus.PROPOSED,
    FollowUpAction.ACCEPTED: FollowUpStatus.ACCEPTED,
    FollowUpAction.DISMISSED: FollowUpStatus.DISMISSED,
    FollowUpAction.COMPLETED: FollowUpStatus.COMPLETED,
    FollowUpAction.CANCELLED: FollowUpStatus.CANCELLED,
}

# Which actions a clinician may take from each status (EDITED keeps the status). Final statuses have none.
ALLOWED_ACTIONS = {
    FollowUpStatus.PROPOSED: frozenset({FollowUpAction.EDITED, FollowUpAction.ACCEPTED, FollowUpAction.DISMISSED}),
    FollowUpStatus.ACCEPTED: frozenset({FollowUpAction.EDITED, FollowUpAction.COMPLETED, FollowUpAction.CANCELLED}),
    FollowUpStatus.DISMISSED: frozenset(),
    FollowUpStatus.COMPLETED: frozenset(),
    FollowUpStatus.CANCELLED: frozenset(),
}

# Actions that must say why. A decision to drop something the AI proposed, or to stop something already accepted, is
# part of the record.
REASON_REQUIRED = frozenset({FollowUpAction.DISMISSED, FollowUpAction.CANCELLED})

FINAL_STATUSES = frozenset({FollowUpStatus.DISMISSED, FollowUpStatus.COMPLETED, FollowUpStatus.CANCELLED})


def resulting_status(action: FollowUpAction, current: FollowUpStatus) -> FollowUpStatus:
    """The status after ``action`` taken in ``current`` (an edit keeps it)."""

    return current if action is FollowUpAction.EDITED else _ACTION_STATUS[action]


class FollowUpEvidence(DomainModel):
    """Where a proposal came from: the approved note, its version and the plan item. Quotes are the item's own transcript
    evidence (never text the model wrote)."""

    note_id: str = Field(min_length=1, max_length=64)
    note_version: int = Field(ge=1)
    source_item_id: str = Field(min_length=1, max_length=64)
    source_uncertain: bool = False
    prompt_version: Optional[str] = Field(default=None, min_length=1, max_length=50)  # which prompt proposed it
    quotes: List[str] = Field(default_factory=list, max_length=MAX_EVIDENCE_QUOTES, repr=False)

    @field_validator("quotes")
    @classmethod
    def _quotes_ok(cls, v: List[str]) -> List[str]:
        if any(not q.strip() or len(q) > MAX_QUOTE_CHARS for q in v):
            raise ValueError("a quote is blank or too long")
        return v


class FollowUpEvent(DomainModel):
    """Append-only history entry of an item."""

    event_id: str = Field(min_length=1, max_length=64)
    action: FollowUpAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[FollowUpStatus] = None
    to_status: FollowUpStatus
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        return v or None

    @model_validator(mode="after")
    def _consistent(self) -> "FollowUpEvent":
        if self.action is FollowUpAction.PROPOSED:
            if self.actor.kind != "ai" or self.from_status is not None:
                raise ValueError("'proposed' must be an AI event with no previous status")
            if self.to_status is not FollowUpStatus.PROPOSED:
                raise ValueError("to_status does not match the action")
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


class FollowUpItem(DomainModel):
    """One follow-up action for a patient, tied to the approved note it came from."""

    item_id: str = Field(min_length=1, max_length=64)
    tenant_id: Ref
    patient_ref: Ref
    note_id: str = Field(min_length=1, max_length=64)
    doctor_ref: Ref

    kind: FollowUpKind
    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS, repr=False)
    detail: Optional[str] = Field(default=None, max_length=MAX_DETAIL_CHARS, repr=False)
    priority: FollowUpPriority = FollowUpPriority.ROUTINE
    timeframe_days: Optional[int] = Field(default=None, ge=0, le=MAX_TIMEFRAME_DAYS)
    due_on: Optional[date] = None

    status: FollowUpStatus = FollowUpStatus.PROPOSED
    source: FollowUpSource = FollowUpSource.AI
    evidence: FollowUpEvidence

    decided_by_ref: Optional[Ref] = None
    decided_at: Optional[AwareDatetime] = None

    events: List[FollowUpEvent] = Field(min_length=1, max_length=MAX_EVENTS)

    created_at: AwareDatetime = Field(default_factory=utcnow)
    updated_at: AwareDatetime = Field(default_factory=utcnow)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("title is blank")
        return v

    @field_validator("detail")
    @classmethod
    def _detail_clean(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        return v or None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def revision(self) -> int:
        """Grows by one with every state change (each appends one event). The compare-and-set value, and the value
        the portal sends back as ``base_revision``."""

        return len(self.events)

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES

    @model_validator(mode="after")
    def _invariants(self) -> "FollowUpItem":
        first = self.events[0]

        if first.action is not FollowUpAction.PROPOSED:
            raise ValueError("the first event must be 'proposed'")
        if self.source is not FollowUpSource.AI:
            raise ValueError("only AI proposals are supported")

        # the history is a chain, and only the first event is the AI's
        previous = first
        for event in self.events[1:]:
            if event.action is FollowUpAction.PROPOSED:
                raise ValueError("'proposed' can only be the first event")
            if event.from_status is not previous.to_status:
                raise ValueError("the events do not form a chain")
            if event.at < previous.at:
                raise ValueError("events must be in time order")
            previous = event

        if previous.to_status is not self.status:
            raise ValueError("status does not match the last event")

        # decision fields <-> status
        if self.status is FollowUpStatus.PROPOSED:
            if self.decided_by_ref is not None or self.decided_at is not None:
                raise ValueError("a proposed item has no decision")
        else:
            decisions = [e for e in self.events if e.action not in (FollowUpAction.PROPOSED, FollowUpAction.EDITED)]
            last = decisions[-1]
            if self.decided_by_ref != last.actor.ref or self.decided_at != last.at:
                raise ValueError("the decision does not match the last decision event")

        # the evidence names this item's note
        if self.evidence.note_id != self.note_id:
            raise ValueError("the evidence belongs to a different note")

        if self.created_at > self.updated_at:
            raise ValueError("created_at is after updated_at")

        return self


# --- requests (the contract with the portal) -------------------------------------------------------------------------------


class FollowUpDecisionRequest(DomainModel):
    """Accept, dismiss, complete or cancel. ``base_revision`` is the revision the doctor was looking at: a decision is
    only taken on exactly what was reviewed."""

    base_revision: int = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)


class EditFollowUpRequest(DomainModel):
    """Change an item. Only the fields that are sent change; ``detail``, ``timeframe_days`` and ``due_on`` can be cleared by
    sending ``null``. The kind, the note and the evidence cannot be edited."""

    base_revision: int = Field(ge=1)
    title: Optional[str] = Field(default=None, min_length=1, max_length=MAX_TITLE_CHARS, repr=False)
    detail: Optional[str] = Field(default=None, max_length=MAX_DETAIL_CHARS, repr=False)
    priority: Optional[FollowUpPriority] = None
    timeframe_days: Optional[int] = Field(default=None, ge=0, le=MAX_TIMEFRAME_DAYS)
    due_on: Optional[date] = None
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)

    @model_validator(mode="after")
    def _something_changes(self) -> "EditFollowUpRequest":
        changed = self.model_fields_set & {"title", "detail", "priority", "timeframe_days", "due_on"}
        if not changed:
            raise ValueError("an edit must change at least one field")
        if "title" in changed and (self.title is None or not self.title.strip()):
            raise ValueError("title cannot be cleared or blank")
        if "priority" in changed and self.priority is None:
            raise ValueError("priority cannot be cleared")
        return self

    def changes(self) -> dict:
        """Only the fields that were sent, with their values (``None`` means clear)."""

        return {name: getattr(self, name) for name in ("title", "detail", "priority", "timeframe_days", "due_on")
                if name in self.model_fields_set}
