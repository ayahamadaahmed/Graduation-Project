"""Post-consultation run: what was done, by whom and with what result, after a doctor approved a note, to prepare the DRAFTS that follow from it.

A run is the orchestrator's own record. It holds no clinical text: only references (note, patient, doctor, encounter), the state of each step and the
ids of the drafts that the agents made. The drafts themselves, and every decision about them, stay in the agents' own records.

* **Drafts only.** The steps are follow-up proposals, referral drafts, a care plan draft, patient-instruction drafts and coding suggestions. A run
  never approves, confirms, sends or schedules anything, never contacts a patient, and never makes an agent skip its own checks: every step runs
  through the agent's own service, with its own permission, consent and ownership rules.
* **One run per approved note version.** The id is derived from the tenant, the note, its version and the number of earlier runs, and the database
  allows one run that is not cancelled per note version. Preparing twice returns the same run.
* **Explicit states.** A step is ``pending`` (not tried), ``skipped`` (not requested), ``drafted`` (the agent made drafts; a doctor now reviews them),
  ``nothing_to_draft`` (the agent ran and the note gave it nothing to draft), ``blocked`` (a human gate stands in the way, with the reason) or
  ``failed`` (an error, with its code). A run is ``open`` while any step is pending, blocked or failed, ``ready`` when none is, and ``cancelled``
  when a doctor stopped it (final).
* **Every attempt is an event** (who, when, which step, what came of it), append-only; ``revision`` is the number of events and is the
  compare-and-set value. A step's attempt count must equal its events, and its state must equal its last event, or the run is refused.

Error codes and block reasons are short codes; nothing here carries a message, a diagnosis or a quote.
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .enums import ErrorCode
from .review import Author
from .types import Ref, utcnow

MAX_ATTEMPTS_PER_STEP = 10
MAX_ARTIFACTS_PER_STEP = 50
MAX_EVENTS = 100
MAX_REASON_CHARS = 1_000


class StepKind(str, Enum):
    """In the order they are tried. Patient instructions need an APPROVED care plan, so they come after it."""

    FOLLOW_UP = "follow_up"
    REFERRAL = "referral"
    CARE_PLAN = "care_plan"
    PATIENT_INSTRUCTIONS = "patient_instructions"
    CODING = "coding"


STEP_ORDER = tuple(StepKind)


class StepStatus(str, Enum):
    PENDING = "pending"
    SKIPPED = "skipped"
    DRAFTED = "drafted"
    NOTHING_TO_DRAFT = "nothing_to_draft"
    BLOCKED = "blocked"
    FAILED = "failed"


class BlockReason(str, Enum):
    CONSENT_REQUIRED = "consent_required"                      # the patient's consent for this purpose is not on record
    CONSENT_UNAVAILABLE = "consent_unavailable"                # it could not be checked just now (retry)
    NOT_PERMITTED = "not_permitted"                            # the caller may not run this agent
    INTEGRATION_UNAVAILABLE = "integration_unavailable"        # something the agent needs is not set up (retry once it is)
    AWAITING_CARE_PLAN_APPROVAL = "awaiting_care_plan_approval"  # a doctor must approve the care plan first
    AWAITING_EARLIER_STEP = "awaiting_earlier_step"            # the care plan step has not produced a plan yet


class RunStatus(str, Enum):
    OPEN = "open"
    READY = "ready"
    CANCELLED = "cancelled"


class RunAction(str, Enum):
    CREATED = "created"
    ATTEMPTED = "attempted"
    CANCELLED = "cancelled"


# Steps in these states may be tried (again). The others are settled for this note version.
ATTEMPTABLE = frozenset({StepStatus.PENDING, StepStatus.SKIPPED, StepStatus.BLOCKED, StepStatus.FAILED})
OPEN_STATES = frozenset({StepStatus.PENDING, StepStatus.BLOCKED, StepStatus.FAILED})
OUTCOMES = frozenset({StepStatus.DRAFTED, StepStatus.NOTHING_TO_DRAFT, StepStatus.BLOCKED, StepStatus.FAILED})

# Failures that are worth trying again; any other code is not going to change by itself.
RETRYABLE_ERRORS = frozenset(
    code.value for code in (
        ErrorCode.LLM_TIMEOUT, ErrorCode.LLM_UNAVAILABLE, ErrorCode.LLM_INVALID_OUTPUT, ErrorCode.VERSION_CONFLICT, ErrorCode.CHART_UNAVAILABLE,
        ErrorCode.HISTORY_UNAVAILABLE, ErrorCode.INTEGRATION_FAILED, ErrorCode.DESTINATION_UNAVAILABLE, ErrorCode.INTERNAL_ERROR,
    )
)


def derive_status(steps: List["RunStep"]) -> RunStatus:
    return RunStatus.OPEN if any(s.status in OPEN_STATES for s in steps) else RunStatus.READY


class RunStep(DomainModel):
    step: StepKind
    status: StepStatus = StepStatus.PENDING
    block_reason: Optional[BlockReason] = None
    error_code: Optional[str] = Field(default=None, pattern=r"^[a-z][a-z_]{1,48}$")
    attempts: int = Field(default=0, ge=0, le=MAX_ATTEMPTS_PER_STEP)
    artifact_ids: List[str] = Field(default_factory=list, max_length=MAX_ARTIFACTS_PER_STEP)
    last_attempt_at: Optional[AwareDatetime] = None

    @field_validator("artifact_ids")
    @classmethod
    def _ids(cls, value: List[str]) -> List[str]:
        if len(set(value)) != len(value) or any(not v or len(v) > 64 for v in value):
            raise ValueError("artifact ids are distinct, 1 to 64 characters")

        return value

    @model_validator(mode="after")
    def _shape(self) -> "RunStep":
        s = self.status

        if (s is StepStatus.BLOCKED) != (self.block_reason is not None):
            raise ValueError("a blocked step names its reason, and no other step does")

        if (s is StepStatus.FAILED) != (self.error_code is not None):
            raise ValueError("a failed step names its error code, and no other step does")

        if (s is StepStatus.DRAFTED) != bool(self.artifact_ids):
            raise ValueError("a drafted step lists its drafts, and no other step does")

        if s in (StepStatus.PENDING, StepStatus.SKIPPED):
            if self.attempts != 0 or self.last_attempt_at is not None:
                raise ValueError("a step that was not tried has no attempts")
        elif self.attempts < 1 or self.last_attempt_at is None:
            raise ValueError("a step that was tried has an attempt and a time")

        return self

    @property
    def retryable(self) -> bool:
        return self.status is StepStatus.BLOCKED or (self.status is StepStatus.FAILED and self.error_code in RETRYABLE_ERRORS)


class RunEvent(DomainModel):
    """One entry of the run's history. Always a clinician's: the orchestrator does nothing nobody asked for."""

    event_id: str = Field(min_length=1, max_length=64)
    action: RunAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[RunStatus] = None
    to_status: RunStatus
    step: Optional[StepKind] = None
    outcome: Optional[StepStatus] = None
    detail: Optional[str] = Field(default=None, pattern=r"^[a-z][a-z_]{1,48}$")     # the block reason or the error code of the outcome
    artifact_count: Optional[int] = Field(default=None, ge=0, le=MAX_ARTIFACTS_PER_STEP)
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v

        return v.strip() or None

    @model_validator(mode="after")
    def _consistent(self) -> "RunEvent":
        if self.actor.kind != "clinician":
            raise ValueError("a run is only ever moved by a clinician's request")

        if self.action is RunAction.CREATED:
            if self.from_status is not None or self.to_status is RunStatus.CANCELLED or self.step or self.outcome or self.detail or self.artifact_count:
                raise ValueError("'created' starts a run, with no step and no previous status")
        else:
            if self.from_status is None or self.from_status is RunStatus.CANCELLED:
                raise ValueError("a cancelled run cannot change")

        if self.action is RunAction.ATTEMPTED:
            if self.step is None or self.outcome not in OUTCOMES or self.to_status is RunStatus.CANCELLED or self.artifact_count is None:
                raise ValueError("an attempt names its step, its outcome and the number of drafts")
            if (self.outcome in (StepStatus.BLOCKED, StepStatus.FAILED)) != (self.detail is not None):
                raise ValueError("a blocked or failed attempt names its reason or code, and no other attempt does")
            if (self.outcome is StepStatus.DRAFTED) != (self.artifact_count > 0):
                raise ValueError("an attempt that drafted something counts its drafts")

        if self.action is RunAction.CANCELLED:
            if self.to_status is not RunStatus.CANCELLED or not self.reason or self.step or self.outcome or self.detail:
                raise ValueError("a cancellation says why and names no step")

        return self


class PostConsultationRun(DomainModel):
    run_id: str = Field(min_length=1, max_length=64)
    tenant_id: Ref
    patient_ref: Ref
    note_id: str = Field(min_length=1, max_length=64)
    note_version: int = Field(ge=1)
    doctor_ref: Ref
    encounter_ref: Optional[Ref] = None

    status: RunStatus = RunStatus.OPEN
    steps: List[RunStep] = Field(min_length=len(STEP_ORDER), max_length=len(STEP_ORDER))

    cancelled_by_ref: Optional[Ref] = None
    cancelled_at: Optional[AwareDatetime] = None

    events: List[RunEvent] = Field(min_length=1, max_length=MAX_EVENTS)

    created_at: AwareDatetime = Field(default_factory=utcnow)
    updated_at: AwareDatetime = Field(default_factory=utcnow)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def revision(self) -> int:
        """Grows by one with every change (each appends one event): the compare-and-set value, and the ``base_revision`` the portal sends back."""

        return len(self.events)

    def step_of(self, kind: StepKind) -> RunStep:
        return next(s for s in self.steps if s.step is kind)

    @property
    def is_final(self) -> bool:
        return self.status is RunStatus.CANCELLED

    @model_validator(mode="after")
    def _invariants(self) -> "PostConsultationRun":
        if [s.step for s in self.steps] != list(STEP_ORDER):
            raise ValueError("a run has each step once, in order")

        first = self.events[0]

        if first.action is not RunAction.CREATED:
            raise ValueError("the first event must be 'created'")

        previous = first
        for event in self.events[1:]:
            if event.action is RunAction.CREATED:
                raise ValueError("'created' can only be the first event")
            if event.from_status is not previous.to_status:
                raise ValueError("the events do not form a chain")
            if event.at < previous.at:
                raise ValueError("events must be in time order")
            previous = event

        if previous.to_status is not self.status:
            raise ValueError("status does not match the last event")

        if self.status is RunStatus.CANCELLED:
            last = self.events[-1]

            if self.cancelled_by_ref != last.actor.ref or self.cancelled_at != last.at:
                raise ValueError("the cancellation does not match the last event")
        else:
            if self.cancelled_by_ref is not None or self.cancelled_at is not None:
                raise ValueError("a run that is not cancelled has no cancellation")
            if self.status is not derive_status(self.steps):
                raise ValueError("status does not match the steps")

        # the steps agree with the history: every attempt is an event, and a step is in the state of its last attempt
        for step in self.steps:
            attempts = [e for e in self.events if e.action is RunAction.ATTEMPTED and e.step is step.step]

            if len(attempts) != step.attempts:
                raise ValueError("a step's attempts do not match the events")

            if attempts:
                last_attempt = attempts[-1]

                if last_attempt.outcome is not step.status or last_attempt.at != step.last_attempt_at:
                    raise ValueError("a step is not in the state of its last attempt")
                if last_attempt.detail != (step.block_reason.value if step.block_reason else step.error_code):
                    raise ValueError("a step's reason does not match its last attempt")
                if last_attempt.artifact_count != len(step.artifact_ids):
                    raise ValueError("a step's drafts do not match its last attempt")

        if self.created_at > self.updated_at:
            raise ValueError("created_at is after updated_at")

        return self


# --- requests and views ---------------------------------------------------------------------------------------------------------

class PrepareRequest(DomainModel):
    """Which steps to run. Omitted: all that are set up."""

    steps: Optional[List[StepKind]] = Field(default=None, min_length=1, max_length=len(STEP_ORDER))

    @field_validator("steps")
    @classmethod
    def _distinct(cls, value):
        if value is not None and len(set(value)) != len(value):
            raise ValueError("steps must be distinct")

        return value


class RetryRequest(DomainModel):
    base_revision: int = Field(ge=1)
    steps: Optional[List[StepKind]] = Field(default=None, min_length=1, max_length=len(STEP_ORDER))

    @field_validator("steps")
    @classmethod
    def _distinct(cls, value):
        if value is not None and len(set(value)) != len(value):
            raise ValueError("steps must be distinct")

        return value


class CancelRunRequest(DomainModel):
    base_revision: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=MAX_REASON_CHARS)


class NextAction(str, Enum):
    NONE = "none"
    REVIEW_DRAFTS = "review_drafts"
    RETRY = "retry"
    GIVE_CONSENT = "give_consent"
    APPROVE_CARE_PLAN = "approve_care_plan"
    REQUEST_ACCESS = "request_access"
    CONTACT_SUPPORT = "contact_support"


class StepView(DomainModel):
    step: StepKind
    status: StepStatus
    block_reason: Optional[BlockReason] = None
    error_code: Optional[str] = None
    attempts: int
    artifact_ids: List[str]
    retryable: bool
    next_action: NextAction
    # The agents' own statuses of the drafts this step made, counted (for example {"draft": 2, "approved": 1}); None when the caller may not view them.
    review: Optional[dict[str, int]] = None


class RunStatusView(DomainModel):
    run: PostConsultationRun
    steps: List[StepView]
    needs_attention: List[StepKind]       # steps that need a person before they can go on: blocked or failed
    awaiting_review: List[StepKind]       # steps whose drafts a doctor has not decided yet


class RunListResponse(DomainModel):
    items: List[PostConsultationRun]
