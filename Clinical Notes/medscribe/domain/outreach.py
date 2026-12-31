"""Outreach contracts: a clinician-approved request to contact a patient about an ACCEPTED follow-up item.

An outreach request is the only thing in this code base that can lead to a patient being contacted, so every rule that keeps it safe is
stated here and mirrored by the constraints of ``comm.outreach_request`` and ``comm.outreach_event`` (061_comm_tables.sql):

* it is created as a ``draft`` by the agent (a fixed template over the follow-up item, never model output), tied to one accepted
  follow-up item, one channel (a booking request, a message or a voice call) and the exact follow-up revision the clinician looked at;
* only a clinician (with a reference) can edit the wording, authorize it, cancel it or send it;
* ``authorized`` names the clinician who authorized it, when, and the SHA-256 of the exact wording that was authorized; nothing else
  does (a draft was authorized by nobody, a cancelled draft never was);
* ``sent`` additionally carries the receipt reference of the gateway that took it, and the time;
* a failed attempt is an event (``dispatch_failed``) that keeps the request ``authorized``: nothing is lost and a retry is
  safe (the gateway is given the request id as its idempotency key);
* the history is a chain: every event starts from the status the one before it ended in; ``sent`` and ``cancelled`` are final.

Nothing here talks to a gateway, a database or a clock. The wording (``content``) is addressed to a patient and may contain clinical
information: it is PHI, kept out of ``repr`` and of every error message.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from enum import Enum
from typing import List, Optional

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .enums import OutputLanguage
from .follow_up import FollowUpKind, FollowUpPriority, MAX_TIMEFRAME_DAYS
from .review import Author
from .types import Ref, utcnow

MAX_CONTENT_CHARS = 1_000
MAX_REFERENCE_CHARS = 128
MAX_REASON_CHARS = 1_000
MAX_OUTREACH_EVENTS = 200

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_REFERENCE = re.compile(r"^[A-Za-z0-9_\-.:/=+]{1,128}$")


class OutreachChannel(str, Enum):
    BOOKING = "booking"  # a request to the booking system to schedule the follow-up
    NOTIFICATION = "notification"  # a message to the patient
    VOICE_CALL = "voice_call"  # an outbound call to the patient


class OutreachStatus(str, Enum):
    DRAFT = "draft"
    AUTHORIZED = "authorized"
    SENT = "sent"
    CANCELLED = "cancelled"


class OutreachAction(str, Enum):
    PREPARED = "prepared"
    EDITED = "edited"
    AUTHORIZED = "authorized"
    DISPATCH_FAILED = "dispatch_failed"
    SENT = "sent"
    CANCELLED = "cancelled"


# The status each action ends in. An edit and a failed attempt do not change the status (checked against from_status below).
_ACTION_STATUS = {
    OutreachAction.PREPARED: OutreachStatus.DRAFT,
    OutreachAction.AUTHORIZED: OutreachStatus.AUTHORIZED,
    OutreachAction.SENT: OutreachStatus.SENT,
    OutreachAction.CANCELLED: OutreachStatus.CANCELLED,
}

# What a clinician may do from each status. The wording can only change while it is a draft: what was authorized is what is sent.
ALLOWED_ACTIONS = {
    OutreachStatus.DRAFT: frozenset({OutreachAction.EDITED, OutreachAction.AUTHORIZED, OutreachAction.CANCELLED}),
    OutreachStatus.AUTHORIZED: frozenset({OutreachAction.DISPATCH_FAILED, OutreachAction.SENT, OutreachAction.CANCELLED}),
    OutreachStatus.SENT: frozenset(),
    OutreachStatus.CANCELLED: frozenset(),
}

REASON_REQUIRED = frozenset({OutreachAction.CANCELLED})
REFERENCE_REQUIRED = frozenset({OutreachAction.SENT, OutreachAction.DISPATCH_FAILED})  # the gateway receipt, or why it failed
FINAL_STATUSES = frozenset({OutreachStatus.SENT, OutreachStatus.CANCELLED})

# Follow-up kinds a booking request makes sense for (a phone call or an "other" item is not something to book).
BOOKABLE_KINDS = frozenset(
    {FollowUpKind.VISIT, FollowUpKind.LAB_TEST, FollowUpKind.IMAGING, FollowUpKind.MEDICATION_REVIEW, FollowUpKind.REFERRAL_CHECK}
)


def resulting_status(action: OutreachAction, current: OutreachStatus) -> OutreachStatus:
    """The status after ``action`` taken in ``current`` (an edit or a failed attempt keeps it)."""

    if action in (OutreachAction.EDITED, OutreachAction.DISPATCH_FAILED):
        return current

    return _ACTION_STATUS[action]


def content_sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def clean_content(value: str) -> str:
    """The wording as it will be stored: trimmed, no control characters, 1 to MAX_CONTENT_CHARS characters."""

    if not isinstance(value, str):
        raise ValueError("the wording must be text")

    value = value.strip()

    if not value or len(value) > MAX_CONTENT_CHARS:
        raise ValueError("the wording is blank or too long")

    if _CONTROL.search(value):
        raise ValueError("the wording contains control characters")

    return value


class OutreachEvent(DomainModel):
    """Append-only history entry."""

    event_id: str = Field(min_length=1, max_length=64)
    action: OutreachAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[OutreachStatus] = None
    to_status: OutreachStatus
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)
    reference: Optional[str] = Field(default=None, max_length=MAX_REFERENCE_CHARS)  # gateway receipt (sent) or failure code (dispatch_failed)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v

        v = v.strip()

        return v or None

    @field_validator("reference")
    @classmethod
    def _reference_shape(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not _REFERENCE.match(v):
            raise ValueError("the reference has characters a reference does not have")

        return v

    @model_validator(mode="after")
    def _consistent(self) -> "OutreachEvent":
        if self.action is OutreachAction.PREPARED:
            if self.actor.kind != "ai" or self.from_status is not None:
                raise ValueError("'prepared' must be an agent event with no previous status")

            if self.to_status is not OutreachStatus.DRAFT:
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

        if (self.action in REFERENCE_REQUIRED) != (self.reference is not None):
            raise ValueError("a reference is required for 'sent' and 'dispatch_failed' and only for them")

        return self


class OutreachRequest(DomainModel):
    """One request to contact a patient (or the booking system) about one accepted follow-up item."""

    outreach_id: str = Field(min_length=1, max_length=64)
    tenant_id: Ref
    patient_ref: Ref
    item_id: str = Field(min_length=1, max_length=64)
    doctor_ref: Ref

    channel: OutreachChannel
    language: OutputLanguage
    content: str = Field(repr=False)
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    # copied from the follow-up item when the request was prepared, so what is sent does not move under the clinician's feet
    item_kind: FollowUpKind
    item_revision: int = Field(ge=1)
    priority: FollowUpPriority
    timeframe_days: Optional[int] = Field(default=None, ge=0, le=MAX_TIMEFRAME_DAYS)
    due_on: Optional[date] = None

    status: OutreachStatus = OutreachStatus.DRAFT

    authorized_by_ref: Optional[Ref] = None
    authorized_at: Optional[AwareDatetime] = None
    authorized_content_sha256: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    sent_at: Optional[AwareDatetime] = None
    gateway_reference: Optional[str] = Field(default=None, max_length=MAX_REFERENCE_CHARS)

    events: List[OutreachEvent] = Field(min_length=1, max_length=MAX_OUTREACH_EVENTS)

    created_at: AwareDatetime = Field(default_factory=utcnow)
    updated_at: AwareDatetime = Field(default_factory=utcnow)

    @field_validator("content")
    @classmethod
    def _content_ok(cls, v: str) -> str:
        return clean_content(v)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def revision(self) -> int:
        """Grows by one with every event. The compare-and-set value, and the ``base_revision`` the portal sends back."""

        return len(self.events)

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES

    @model_validator(mode="after")
    def _invariants(self) -> "OutreachRequest":
        first = self.events[0]

        if first.action is not OutreachAction.PREPARED:
            raise ValueError("the first event must be 'prepared'")

        if self.channel is OutreachChannel.BOOKING and self.item_kind not in BOOKABLE_KINDS:
            raise ValueError("this kind of follow-up cannot be booked")

        if self.content_sha256 != content_sha256(self.content):
            raise ValueError("the wording does not match its hash")

        previous = first

        for event in self.events[1:]:
            if event.action is OutreachAction.PREPARED:
                raise ValueError("'prepared' can only be the first event")

            if event.from_status is not previous.to_status:
                raise ValueError("the events do not form a chain")

            if event.at < previous.at:
                raise ValueError("events must be in time order")

            previous = event

        if previous.to_status is not self.status:
            raise ValueError("status does not match the last event")

        # authorization fields <-> history: set exactly when the request was authorized (a cancelled one may or may not have been)
        authorizations = [e for e in self.events if e.action is OutreachAction.AUTHORIZED]
        fields = (self.authorized_by_ref, self.authorized_at, self.authorized_content_sha256)

        if authorizations:
            last = authorizations[-1]

            if self.authorized_by_ref != last.actor.ref or self.authorized_at != last.at or self.authorized_content_sha256 != self.content_sha256:
                raise ValueError("the authorization does not match the authorizing event and the wording")
        elif any(v is not None for v in fields):
            raise ValueError("a request that was never authorized has no authorization")

        # sent fields <-> status
        if self.status is OutreachStatus.SENT:
            sent = previous

            if self.sent_at != sent.at or self.gateway_reference != sent.reference:
                raise ValueError("the receipt does not match the 'sent' event")
        elif self.sent_at is not None or self.gateway_reference is not None:
            raise ValueError("only a sent request has a receipt")

        if self.created_at > self.updated_at:
            raise ValueError("created_at is after updated_at")

        return self


# --- requests (the contract with the portal) -------------------------------------------------------------------------------


class PrepareOutreachRequest(DomainModel):
    """Draft an outreach request for an accepted follow-up item. ``base_item_revision`` is the revision of the follow-up item the doctor
    was looking at: a request is only prepared from exactly what was reviewed."""

    channel: OutreachChannel
    language: OutputLanguage
    base_item_revision: int = Field(ge=1)


class EditOutreachRequest(DomainModel):
    base_revision: int = Field(ge=1)
    content: str = Field(repr=False)
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)

    @field_validator("content")
    @classmethod
    def _content_ok(cls, v: str) -> str:
        return clean_content(v)


class OutreachDecisionRequest(DomainModel):
    """Authorize, send or cancel. ``base_revision`` is the revision of the request the doctor was looking at."""

    base_revision: int = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)
