"""The doctor workspace: a queue of the doctor's notes and one aggregated view of a note, built only by READING.

It asks the note store and the post-consultation orchestrator, which in turn ask the agents' own services as the same doctor with the same
permissions. It writes nothing, calls no agent's draft method, and returns no clinical text: references, statuses, counts, ids and the name of the
next human step. A part the caller may not see is ``null``, never a guess.

Rules, in the order they are checked: the ``workspace:view`` permission; the tenant (another tenant's note looks like ``not_found``); the doctor
(``not_authorized``). Runs and the agents' counts are shown only to a caller who also holds ``post_consultation:view`` (and, for each agent's counts,
that agent's own view permission, which the agent enforces).
"""

from __future__ import annotations

from medscribe.core.post_consultation_service import PostConsultationService, next_action_for
from medscribe.domain.enums import ErrorCode, NoteStatus
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.post_consultation import STEP_ORDER, BlockReason, PostConsultationRun, RunStatus, StepKind, StepStatus
from medscribe.domain.review import ReviewerContext
from medscribe.domain.types import PERM_POST_CONSULTATION_VIEW, PERM_WORKSPACE_VIEW
from medscribe.domain.workspace import (
    DEFAULT_QUEUE,
    MAX_QUEUE,
    NoteHeader,
    QueueItem,
    QueueResponse,
    RunSummary,
    SectionView,
    WorkspaceAction,
    WorkspaceView,
    action_for,
    header_from_draft,
    ordered,
)
from medscribe.ports.note_listing import MAX_LIST, NoteListing
from medscribe.ports.note_repository import NoteRepository

_DENIED = "The caller is not permitted to perform this action."
_NOT_FOUND = "Note not found."
_UNDECIDED = {"draft", "proposed"}


def summary_of(run: PostConsultationRun) -> RunSummary:
    return RunSummary(run_id=run.run_id, status=run.status, revision=run.revision, created_at=run.created_at, updated_at=run.updated_at)


def _is_current(run: PostConsultationRun, header: NoteHeader) -> bool:
    return run.note_id == header.note_id and run.note_version == header.version and run.status is not RunStatus.CANCELLED


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _plan_approved_since(step, counts: dict) -> bool:
    """A step that waited for a care plan to be approved, while the care plan agent's records now show an approved plan: the wait is over, though
    the run has not been tried again, so the next step is to retry, not to approve."""

    return (
        step.status is StepStatus.BLOCKED
        and step.block_reason is BlockReason.AWAITING_CARE_PLAN_APPROVAL
        and bool((counts.get(StepKind.CARE_PLAN) or {}).get("approved", 0))
    )


def _undecided(review: dict[str, int] | None) -> bool:
    return review is None or any(count for status, count in review.items() if status in _UNDECIDED)


