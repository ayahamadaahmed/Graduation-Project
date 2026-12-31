"""The steps of a post-consultation run: one thin wrapper over each agent's own service.

A step does what the doctor could do by calling that agent's draft endpoint, with the doctor's own context: the agent checks its own permission,
the patient's consent for its purpose, the ownership of the note and the state of the note. Nothing is checked here in its place, and nothing is
skipped: a refusal of the agent is the outcome of the step. A step only ever drafts. It never approves, confirms, sends or schedules, and it
never contacts a patient.

``run`` returns a ``StepOutcome`` for the cases the agents treat as normal (drafts made, nothing to draft, a human gate in the way); every other
failure is raised as the agent raised it, and the orchestrator records its code.

``review`` counts the agents' own statuses of the drafts of the note, for the status view; it returns ``None`` when the caller may not view them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol, Sequence

from medscribe.core.care_plan_service import CarePlanService
from medscribe.core.coding_drafter import diagnosis_specs
from medscribe.core.coding_service import CodingService
from medscribe.core.follow_up_service import FollowUpService
from medscribe.core.patient_instructions_service import PatientInstructionsService
from medscribe.core.referral_service import ReferralService
from medscribe.domain.care_plan import CarePlanStatus
from medscribe.domain.enums import ErrorCode, OutputLanguage
from medscribe.domain.errors import AuthorizationError, ClinicalNotesError, WorkflowError
from medscribe.domain.patient_instructions import InstructionLanguage
from medscribe.domain.post_consultation import BlockReason, StepKind, StepStatus
from medscribe.domain.review import ReviewerContext
from medscribe.ports.note_repository import NoteRepository

# The agents' statuses that still wait for a doctor's decision.
UNDECIDED_STATUSES = frozenset({"draft", "proposed"})


@dataclass(frozen=True)
class StepOutcome:
    status: StepStatus
    artifact_ids: tuple[str, ...] = ()
    block_reason: BlockReason | None = None

    def __post_init__(self) -> None:
        if self.status not in (StepStatus.DRAFTED, StepStatus.NOTHING_TO_DRAFT, StepStatus.BLOCKED):
            raise ValueError("a step ends drafted, with nothing to draft, or blocked")

        if (self.status is StepStatus.DRAFTED) != bool(self.artifact_ids) or (self.status is StepStatus.BLOCKED) != (self.block_reason is not None):
            raise ValueError("drafted outcomes list their drafts and blocked outcomes name their reason")


def drafted(ids: Sequence[str]) -> StepOutcome:
    return StepOutcome(StepStatus.DRAFTED, tuple(ids)) if ids else StepOutcome(StepStatus.NOTHING_TO_DRAFT)


def blocked(reason: BlockReason) -> StepOutcome:
    return StepOutcome(StepStatus.BLOCKED, block_reason=reason)


def block_for(error: ClinicalNotesError) -> BlockReason | None:
    """The human gate behind a refusal of an agent, when it is one; ``None`` for any other error."""

    return _GATES.get(error.code)


_GATES = {
    ErrorCode.CONSENT_REQUIRED: BlockReason.CONSENT_REQUIRED,
    ErrorCode.CONSENT_UNAVAILABLE: BlockReason.CONSENT_UNAVAILABLE,
    ErrorCode.NOT_AUTHORIZED: BlockReason.NOT_PERMITTED,
    ErrorCode.INTEGRATION_UNAVAILABLE: BlockReason.INTEGRATION_UNAVAILABLE,
}


def counts(items) -> dict[str, int]:
    found: dict[str, int] = {}

    for item in items:
        key = item.status.value
        found[key] = found.get(key, 0) + 1

    return found


class StepRunner(Protocol):
    kind: StepKind

    async def run(self, ctx: ReviewerContext, note_id: str) -> StepOutcome:
        ...

    async def review(self, ctx: ReviewerContext, note_id: str) -> dict[str, int] | None:
        ...


async def _reviewed(read) -> dict[str, int] | None:
    try:
        return counts(await read())
    except ClinicalNotesError:
        return None


class FollowUpStep:
    kind = StepKind.FOLLOW_UP

    def __init__(self, service: FollowUpService) -> None:
        self._service = service

    async def run(self, ctx: ReviewerContext, note_id: str) -> StepOutcome:
        return drafted([i.item_id for i in (await self._service.propose(ctx, note_id)).items])

    async def review(self, ctx: ReviewerContext, note_id: str) -> dict[str, int] | None:
        return await _reviewed(lambda: self._service.list_for_note(ctx, note_id))


class ReferralStep:
    kind = StepKind.REFERRAL

    def __init__(self, service: ReferralService) -> None:
        self._service = service

    async def run(self, ctx: ReviewerContext, note_id: str) -> StepOutcome:
        return drafted([r.referral_id for r in (await self._service.draft(ctx, note_id)).referrals])

    async def review(self, ctx: ReviewerContext, note_id: str) -> dict[str, int] | None:
        return await _reviewed(lambda: self._service.list_for_note(ctx, note_id))


class CarePlanStep:
    kind = StepKind.CARE_PLAN

    def __init__(self, service: CarePlanService) -> None:
        self._service = service

    async def run(self, ctx: ReviewerContext, note_id: str) -> StepOutcome:
        return drafted([(await self._service.draft(ctx, note_id)).care_plan.care_plan_id])

    async def review(self, ctx: ReviewerContext, note_id: str) -> dict[str, int] | None:
        return await _reviewed(lambda: self._service.list_for_note(ctx, note_id))


class CodingStep:
    kind = StepKind.CODING

    def __init__(self, service: CodingService, notes: NoteRepository) -> None:
        self._service = service
        self._notes = notes

    async def run(self, ctx: ReviewerContext, note_id: str) -> StepOutcome:
        try:
            return drafted([(await self._service.draft(ctx, note_id)).suggestions.set_id])
        except WorkflowError as exc:
            if exc.code is not ErrorCode.INVALID_INPUT or not await self._documents_no_diagnosis(ctx, note_id):
                raise

            return StepOutcome(StepStatus.NOTHING_TO_DRAFT)     # a note without a diagnosis is an ordinary note, not a failure

    async def _documents_no_diagnosis(self, ctx: ReviewerContext, note_id: str) -> bool:
        record = await self._notes.get(ctx.tenant_id, note_id)       # the service has already shown that the caller owns this note

        return record is not None and record.draft.tenant_id == ctx.tenant_id and not diagnosis_specs(record.draft.current_version.soap)

    async def review(self, ctx: ReviewerContext, note_id: str) -> dict[str, int] | None:
        return await _reviewed(lambda: self._service.list_for_note(ctx, note_id))


class PatientInstructionsStep:
    """Instructions are drafted from an APPROVED care plan, in the language of the note. Until a doctor approves the plan this step is blocked,
    and it says so: it never approves the plan to get past that."""

    kind = StepKind.PATIENT_INSTRUCTIONS

    def __init__(self, care_plans: CarePlanService, instructions: PatientInstructionsService, notes: NoteRepository) -> None:
        self._care_plans = care_plans
        self._instructions = instructions
        self._notes = notes

    async def run(self, ctx: ReviewerContext, note_id: str) -> StepOutcome:
        plans = await self._care_plans.list_for_note(ctx, note_id)      # checks the caller's permission and the ownership of the note
        approved = [p for p in plans if p.status is CarePlanStatus.APPROVED]

        if not approved:
            live = any(p.status is CarePlanStatus.DRAFT for p in plans)

            return blocked(BlockReason.AWAITING_CARE_PLAN_APPROVAL if live else BlockReason.AWAITING_EARLIER_STEP)

        record = await self._notes.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Note not found.")

        language = InstructionLanguage.AR if record.draft.output_language is OutputLanguage.AR else InstructionLanguage.EN
        result = await self._instructions.draft(ctx, approved[0].care_plan_id, language)

        return drafted([result.instructions.instruction_id])

    async def review(self, ctx: ReviewerContext, note_id: str) -> dict[str, int] | None:
        async def read():
            found = []

            for plan in await self._care_plans.list_for_note(ctx, note_id):
                found.extend(await self._instructions.list_for_care_plan(ctx, plan.care_plan_id))

            return found

        return await _reviewed(read)


def attempt_failure(exc: Exception) -> tuple[StepStatus, str]:
    """(blocked, reason) or (failed, error code) for an exception raised by a step. Only codes are kept: never the message."""

    if isinstance(exc, ClinicalNotesError):
        gate = block_for(exc)

        if gate is not None:
            return StepStatus.BLOCKED, gate.value

        return StepStatus.FAILED, exc.code.value

    return StepStatus.FAILED, ErrorCode.INTERNAL_ERROR.value
