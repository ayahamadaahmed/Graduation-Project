"""Post-consultation orchestrator: after a doctor approves a note, prepare every draft that follows from it, and show what is left to do.

The doctor asks for it (``prepare``); nothing starts by itself when a note is approved. The service only DRAFTS, through the agents' own services
(see ``post_consultation_steps``). It never approves, confirms, sends or schedules anything, never contacts a patient, and never works around a
consent, a permission or a gate of an agent: where an agent refuses, the step is ``blocked`` with the reason, and where it fails, the step is
``failed`` with the error code (never the message).

Check order: permission, then tenant (a note or run of another tenant looks like NOT_FOUND), then doctor (NOT_AUTHORIZED), then the state of the
note or run, then the request.

Every change appends one event; the run is saved with a compare-and-set on the revision. Preparing again returns the run that exists (a note
version has one run that is not cancelled). ``retry`` and ``cancel`` take an ``Idempotency-Key`` and the ``base_revision`` the caller last saw;
sending the same key again returns the result of the first request.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Sequence

from medscribe.core.post_consultation_steps import UNDECIDED_STATUSES, StepRunner, attempt_failure
from medscribe.domain.enums import ErrorCode, NoteStatus
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.post_consultation import (
    ATTEMPTABLE,
    MAX_ATTEMPTS_PER_STEP,
    STEP_ORDER,
    BlockReason,
    CancelRunRequest,
    NextAction,
    PostConsultationRun,
    PrepareRequest,
    RetryRequest,
    RunAction,
    RunEvent,
    RunStatus,
    RunStatusView,
    RunStep,
    StepKind,
    StepStatus,
    StepView,
    derive_status,
)
from medscribe.domain.review import Author, ReviewerContext
from medscribe.domain.types import PERM_POST_CONSULTATION_RUN, PERM_POST_CONSULTATION_VIEW, utcnow
from medscribe.ports.note_repository import NoteRepository
from medscribe.ports.post_consultation_repository import MAX_LIST, PostConsultationRepository

_KEY = re.compile(r"^[A-Za-z0-9_\-.:]{8,64}$")
_DENIED = "You are not allowed to do this."
_NOTE_NOT_FOUND = "Note not found."
_RUN_NOT_FOUND = "Run not found."
_CONFLICT = "The run was changed by someone else. Reload it and try again."
_SAVE_TRIES = 3


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:40]


def run_id_for(tenant_id: str, note_id: str, note_version: int, sequence: int) -> str:
    """The id of the ``sequence``-th run (0, 1, ...) of one version of one note: preparing twice at once makes the same id."""

    return "run_" + _digest("run", tenant_id, note_id, str(note_version), str(sequence))


def created_event_id(run_id: str) -> str:
    return "pe_" + _digest("created", run_id)


def attempt_event_id(tenant_id: str, run_id: str, idempotency_key: str, step: StepKind) -> str:
    return "pe_" + _digest("attempt", tenant_id, run_id, idempotency_key, step.value)


def cancel_event_id(tenant_id: str, run_id: str, idempotency_key: str) -> str:
    return "pe_" + _digest("cancel", tenant_id, run_id, idempotency_key)


@dataclass(frozen=True)
class PrepareResult:
    run: PostConsultationRun
    created: bool  # True when this call made the run; False when the note version already had one, which is returned as it is


def next_action_for(step: RunStep, review: dict[str, int] | None, runnable: bool) -> NextAction:
    if step.status is StepStatus.DRAFTED:
        undecided = review is None or any(count for status, count in review.items() if status in UNDECIDED_STATUSES)

        return NextAction.REVIEW_DRAFTS if undecided else NextAction.NONE

    if step.status is StepStatus.BLOCKED:
        return {
            BlockReason.CONSENT_REQUIRED: NextAction.GIVE_CONSENT,
            BlockReason.NOT_PERMITTED: NextAction.REQUEST_ACCESS,
            BlockReason.AWAITING_CARE_PLAN_APPROVAL: NextAction.APPROVE_CARE_PLAN,
        }.get(step.block_reason, NextAction.RETRY)

    if step.status is StepStatus.FAILED:
        return NextAction.RETRY if step.retryable else NextAction.CONTACT_SUPPORT

    if step.status is StepStatus.PENDING:
        return NextAction.RETRY if runnable else NextAction.NONE

    return NextAction.NONE


class PostConsultationService:

    def __init__(
        self,
        repository: PostConsultationRepository,
        notes: NoteRepository,
        steps: Sequence[StepRunner],
        *,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self._repository = repository
        self._notes = notes
        self._steps: dict[StepKind, StepRunner] = {}

        for runner in steps:
            if runner.kind in self._steps:
                raise ValueError("each step is wired once")
            self._steps[runner.kind] = runner

        self._now = now

    @property
    def available_steps(self) -> list[StepKind]:
        """The steps that are set up, in the order they are tried."""

        return [k for k in STEP_ORDER if k in self._steps]

    # --- helpers -----------------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext, permission: str) -> None:
        if not isinstance(ctx, ReviewerContext) or permission not in ctx.permissions:
            raise _denied()

    @staticmethod
    def _check_key(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not _KEY.match(idempotency_key):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An Idempotency-Key of 8 to 64 letters, digits or - _ . : is required.")

        return idempotency_key

    async def _load_approved_note(self, ctx: ReviewerContext, note_id: str):
        record = await self._notes.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOTE_NOT_FOUND)

        if record.draft.doctor_ref != ctx.doctor_ref:
            raise _denied()

        if record.draft.status is not NoteStatus.APPROVED or record.superseded_by is not None:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "A run can only be prepared for an approved, current note.")

        if not record.draft.patient_ref:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note has no patient reference.")

        return record

    async def _load(self, ctx: ReviewerContext, run_id: str) -> PostConsultationRun:
        run = await self._repository.get(ctx.tenant_id, run_id)

        if run is None or run.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _RUN_NOT_FOUND)

        if run.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return run

    async def _mine_for_note(self, ctx: ReviewerContext, note_id: str) -> list[PostConsultationRun]:
        found = await self._repository.list_for_note(ctx.tenant_id, note_id)

        return [r for r in found if r.tenant_id == ctx.tenant_id and r.doctor_ref == ctx.doctor_ref]

    def _chosen(self, steps: Sequence[StepKind] | None) -> list[StepKind]:
        """The steps a request names (or all that are set up), in the order they are tried. A step that is not set up cannot be asked for."""

        if steps is None:
            chosen = self.available_steps
        else:
            if any(k not in self._steps for k in steps):
                raise WorkflowError(ErrorCode.INVALID_INPUT, "A requested step is not set up on this server.")
            chosen = [k for k in STEP_ORDER if k in steps]

        if not chosen:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "No post-consultation step is set up on this server.")

        return chosen

    # --- prepare -----------------------------------------------------------------------------------------------------------

    async def prepare(self, ctx: ReviewerContext, note_id: str, idempotency_key: str, request: PrepareRequest | None = None) -> PrepareResult:
        """Start the run of the approved note, and try its steps. Calling it again returns the run that exists, without trying anything again
        (``retry`` does that)."""

        self._authorize(ctx, PERM_POST_CONSULTATION_RUN)
        key = self._check_key(idempotency_key)

        record = await self._load_approved_note(ctx, note_id)
        note = record.draft
        version = note.current_version.version
        chosen = self._chosen(None if request is None else request.steps)

        existing = await self._mine_for_note(ctx, note_id)
        live = [r for r in existing if r.note_version == version and r.status is not RunStatus.CANCELLED]

        if live:
            return PrepareResult(live[0], False)

        run_id = run_id_for(ctx.tenant_id, note.note_id, version, sum(1 for r in existing if r.note_version == version))
        now = self._now()
        run = PostConsultationRun(
            run_id=run_id,
            tenant_id=ctx.tenant_id,
            patient_ref=note.patient_ref,
            note_id=note.note_id,
            note_version=version,
            doctor_ref=ctx.doctor_ref,
            encounter_ref=note.encounter_ref,
            status=RunStatus.OPEN,
            steps=[RunStep(step=k, status=StepStatus.PENDING if k in chosen else StepStatus.SKIPPED) for k in STEP_ORDER],
            events=[RunEvent(event_id=created_event_id(run_id), action=RunAction.CREATED, actor=Author(kind="clinician", ref=ctx.doctor_ref),
                             at=now, to_status=RunStatus.OPEN)],
            created_at=now,
            updated_at=now,
        )

        try:
            await self._repository.add(run)
        except WorkflowError as exc:
            if exc.code not in (ErrorCode.INVALID_INPUT, ErrorCode.VERSION_CONFLICT):
                raise

            # another request prepared this note version at the same moment: its run is the note version's run
            live = [r for r in await self._mine_for_note(ctx, note_id) if r.note_version == version and r.status is not RunStatus.CANCELLED]

            if not live:
                raise

            return PrepareResult(live[0], False)

        return PrepareResult(await self._attempt(ctx, run, chosen, key), True)

    # --- retry -------------------------------------------------------------------------------------------------------------

    async def retry(self, ctx: ReviewerContext, run_id: str, idempotency_key: str, request: RetryRequest) -> PostConsultationRun:
        """Try again the steps that are pending, blocked or failed (or the ones named). A step that is settled, drafted or with nothing to draft,
        is left alone."""

        self._authorize(ctx, PERM_POST_CONSULTATION_RUN)
        key = self._check_key(idempotency_key)

        run = await self._load(ctx, run_id)

        if any(attempt_event_id(ctx.tenant_id, run.run_id, key, k) in {e.event_id for e in run.events} for k in StepKind):
            return run      # the same request again: its result

        if run.status is RunStatus.CANCELLED:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "The run was cancelled.")

        if request.base_revision != run.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        if request.steps is None:
            wanted = [s.step for s in run.steps if (s.status in (StepStatus.PENDING, StepStatus.BLOCKED) or (s.status is StepStatus.FAILED and s.retryable))
                      and s.step in self._steps]
        else:
            self._chosen(request.steps)
            wanted = [s.step for s in run.steps if s.step in request.steps and s.status in ATTEMPTABLE]

        wanted = [k for k in wanted if run.step_of(k).attempts < MAX_ATTEMPTS_PER_STEP]

        if not wanted:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "No step can be tried again.")

        return await self._attempt(ctx, run, wanted, key)

    # --- cancel ------------------------------------------------------------------------------------------------------------

    async def cancel(self, ctx: ReviewerContext, run_id: str, idempotency_key: str, request: CancelRunRequest) -> PostConsultationRun:
        """Stop the run. The drafts it made stay where they are, with their own owners and statuses; a later ``prepare`` starts a new run."""

        self._authorize(ctx, PERM_POST_CONSULTATION_RUN)
        key = self._check_key(idempotency_key)

        run = await self._load(ctx, run_id)
        event_id = cancel_event_id(ctx.tenant_id, run.run_id, key)

        if any(e.event_id == event_id for e in run.events):
            return run

        if run.status is RunStatus.CANCELLED:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "The run was already cancelled.")

        if request.base_revision != run.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        def make(current: PostConsultationRun) -> PostConsultationRun:
            at = max(self._now(), current.updated_at)
            event = RunEvent(event_id=event_id, action=RunAction.CANCELLED, actor=Author(kind="clinician", ref=ctx.doctor_ref), at=at,
                             from_status=current.status, to_status=RunStatus.CANCELLED, reason=request.reason)

            return self._with(current, status=RunStatus.CANCELLED, cancelled_by_ref=ctx.doctor_ref, cancelled_at=at, event=event)

        return await self._save(ctx, run, make, event_id)

    # --- attempts ----------------------------------------------------------------------------------------------------------

    @staticmethod
    def _with(run: PostConsultationRun, *, event: RunEvent, steps: list[RunStep] | None = None, status: RunStatus | None = None,
              cancelled_by_ref: str | None = None, cancelled_at: datetime | None = None) -> PostConsultationRun:
        data = run.model_dump()
        data["events"] = [*data["events"], event.model_dump()]
        data["updated_at"] = event.at

        if steps is not None:
            data["steps"] = [s.model_dump() for s in steps]
            data["status"] = derive_status(steps)

        if status is not None:
            data["status"] = status
            data["cancelled_by_ref"] = cancelled_by_ref
            data["cancelled_at"] = cancelled_at

        return PostConsultationRun.model_validate(data)

    async def _attempt(self, ctx: ReviewerContext, run: PostConsultationRun, kinds: Sequence[StepKind], key: str) -> PostConsultationRun:
        for kind in kinds:
            event_id = attempt_event_id(ctx.tenant_id, run.run_id, key, kind)

            if any(e.event_id == event_id for e in run.events):
                continue

            try:
                outcome = await self._steps[kind].run(ctx, run.note_id)
                status, detail, ids = outcome.status, (outcome.block_reason.value if outcome.block_reason else None), list(outcome.artifact_ids)
            except Exception as exc:        # a step that breaks is that step's outcome, not the run's
                status, detail = attempt_failure(exc)
                ids = []

            def make(current: PostConsultationRun, kind=kind, status=status, detail=detail, ids=ids, event_id=event_id) -> PostConsultationRun:
                at = max(self._now(), current.updated_at)
                before = current.step_of(kind)
                after = RunStep(
                    step=kind,
                    status=status,
                    block_reason=BlockReason(detail) if status is StepStatus.BLOCKED else None,
                    error_code=detail if status is StepStatus.FAILED else None,
                    attempts=before.attempts + 1,
                    artifact_ids=ids,
                    last_attempt_at=at,
                )
                steps = [after if s.step is kind else s for s in current.steps]
                event = RunEvent(event_id=event_id, action=RunAction.ATTEMPTED, actor=Author(kind="clinician", ref=ctx.doctor_ref), at=at,
                                 from_status=current.status, to_status=derive_status(steps), step=kind, outcome=status, detail=detail,
                                 artifact_count=len(ids))

                return self._with(current, event=event, steps=steps)

            run = await self._save(ctx, run, make, event_id)

        return run

    async def _save(self, ctx: ReviewerContext, run: PostConsultationRun, make: Callable[[PostConsultationRun], PostConsultationRun],
                    event_id: str) -> PostConsultationRun:
        """Save ``make(run)``; when someone else changed the run first, look at their version and try again (a few times)."""

        current = run

        for attempt in range(_SAVE_TRIES):
            new = make(current)

            try:
                await self._repository.replace(new, expected_revision=current.revision)

                return new
            except WorkflowError as exc:
                if exc.code is not ErrorCode.VERSION_CONFLICT or attempt == _SAVE_TRIES - 1:
                    raise

                fresh = await self._repository.get(ctx.tenant_id, current.run_id)

                if fresh is None:
                    raise

                if any(e.event_id == event_id for e in fresh.events):
                    return fresh        # this very change is already saved

                if fresh.status is RunStatus.CANCELLED:
                    raise WorkflowError(ErrorCode.INVALID_TRANSITION, "The run was cancelled.") from None

                current = fresh

        raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)      # pragma: no cover - the loop always returns or raises

    # --- read --------------------------------------------------------------------------------------------------------------

    async def get(self, ctx: ReviewerContext, run_id: str) -> PostConsultationRun:
        self._authorize(ctx, PERM_POST_CONSULTATION_VIEW)

        return await self._load(ctx, run_id)

    async def list_for_note(self, ctx: ReviewerContext, note_id: str) -> list[PostConsultationRun]:
        self._authorize(ctx, PERM_POST_CONSULTATION_VIEW)
        record = await self._notes.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOTE_NOT_FOUND)

        if record.draft.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return await self._mine_for_note(ctx, note_id)

    async def list_mine(self, ctx: ReviewerContext, *, status: RunStatus | None = None, limit: int = 100) -> list[PostConsultationRun]:
        self._authorize(ctx, PERM_POST_CONSULTATION_VIEW)

        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        return await self._repository.list_for_doctor(ctx.tenant_id, ctx.doctor_ref, status=status, limit=limit)

    @staticmethod
    async def _review_of(ctx: ReviewerContext, runner: StepRunner, note_id: str) -> dict[str, int] | None:
        return await runner.review(ctx, note_id)

    async def review_counts(self, ctx: ReviewerContext, note_id: str) -> dict[StepKind, dict[str, int] | None]:
        """What each set-up agent's own records say about the note now (counts by status), whether or not a run exists. ``None`` for an agent the
        caller may not view or that cannot be read now. The caller must own the note."""

        self._authorize(ctx, PERM_POST_CONSULTATION_VIEW)
        record = await self._notes.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOTE_NOT_FOUND)

        if record.draft.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return {kind: await self._review_of(ctx, self._steps[kind], note_id) for kind in STEP_ORDER if kind in self._steps}

    async def status(self, ctx: ReviewerContext, run_id: str) -> RunStatusView:
        """The run, and for each step what the agent's own records say now: how many of its drafts still wait for a doctor, and what to do next.
        The counts are ``None`` for a step whose agent the caller may not view."""

        run = await self.get(ctx, run_id)
        views = []

        for step in run.steps:
            runner = self._steps.get(step.step)
            review = None

            if runner is not None and step.status is StepStatus.DRAFTED:
                review = await self._review_of(ctx, runner, run.note_id)

            views.append(StepView(
                step=step.step,
                status=step.status,
                block_reason=step.block_reason,
                error_code=step.error_code,
                attempts=step.attempts,
                artifact_ids=list(step.artifact_ids),
                retryable=step.retryable,
                next_action=next_action_for(step, review, runner is not None),
                review=review,
            ))

        needs_attention = [v.step for v in views if v.status in (StepStatus.BLOCKED, StepStatus.FAILED)]
        awaiting_review = [v.step for v in views if v.next_action is NextAction.REVIEW_DRAFTS]

        return RunStatusView(run=run, steps=views, needs_attention=needs_attention, awaiting_review=awaiting_review)
