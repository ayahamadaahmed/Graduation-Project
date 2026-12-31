"""The doctor workspace read model: what a doctor sees first, and what is waiting for them, without opening five agents one by one.

It is a READ model. It holds no clinical text (no note content, diagnosis, quote or patient word): only references, statuses, counts, ids and the
name of the next action. The drafts and every decision about them stay in the agents' own records, which the portal opens through the agents' own
routes. Nothing here changes anything.

* **The queue** lists the doctor's notes (newest change first, those that need the doctor before the others), each with its header, the state of its
  post-consultation run when there is one, and the actions waiting.
* **One note's workspace** adds, per agent, what the run says, what the agent's own records say now (counts by status) and the next action.

``null`` for ``review`` means the caller may not view that agent's records or they cannot be read now; it never means "zero".
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional

from pydantic import AwareDatetime, Field, model_validator

from .base import DomainModel
from .enums import NoteStatus, OutputLanguage
from .post_consultation import BlockReason, NextAction, RunStatus, StepKind, StepStatus
from .types import Ref

MAX_QUEUE = 200
DEFAULT_QUEUE = 50


class WorkspaceAction(str, Enum):
    """What a doctor can do next. It names a human step; it is never something the system does by itself."""

    REVIEW_NOTE = "review_note"                    # the note is still a draft: read, edit, approve or reject it
    PREPARE_DRAFTS = "prepare_drafts"              # the note is approved and nobody has asked for its drafts yet
    REVIEW_DRAFTS = "review_drafts"                # an agent made drafts that no doctor has decided
    APPROVE_CARE_PLAN = "approve_care_plan"        # patient instructions wait for an approved care plan
    GIVE_CONSENT = "give_consent"                  # an agent is blocked until the patient's consent is recorded
    RETRY = "retry"                                # a step can be tried again
    REQUEST_ACCESS = "request_access"              # the doctor lacks a permission an agent needs
    CONTACT_SUPPORT = "contact_support"            # a failure that will not change by trying again


# the orchestrator's own words for the next step, as workspace actions
_FROM_NEXT = {
    NextAction.REVIEW_DRAFTS: WorkspaceAction.REVIEW_DRAFTS,
    NextAction.RETRY: WorkspaceAction.RETRY,
    NextAction.GIVE_CONSENT: WorkspaceAction.GIVE_CONSENT,
    NextAction.APPROVE_CARE_PLAN: WorkspaceAction.APPROVE_CARE_PLAN,
    NextAction.REQUEST_ACCESS: WorkspaceAction.REQUEST_ACCESS,
    NextAction.CONTACT_SUPPORT: WorkspaceAction.CONTACT_SUPPORT,
}

# the order actions are listed in: the doctor's own note first, then what blocks, then what only waits for a decision
ACTION_ORDER = (
    WorkspaceAction.REVIEW_NOTE,
    WorkspaceAction.PREPARE_DRAFTS,
    WorkspaceAction.GIVE_CONSENT,
    WorkspaceAction.APPROVE_CARE_PLAN,
    WorkspaceAction.REQUEST_ACCESS,
    WorkspaceAction.RETRY,
    WorkspaceAction.CONTACT_SUPPORT,
    WorkspaceAction.REVIEW_DRAFTS,
)


def action_for(next_action: NextAction) -> Optional[WorkspaceAction]:
    return _FROM_NEXT.get(next_action)


def ordered(actions) -> List[WorkspaceAction]:
    """The distinct actions, in the order a doctor should meet them."""

    found = set(actions)

    return [a for a in ACTION_ORDER if a in found]


class NoteHeader(DomainModel):
    """The few facts about a note that a list needs. No note content."""

    note_id: str = Field(min_length=1, max_length=64)
    patient_ref: Optional[Ref] = None
    encounter_ref: Optional[Ref] = None
    status: NoteStatus
    version: int = Field(ge=1)
    output_language: OutputLanguage
    superseded: bool = False                   # a newer note replaced it (it was regenerated)
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @model_validator(mode="after")
    def _order(self) -> "NoteHeader":
        if self.updated_at < self.created_at:
            raise ValueError("a note cannot be changed before it was made")

        if self.superseded and self.status is not NoteStatus.REGENERATION_REQUESTED:
            raise ValueError("only a note whose regeneration was requested is superseded")

        return self


def header_from_draft(draft, *, superseded: bool = False) -> NoteHeader:
    """The header of a ``NoteDraft`` (any object with its fields). Takes nothing but references, the status and the times."""

    return NoteHeader(
        note_id=draft.note_id,
        patient_ref=draft.patient_ref,
        encounter_ref=draft.encounter_ref,
        status=draft.status,
        version=draft.current_version.version,
        output_language=draft.output_language,
        superseded=superseded,
        created_at=draft.created_at,
        updated_at=draft.updated_at,
    )


class RunSummary(DomainModel):
    run_id: str
    status: RunStatus
    revision: int = Field(ge=1)
    created_at: AwareDatetime
    updated_at: AwareDatetime


class QueueItem(DomainModel):
    note: NoteHeader
    run: Optional[RunSummary] = None
    drafted_steps: List[StepKind] = Field(default_factory=list)       # steps whose agent made drafts (a doctor may or may not have decided them)
    attention_steps: List[StepKind] = Field(default_factory=list)     # steps that are blocked or failed
    actions: List[WorkspaceAction] = Field(default_factory=list)


class QueueResponse(DomainModel):
    items: List[QueueItem]
    runs_visible: bool            # false: the caller may not view runs, so no item shows one and no "prepare drafts" is claimed
    truncated: bool               # more notes exist than were returned


class SectionView(DomainModel):
    """One agent's part of a note's workspace."""

    step: StepKind
    set_up: bool                                       # the server has this agent wired
    run_status: Optional[StepStatus] = None            # the run's word; None when there is no run
    block_reason: Optional[BlockReason] = None
    error_code: Optional[str] = None
    attempts: int = Field(default=0, ge=0)
    artifact_ids: List[str] = Field(default_factory=list)
    review: Optional[dict[str, int]] = None            # the agent's own records now, counts by status; None = not visible or not readable
    next_action: Optional[WorkspaceAction] = None


class WorkspaceView(DomainModel):
    note: NoteHeader
    run: Optional[RunSummary] = None
    runs_visible: bool
    cancelled_runs: int = Field(default=0, ge=0)
    sections: List[SectionView]
    actions: List[WorkspaceAction]