class WorkspaceService:

    def __init__(self, listing: NoteListing, notes: NoteRepository, orchestrator: PostConsultationService) -> None:
        self._listing = listing
        self._notes = notes
        self._orchestrator = orchestrator

    @staticmethod
    def _authorize(ctx: ReviewerContext) -> None:
        if not isinstance(ctx, ReviewerContext) or PERM_WORKSPACE_VIEW not in ctx.permissions:
            raise _denied()

    @staticmethod
    def _sees_runs(ctx: ReviewerContext) -> bool:
        return PERM_POST_CONSULTATION_VIEW in ctx.permissions

    # --- the queue ---------------------------------------------------------------------------------------------------------

    async def queue(self, ctx: ReviewerContext, *, status: NoteStatus | None = None, limit: int = DEFAULT_QUEUE) -> QueueResponse:
        """The doctor's notes: those with something waiting first, then by the time of the last change, newest first. Runs and the actions that come
        from them are shown only to a caller who may view runs. The queue reads no agent's records, so a step that made drafts is listed but not
        claimed to wait for a decision: ``GET .../workspace`` of the note says that."""

        self._authorize(ctx)

        if not 1 <= limit <= MAX_QUEUE:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_QUEUE}.")

        headers = await self._listing.list_for_doctor(ctx.tenant_id, ctx.doctor_ref, status=status, include_superseded=False, limit=limit + 1)
        truncated = len(headers) > limit
        headers = headers[:limit]
        visible = self._sees_runs(ctx)
        runs = await self._runs_of(ctx, headers) if visible else {}
        items = [self._item(h, runs.get(h.note_id), visible) for h in headers]
        items.sort(key=lambda item: not item.actions)           # stable: those with something waiting first, the rest keep their order

        return QueueResponse(items=items, runs_visible=visible, truncated=truncated)

    async def _runs_of(self, ctx: ReviewerContext, headers: list[NoteHeader]) -> dict[str, PostConsultationRun]:
        recent = await self._orchestrator.list_mine(ctx, limit=MAX_LIST)       # newest first
        found: dict[str, PostConsultationRun] = {}
        by_note = {h.note_id: h for h in headers}

        for run in recent:
            header = by_note.get(run.note_id)

            if header is not None and run.note_id not in found and _is_current(run, header):
                found[run.note_id] = run

        if len(recent) >= MAX_LIST:
            # the doctor has more runs than one page: a note without a run here may still have an older one, so ask for it
            for header in headers:
                if header.status is NoteStatus.APPROVED and header.note_id not in found:
                    for run in await self._orchestrator.list_for_note(ctx, header.note_id):
                        if _is_current(run, header):
                            found[header.note_id] = run

        return found

    @staticmethod
    def _item(header: NoteHeader, run: PostConsultationRun | None, visible: bool) -> QueueItem:
        actions: list[WorkspaceAction] = []
        drafted, attention = [], []

        if header.status is NoteStatus.DRAFT:
            actions.append(WorkspaceAction.REVIEW_NOTE)
        elif header.status is NoteStatus.APPROVED and visible:
            if run is None:
                if header.patient_ref:               # the orchestrator refuses a note with no patient, so it is not offered
                    actions.append(WorkspaceAction.PREPARE_DRAFTS)
            else:
                for step in run.steps:
                    if step.status is StepStatus.DRAFTED:
                        drafted.append(step.step)
                    elif step.status in (StepStatus.BLOCKED, StepStatus.FAILED, StepStatus.PENDING):
                        action = action_for(next_action_for(step, None, True))

                        if step.status is not StepStatus.PENDING:
                            attention.append(step.step)

                        if action is not None:
                            actions.append(action)

        return QueueItem(note=header, run=None if run is None else summary_of(run), drafted_steps=drafted, attention_steps=attention,
                         actions=ordered(actions))

    # --- one note ----------------------------------------------------------------------------------------------------------

    async def workspace(self, ctx: ReviewerContext, note_id: str) -> WorkspaceView:
        """Everything about one note that a doctor decides next: its header, its current run, and for each agent what the run says, what the agent's
        own records say now and the next step."""

        self._authorize(ctx)
        record = await self._notes.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

        if record.draft.doctor_ref != ctx.doctor_ref:
            raise _denied()

        header = header_from_draft(record.draft, superseded=record.superseded_by is not None)
        visible = self._sees_runs(ctx)
        approved = header.status is NoteStatus.APPROVED and not header.superseded
        runs = await self._orchestrator.list_for_note(ctx, note_id) if visible and approved else []
        current = next((r for r in reversed(runs) if _is_current(r, header)), None)
        cancelled = sum(1 for r in runs if r.note_version == header.version and r.status is RunStatus.CANCELLED)
        counts = await self._orchestrator.review_counts(ctx, note_id) if visible and approved else {}
        wired = set(self._orchestrator.available_steps)
        sections, actions = [], []

        if header.status is NoteStatus.DRAFT:
            actions.append(WorkspaceAction.REVIEW_NOTE)
        elif approved and visible and current is None and header.patient_ref:
            actions.append(WorkspaceAction.PREPARE_DRAFTS)

        for kind in STEP_ORDER:
            review = counts.get(kind)
            step = current.step_of(kind) if current is not None else None

            if step is not None:
                action = action_for(next_action_for(step, review, kind in wired))

                if action is WorkspaceAction.APPROVE_CARE_PLAN and _plan_approved_since(step, counts):
                    action = WorkspaceAction.RETRY
            else:
                action = WorkspaceAction.REVIEW_DRAFTS if review is not None and _undecided(review) else None

            if action is not None:
                actions.append(action)

            sections.append(SectionView(
                step=kind,
                set_up=kind in wired,
                run_status=None if step is None else step.status,
                block_reason=None if step is None else step.block_reason,
                error_code=None if step is None else step.error_code,
                attempts=0 if step is None else step.attempts,
                artifact_ids=[] if step is None else list(step.artifact_ids),
                review=review,
                next_action=action,
            ))

        return WorkspaceView(note=header, run=None if current is None else summary_of(current), runs_visible=visible, cancelled_runs=cancelled,
                             sections=sections, actions=ordered(actions))
