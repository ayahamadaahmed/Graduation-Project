"""Doctor voice-reference contracts: a persistent, one-time voiceprint a doctor enrolls once so future consultations can
recognise their voice automatically, instead of asking them to enroll before every recording.

Phase 1, item 3 ("persistent one-time doctor voice enrollment"). This is a NEW, additive aggregate -- it changes nothing
about ``voice.py``'s ``VoiceSession`` and nothing about how a consultation is recorded, transcribed or reviewed. It only
adds a third, optional signal a diarized speaker can be compared against before the doctor confirms roles (see
``medscribe/core/role_suggester.py``); nothing here ever assigns a role by itself, and the doctor's own confirmation
(``ConfirmSpeakersRequest``) and SOAP approval stay exactly as mandatory as before.

What this keeps, mirroring ``voice.py``'s own discipline:

* **one profile per doctor, self-enrolled only.** A profile belongs to one ``(tenant_id, doctor_ref)``. Every event on it
  is the SAME doctor acting for themselves -- never a colleague, an admin, or anyone enrolling "on behalf of" someone
  else. The service layer additionally checks the caller's own authenticated identity matches ``doctor_ref`` before any
  change reaches this model, and this model checks it again (``actor.ref == doctor_ref`` for every event) so that
  invariant cannot be bypassed by constructing the aggregate directly.
* **no raw audio, ever.** Only a speaker EMBEDDING (a short vector of plain numbers, meaningless outside the model that
  made it -- see ``medscribe/ports/voice_embedding.py``) is held, never the enrollment recording itself. An event records
  that an embedding was captured (its model and dimension, for audit) but never the vector's own values, so even the
  append-only history carries nothing that could be played back or reversed into speech.
* **explicit consent, every time a new voice is captured.** Enrolling or re-enrolling records that the doctor
  acknowledged recording a clean, voice-only sample for this purpose; revoking does not (there is nothing to consent to
  when nothing new is captured).
* **revoke keeps history, delete does not.** Revoking clears the embedding and marks the profile ``revoked`` but keeps
  every past event for audit -- the doctor can be told "you revoked your voice reference on <date>". A full erasure
  (the doctor asks for their data to be deleted outright) removes the whole stored record, which is a REPOSITORY
  operation (``VoiceReferenceRepository.purge``), not a domain event, because after it the aggregate no longer exists to
  carry one.
* **the history is a chain of events**, every one starting from the status the one before it ended in -- the exact same
  shape ``VoiceSession.events`` uses, so anyone who already reads one reads the other the same way.

Nothing here talks to a provider, a database, a clock, or sherpa-onnx. Nothing here decides whether a LIVE embedding
matches this reference closely enough to call it a match -- that calibration (threshold, margin, "uncertain" instead of
forced) lives beside the live-session matching code (task 3c), using the same evidence-based numbers this project
already measured for a reference clip against this project's own fixtures.
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional, Tuple

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .review import Author
from .types import Ref, utcnow

MAX_VOICE_REFERENCE_EVENTS = 200   # a lifetime of enroll/re-enroll/revoke actions for one doctor; nowhere near a transcript's volume
MIN_EMBEDDING_DIM = 1
MAX_EMBEDDING_DIM = 1024           # generous width guard; real speaker-embedding models in use here are two orders of magnitude smaller
MAX_REASON_CHARS = 1_000

_NAME = r"^[A-Za-z0-9_\-.]{1,60}$"
# a component of a unit-normalised embedding is mathematically within [-1, 1]; a little headroom absorbs floating-point noise without
# accepting something that is clearly not a unit-ish vector at all (a bug, or someone trying to pass something else through this field)
_EMBEDDING_COMPONENT_BOUND = 2.0


class VoiceReferenceStatus(str, Enum):
    ACTIVE = "active"      # the embedding is current and may be matched against
    REVOKED = "revoked"    # no embedding is held; the doctor must re-enroll before matching can resume


class VoiceReferenceAction(str, Enum):
    ENROLLED = "enrolled"      # the first embedding ever captured for this doctor
    REENROLLED = "reenrolled"  # a fresh embedding replaces whatever was (or wasn't) held, active either way afterwards
    REVOKED = "revoked"        # the embedding is cleared; matching stops until the doctor re-enrolls


_ACTION_STATUS = {
    VoiceReferenceAction.ENROLLED: VoiceReferenceStatus.ACTIVE,
    VoiceReferenceAction.REENROLLED: VoiceReferenceStatus.ACTIVE,
    VoiceReferenceAction.REVOKED: VoiceReferenceStatus.REVOKED,
}

# What may happen next. A revoked profile can only be brought back by re-enrolling (there is no "un-revoke" that keeps
# the old embedding -- the whole point of requiring a fresh capture is that a cleared embedding is never reused).
ALLOWED_ACTIONS = {
    VoiceReferenceStatus.ACTIVE: frozenset({VoiceReferenceAction.REENROLLED, VoiceReferenceAction.REVOKED}),
    VoiceReferenceStatus.REVOKED: frozenset({VoiceReferenceAction.REENROLLED}),
}

_CAPTURE_ACTIONS = frozenset({VoiceReferenceAction.ENROLLED, VoiceReferenceAction.REENROLLED})


def resulting_status(action: VoiceReferenceAction, current: VoiceReferenceStatus) -> VoiceReferenceStatus:
    return _ACTION_STATUS.get(action, current)


class VoiceReferenceEvent(DomainModel):
    """Append-only history entry. Never carries the embedding's own values -- only that one was captured, with what
    model and at what dimension, so an audit trail never contains anything that could be turned back into a voice."""

    event_id: str = Field(min_length=1, max_length=64)
    action: VoiceReferenceAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[VoiceReferenceStatus] = None
    to_status: VoiceReferenceStatus
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)
    model_name: Optional[str] = Field(default=None, pattern=_NAME)
    embedding_dim: Optional[int] = Field(default=None, ge=MIN_EMBEDDING_DIM, le=MAX_EMBEDDING_DIM)
    consent_acknowledged: Optional[bool] = None

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v

        v = v.strip()

        return v or None

    @model_validator(mode="after")
    def _consistent(self) -> "VoiceReferenceEvent":
        if self.actor.kind != "clinician" or self.actor.ref is None:
            raise ValueError("only the doctor themselves acts on their own voice reference")

        if self.action is VoiceReferenceAction.ENROLLED:
            if self.from_status is not None:
                raise ValueError("'enrolled' is the first event and has no previous status")
        elif self.from_status is None:
            raise ValueError("from_status is required")
        elif self.action not in ALLOWED_ACTIONS[self.from_status]:
            raise ValueError("this action is not allowed from the previous status")

        if self.to_status is not resulting_status(self.action, self.from_status or VoiceReferenceStatus.REVOKED):
            raise ValueError("to_status does not match the action")

        captures = self.action in _CAPTURE_ACTIONS

        if (self.model_name is not None) != captures or (self.embedding_dim is not None) != captures:
            raise ValueError("model_name and embedding_dim go with 'enrolled'/'reenrolled' and only with them")

        if captures and self.consent_acknowledged is not True:
            raise ValueError("enrolling or re-enrolling requires the doctor's explicit consent acknowledgement")

        if not captures and self.consent_acknowledged is not None:
            raise ValueError("consent_acknowledged goes with 'enrolled'/'reenrolled' and only with them")

        return self


class DoctorVoiceProfile(DomainModel):
    """One doctor's persistent voiceprint. ``embedding`` is the CURRENT one only -- a superseded or revoked embedding
    is never kept (re-enrolling discards the previous vector outright, not just the active pointer to it)."""

    tenant_id: Ref
    doctor_ref: Ref
    status: VoiceReferenceStatus = VoiceReferenceStatus.ACTIVE
    embedding: Optional[Tuple[float, ...]] = Field(default=None, repr=False)
    model_name: Optional[str] = Field(default=None, pattern=_NAME)

    events: List[VoiceReferenceEvent] = Field(min_length=1, max_length=MAX_VOICE_REFERENCE_EVENTS)

    created_at: AwareDatetime = Field(default_factory=utcnow)
    updated_at: AwareDatetime = Field(default_factory=utcnow)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def revision(self) -> int:
        """Grows by one with every event. The compare-and-set value for ``VoiceReferenceRepository.replace``."""

        return len(self.events)

    @property
    def is_active(self) -> bool:
        return self.status is VoiceReferenceStatus.ACTIVE and self.embedding is not None

    @field_validator("embedding")
    @classmethod
    def _embedding_shape(cls, v: Optional[Tuple[float, ...]]) -> Optional[Tuple[float, ...]]:
        if v is None:
            return v

        if not (MIN_EMBEDDING_DIM <= len(v) <= MAX_EMBEDDING_DIM):
            raise ValueError(f"an embedding has between {MIN_EMBEDDING_DIM} and {MAX_EMBEDDING_DIM} numbers")

        for x in v:
            if not isinstance(x, (int, float)) or isinstance(x, bool) or x != x or abs(x) > _EMBEDDING_COMPONENT_BOUND:
                raise ValueError("an embedding is made only of small, finite numbers")

        return v

    @model_validator(mode="after")
    def _invariants(self) -> "DoctorVoiceProfile":
        first = self.events[0]

        if first.action is not VoiceReferenceAction.ENROLLED:
            raise ValueError("the first event must be 'enrolled'")

        previous = first

        for event in self.events[1:]:
            if event.action is VoiceReferenceAction.ENROLLED:
                raise ValueError("'enrolled' can only be the first event")

            if event.from_status is not previous.to_status:
                raise ValueError("the events do not form a chain")

            if event.at < previous.at:
                raise ValueError("events must be in time order")

            if event.actor.ref != self.doctor_ref:
                raise ValueError("only the profile's own doctor may act on it (self-enrollment only)")

            previous = event

        if first.actor.ref != self.doctor_ref:
            raise ValueError("only the profile's own doctor may act on it (self-enrollment only)")

        if previous.to_status is not self.status:
            raise ValueError("status does not match the last event")

        if self.is_active != (self.status is VoiceReferenceStatus.ACTIVE):
            raise ValueError("an embedding is held exactly when the profile is active")

        if (self.embedding is not None) != (self.status is VoiceReferenceStatus.ACTIVE):
            raise ValueError("an embedding is held exactly when the profile is active")

        if (self.model_name is not None) != (self.status is VoiceReferenceStatus.ACTIVE):
            raise ValueError("a model name is recorded exactly when the profile is active")

        captures = [e for e in self.events if e.action in _CAPTURE_ACTIONS]

        if self.status is VoiceReferenceStatus.ACTIVE:
            last_capture = captures[-1]

            if self.model_name != last_capture.model_name:
                raise ValueError("the active model name must match the most recent capture")

            if len(self.embedding) != last_capture.embedding_dim:
                raise ValueError("the active embedding's length must match the most recent capture's recorded dimension")

        if self.created_at > self.updated_at:
            raise ValueError("created_at is after updated_at")

        return self


# --- requests (the contract with the portal) -------------------------------------------------------------------------


class EnrollVoiceReferenceRequest(DomainModel):
    """Enroll (or re-enroll) the caller's own voice. The audio itself never appears here -- it travels to the service
    as raw PCM bytes, outside any domain model, exactly the way live consultation audio does."""

    consent_acknowledged: bool


class RevokeVoiceReferenceRequest(DomainModel):
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v

        v = v.strip()

        return v or None


# --- what the portal is shown (Phase 1, item 4) ------------------------------------------------------------------------


class VoiceReferenceHistoryItem(DomainModel):
    """One change of the profile, as the doctor sees it: what, when, with which model and whether consent was given.
    Never the embedding, and not the free-text reason."""

    action: VoiceReferenceAction
    at: AwareDatetime
    from_status: Optional[VoiceReferenceStatus] = None
    to_status: VoiceReferenceStatus
    model_name: Optional[str] = None
    embedding_dim: Optional[int] = None
    consent_acknowledged: Optional[bool] = None


class VoiceReferenceView(DomainModel):
    """The caller's own enrollment status. It NEVER carries the voiceprint (the embedding) or anything derived from it:
    a page needs to know whether matching can run, not what the voice looks like."""

    enrolled: bool                                   # a profile exists, active or revoked
    active: bool                                     # a voiceprint is held, so new consultations are compared with it
    status: Optional[VoiceReferenceStatus] = None    # None: never enrolled
    model_name: Optional[str] = None
    revision: int = 0
    created_at: Optional[AwareDatetime] = None
    updated_at: Optional[AwareDatetime] = None
    history: List[VoiceReferenceHistoryItem] = Field(default_factory=list)


def reference_view_of(profile: Optional[DoctorVoiceProfile]) -> VoiceReferenceView:
    if profile is None:
        return VoiceReferenceView(enrolled=False, active=False)

    return VoiceReferenceView(
        enrolled=True, active=profile.is_active, status=profile.status, model_name=profile.model_name, revision=profile.revision,
        created_at=profile.created_at, updated_at=profile.updated_at,
        history=[
            VoiceReferenceHistoryItem(action=e.action, at=e.at, from_status=e.from_status, to_status=e.to_status, model_name=e.model_name,
                                      embedding_dim=e.embedding_dim, consent_acknowledged=e.consent_acknowledged)
            for e in profile.events
        ],
    )
