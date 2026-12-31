"""Patient instructions workflow: draft (from an approved care plan), then edit, approve, discard or withdraw.

What the service guarantees:

* **Drafts only.** The instructions are a document for a clinician to decide on. Each line is the doctor's own sentence from the approved care
  plan, unchanged, or (only if a wording adapter is configured) a plainer wording of it that the doctor must confirm. Nothing is invented, a
  medicine line can be removed or reworded within the numbers and drug names of its original but never added, and nothing here sends the
  instructions to a patient: no port for doing so exists.
* **Released only when approved, and only while the care plan is.** ``released`` returns the approved instructions in their release shape and
  nothing else. Draft, discarded and withdrawn instructions are not released, and neither are approved instructions whose care plan has since been
  withdrawn: what the patient reads can never be stronger than the plan the doctor stands behind.
* **A clinician decides.** Drafting needs ``patient_instructions:draft``; editing, approving, discarding and withdrawing need
  ``patient_instructions:decide``; reading and releasing need ``patient_instructions:view``. Only the doctor of the care plan can act on its
  instructions.
* **Who:** permission first (a caller without it learns nothing), then tenant (another tenant's records look like ones that do not exist), then
  the doctor.
* **Consent:** the patient's consent to patient instructions is required to draft, edit, approve and release. Discarding and withdrawing never
  need it. An unanswerable consent check is a refusal (``CONSENT_UNAVAILABLE``), never a yes.
* **AI wordings:** a line the AI reworded must be confirmed, reworded or removed by the doctor before the instructions can be approved.
* **Missing information is reported, not hidden:** ``gaps`` on the draft and on the released shape.
* **One live set per care plan and language:** drafting again returns it. After a set is discarded or withdrawn, drafting makes a new one.
* **Only approved care plans.** Drafts come from an approved care plan of the caller's own, and name the care plan revision they came from.
* **What was reviewed is what is decided:** each decision names the revision the doctor was looking at; a newer one is ``VERSION_CONFLICT``.
* **Audit:** every change appends one event (who, when, from/to status, reason) in the same transaction as the change.
* **Idempotency:** a decision needs an ``Idempotency-Key``. Repeating the same request returns the instructions as they are and adds nothing; the
  key used for a different action is ``IDEMPOTENCY_CONFLICT``. A draft is idempotent by construction.

Error messages never contain care plan, line or sentence text.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from medscribe.adapters.no_wording import NoWording
from medscribe.core.patient_instructions_drafter import draft_items
from medscribe.domain.care_plan import CarePlan, CarePlanStatus
from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.patient_instructions import (
    ALLOWED_ACTIONS,
    LIVE_STATUSES,
    MAX_EVENT_REASON_CHARS,
    MAX_ITEMS,
    REASON_REQUIRED,
    EditInstructionsRequest,
    InstructionAction,
    InstructionDecisionRequest,
    InstructionEditError,
    InstructionEvent,
    InstructionItem,
    InstructionLanguage,
    InstructionStatus,
    PatientInstructions,
    ReleasedInstructions,
    apply_edit,
    edit_summary,
    resulting_status,
)
from medscribe.domain.review import Author, ReviewerContext
from medscribe.domain.types import (
    PERM_PATIENT_INSTRUCTIONS_DECIDE,
    PERM_PATIENT_INSTRUCTIONS_DRAFT,
    PERM_PATIENT_INSTRUCTIONS_VIEW,
    utcnow,
)
from medscribe.ports.care_plan_repository import CarePlanRepository
from medscribe.ports.consent import ConsentPort, ConsentPurpose
from medscribe.ports.instruction_wording import InstructionWordingPort
from medscribe.ports.patient_instructions_repository import MAX_LIST, PatientInstructionsRepository

CHECK_TIMEOUT_SECONDS = 5.0

_DENIED = "The caller is not permitted to perform this action."
_PLAN_NOT_FOUND = "Care plan not found."
_NOT_FOUND = "Patient instructions not found."
_NO_APPROVED = "There are no approved patient instructions for this care plan."
_KEY = re.compile(r"^[A-Za-z0-9_\-.:]{8,64}$")

_EDIT_ERRORS = {
    "unknown_item": "The edit names a line that is not in the instructions.",
    "medication_changed": "A medicine line can only be reworded so that its numbers and drug names stay as the care plan has them.",
    "nothing_to_confirm": "The edit confirms a line that needs no confirmation.",
    "no_change": "The edit contains no changes.",
    "too_many_items": f"Patient instructions hold at most {MAX_ITEMS} lines.",
    "invalid_item": "The edit would leave a line that is not valid.",
}


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:40]


def instruction_id_for(tenant_id: str, care_plan_id: str, language: str, sequence: int) -> str:
    """The id of the ``sequence``-th set (0, 1, ...) drafted for one care plan in one language: drafting twice at once makes the same id."""

    return "pi_" + _digest("instructions", tenant_id, care_plan_id, language, str(sequence))


def item_id_for(instruction_id: str, source_item_id: str) -> str:
    return "ii_" + _digest("item", instruction_id, source_item_id)


def added_item_id(instruction_id: str, event_id: str, position: int) -> str:
    return "ii_" + _digest("added", instruction_id, event_id, str(position))


def drafted_event_id(instruction_id: str) -> str:
    return "ie_" + _digest("drafted", instruction_id)


def decision_event_id(tenant_id: str, instruction_id: str, doctor_ref: str, idempotency_key: str) -> str:
    return "ie_" + _digest("decision", tenant_id, instruction_id, doctor_ref, idempotency_key)


@dataclass(frozen=True)
class DraftResult:
    instructions: PatientInstructions
    created: bool  # True when this call made the set; False when the care plan already had a live one in this language, returned as it is
    refused_wordings: int = 0  # AI wordings the fidelity guard refused (their lines kept the doctor's sentence)


class PatientInstructionsService:

    def __init__(
        self,
        repository: PatientInstructionsRepository,
        care_plans: CarePlanRepository,
        consent: ConsentPort,
        wording: InstructionWordingPort | None = None,
        *,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self._repository = repository
        self._care_plans = care_plans
        self._consent = consent
        self._wording = wording if wording is not None else NoWording()
        self._now = now

    # --- helpers ---------------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext, permission: str) -> None:
        if not isinstance(ctx, ReviewerContext) or permission not in ctx.permissions:
            raise _denied()

    async def _load_care_plan(self, ctx: ReviewerContext, care_plan_id: str) -> CarePlan:
        plan = await self._care_plans.get(ctx.tenant_id, care_plan_id)

        if plan is None or plan.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _PLAN_NOT_FOUND)

        if plan.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return plan

    async def _load(self, ctx: ReviewerContext, instruction_id: str) -> PatientInstructions:
        found = await self._repository.get(ctx.tenant_id, instruction_id)

        if found is None or found.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

        if found.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return found

    async def _require_consent(self, ctx: ReviewerContext, patient_ref: str) -> None:
        """Fails closed: only an explicit ``True`` passes."""

        try:
            granted = await asyncio.wait_for(
                self._consent.is_granted(ctx, patient_ref, ConsentPurpose.PATIENT_INSTRUCTIONS), timeout=CHECK_TIMEOUT_SECONDS
            )
        except Exception:
            raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.") from None

        if granted is True:
            return

        if granted is False:
            raise AuthorizationError(ErrorCode.CONSENT_REQUIRED, "The patient's consent for patient instructions is not on record.")

        raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.")

    @staticmethod
    def _check_key(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not _KEY.match(idempotency_key):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An Idempotency-Key of 8 to 64 letters, digits or - _ . : is required.")

        return idempotency_key

    async def _mine_for_care_plan(self, ctx: ReviewerContext, care_plan_id: str) -> list[PatientInstructions]:
        found = await self._repository.list_for_care_plan(ctx.tenant_id, care_plan_id)

        return [i for i in found if i.tenant_id == ctx.tenant_id and i.doctor_ref == ctx.doctor_ref]

    async def _plan_is_approved(self, ctx: ReviewerContext, care_plan_id: str) -> bool:
        plan = await self._care_plans.get(ctx.tenant_id, care_plan_id)

        return plan is not None and plan.tenant_id == ctx.tenant_id and plan.status is CarePlanStatus.APPROVED

    # --- draft -------------------------------------------------------------------------------------------------------------

    async def draft(self, ctx: ReviewerContext, care_plan_id: str, language: InstructionLanguage) -> DraftResult:
        """Draft the patient instructions of the approved care plan in one language. Calling it again returns the live set (a draft or an
        approved set) of that language when there is one."""

        self._authorize(ctx, PERM_PATIENT_INSTRUCTIONS_DRAFT)

        if not isinstance(language, InstructionLanguage):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The language must be 'ar' or 'en'.")

        plan = await self._load_care_plan(ctx, care_plan_id)

        if plan.status is not CarePlanStatus.APPROVED:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "Patient instructions can only be drafted from an approved care plan.")

        await self._require_consent(ctx, plan.patient_ref)

        existing = [i for i in await self._mine_for_care_plan(ctx, care_plan_id) if i.language is language]
        live = [i for i in existing if i.status in LIVE_STATUSES]

        if live:
            return DraftResult(live[0], False)

        drafted = await draft_items(plan, language, self._wording)

        if len(drafted.specs) > MAX_ITEMS:  # cannot happen for a care plan (it holds at most MAX_ITEMS), but a cut list would be worse than none
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"The care plan has more than {MAX_ITEMS} items.")

        instruction_id = instruction_id_for(ctx.tenant_id, plan.care_plan_id, language.value, len(existing))
        now = self._now()
        instructions = PatientInstructions(
            instruction_id=instruction_id,
            tenant_id=ctx.tenant_id,
            patient_ref=plan.patient_ref,
            care_plan_id=plan.care_plan_id,
            care_plan_revision=plan.revision,
            note_id=plan.note_id,
            note_version=plan.note_version,
            language=language,
            doctor_ref=ctx.doctor_ref,
            encounter_ref=plan.encounter_ref,
            status=InstructionStatus.DRAFT,
            items=[
                InstructionItem(
                    item_id=item_id_for(instruction_id, spec.source_item_id),
                    section=spec.section,
                    text=spec.text,
                    wording=spec.wording,
                    source_item_id=spec.source_item_id,
                    source_text=spec.source_text,
                    needs_confirmation=spec.needs_confirmation,
                )
                for spec in drafted.specs
            ],
            events=[InstructionEvent(event_id=drafted_event_id(instruction_id), action=InstructionAction.DRAFTED, actor=Author(kind="ai"),
                                     at=now, to_status=InstructionStatus.DRAFT)],
            created_at=now,
            updated_at=now,
        )

        try:
            await self._repository.add(instructions)
        except WorkflowError as exc:
            if exc.code not in (ErrorCode.INVALID_INPUT, ErrorCode.VERSION_CONFLICT):
                raise

            # another request drafted for this care plan and language at the same moment: its set is the care plan's set
            live = [
                i for i in await self._mine_for_care_plan(ctx, care_plan_id) if i.language is language and i.status in LIVE_STATUSES
            ]

            if not live:
                raise

            return DraftResult(live[0], False)

        return DraftResult(instructions, True, drafted.refused)

    # --- read --------------------------------------------------------------------------------------------------------------

    async def get(self, ctx: ReviewerContext, instruction_id: str) -> PatientInstructions:
        self._authorize(ctx, PERM_PATIENT_INSTRUCTIONS_VIEW)

        return await self._load(ctx, instruction_id)

    async def list_for_care_plan(self, ctx: ReviewerContext, care_plan_id: str) -> list[PatientInstructions]:
        self._authorize(ctx, PERM_PATIENT_INSTRUCTIONS_VIEW)
        await self._load_care_plan(ctx, care_plan_id)

        return await self._mine_for_care_plan(ctx, care_plan_id)

    async def list_mine(
        self, ctx: ReviewerContext, *, status: InstructionStatus | None = None, limit: int = 100
    ) -> list[PatientInstructions]:
        self._authorize(ctx, PERM_PATIENT_INSTRUCTIONS_VIEW)

        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        return await self._repository.list_for_doctor(ctx.tenant_id, ctx.doctor_ref, status=status, limit=limit)

    async def released(self, ctx: ReviewerContext, care_plan_id: str, language: InstructionLanguage) -> ReleasedInstructions:
        """The approved patient instructions of the care plan in one language, in their release shape. Draft, discarded and withdrawn sets are
        never released; neither is a set whose care plan is no longer approved, and a patient who has withdrawn consent gets nothing."""

        self._authorize(ctx, PERM_PATIENT_INSTRUCTIONS_VIEW)
        plan = await self._load_care_plan(ctx, care_plan_id)

        approved = [
            i for i in await self._mine_for_care_plan(ctx, care_plan_id) if i.language is language and i.status is InstructionStatus.APPROVED
        ]

        if not approved or plan.status is not CarePlanStatus.APPROVED:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NO_APPROVED)

        await self._require_consent(ctx, plan.patient_ref)

        return approved[0].released()

    async def released_by_id(self, ctx: ReviewerContext, instruction_id: str) -> ReleasedInstructions:
        """The same, for one set by its id (used for the export)."""

        self._authorize(ctx, PERM_PATIENT_INSTRUCTIONS_VIEW)
        found = await self._load(ctx, instruction_id)

        if found.status is not InstructionStatus.APPROVED or not await self._plan_is_approved(ctx, found.care_plan_id):
            raise WorkflowError(ErrorCode.NOT_FOUND, _NO_APPROVED)

        await self._require_consent(ctx, found.patient_ref)

        return found.released()

    # --- decide ------------------------------------------------------------------------------------------------------------

    async def approve(
        self, ctx: ReviewerContext, instruction_id: str, request: InstructionDecisionRequest, *, idempotency_key: str
    ) -> PatientInstructions:
        return await self._act(ctx, instruction_id, InstructionAction.APPROVED, request, idempotency_key, consent=True)

    async def discard(
        self, ctx: ReviewerContext, instruction_id: str, request: InstructionDecisionRequest, *, idempotency_key: str
    ) -> PatientInstructions:
        return await self._act(ctx, instruction_id, InstructionAction.DISCARDED, request, idempotency_key)

    async def withdraw(
        self, ctx: ReviewerContext, instruction_id: str, request: InstructionDecisionRequest, *, idempotency_key: str
    ) -> PatientInstructions:
        return await self._act(ctx, instruction_id, InstructionAction.WITHDRAWN, request, idempotency_key)

    async def edit(
        self, ctx: ReviewerContext, instruction_id: str, request: EditInstructionsRequest, *, idempotency_key: str
    ) -> PatientInstructions:
        return await self._act(ctx, instruction_id, InstructionAction.EDITED, request, idempotency_key, consent=True)

    async def _act(
        self,
        ctx: ReviewerContext,
        instruction_id: str,
        action: InstructionAction,
        request: InstructionDecisionRequest | EditInstructionsRequest,
        idempotency_key: str,
        *,
        consent: bool = False,
    ) -> PatientInstructions:
        self._authorize(ctx, PERM_PATIENT_INSTRUCTIONS_DECIDE)

        key = self._check_key(idempotency_key)
        current = await self._load(ctx, instruction_id)
        event_id = decision_event_id(ctx.tenant_id, current.instruction_id, ctx.doctor_ref, key)

        replay = self._replayed(current, event_id, action)

        if replay is not None:
            return replay

        if request.base_revision != current.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The patient instructions have changed. Reload them and try again.")

        if action not in ALLOWED_ACTIONS[current.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"Patient instructions that are {current.status.value} cannot be {action.value}.")

        if action is InstructionAction.EDITED:
            assert isinstance(request, EditInstructionsRequest)
            reason = (request.note or "").strip() or None
        else:
            reason = (request.reason or "").strip() or None

        if action in REASON_REQUIRED and (reason is None or len(reason) < 3):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A reason is required for this action.")

        items = current.items

        if action is InstructionAction.EDITED:
            try:
                items = apply_edit(current.items, request, lambda position: added_item_id(current.instruction_id, event_id, position))
            except InstructionEditError as exc:
                raise WorkflowError(ErrorCode.INVALID_INPUT, _EDIT_ERRORS.get(str(exc), "The edit cannot be applied.")) from None

            reason = (f"changed: {edit_summary(request)}" + (f"; {reason}" if reason else ""))[:MAX_EVENT_REASON_CHARS]

        if action is InstructionAction.APPROVED:
            if current.approval_blockers:
                raise WorkflowError(
                    ErrorCode.INVALID_INPUT, "The patient instructions cannot be approved yet: " + ", ".join(current.approval_blockers) + ".",
                )

            if not await self._plan_is_approved(ctx, current.care_plan_id):
                raise WorkflowError(ErrorCode.INVALID_TRANSITION, "The care plan these instructions come from is no longer approved.")

        if consent:
            await self._require_consent(ctx, current.patient_ref)

        now = max(self._now(), current.updated_at)  # never before the last change: server clocks can differ by milliseconds
        new_status = resulting_status(action, current.status)
        event = InstructionEvent(
            event_id=event_id,
            action=action,
            actor=Author(kind="clinician", ref=ctx.doctor_ref),
            at=now,
            from_status=current.status,
            to_status=new_status,
            reason=reason,
        )
        data = {name: getattr(current, name) for name in PatientInstructions.model_fields}
        data.update(items=[i.model_dump() for i in items], status=new_status, events=[*current.events, event], updated_at=now)

        if action is not InstructionAction.EDITED:
            data.update(decided_by_ref=ctx.doctor_ref, decided_at=now)

        updated = PatientInstructions.model_validate(data)

        try:
            await self._repository.replace(updated, expected_revision=current.revision)
        except WorkflowError as exc:
            if exc.code is not ErrorCode.VERSION_CONFLICT:
                raise

            # the same request arriving twice at once: the first one won, and this is a repeat of it
            stored = await self._repository.get(ctx.tenant_id, current.instruction_id)
            replay = None if stored is None else self._replayed(stored, event_id, action)

            if replay is None:
                raise

            return replay

        return updated

    @staticmethod
    def _replayed(instructions: PatientInstructions, event_id: str, action: InstructionAction) -> PatientInstructions | None:
        """The instructions as they are, when this exact request was already carried out; ``IDEMPOTENCY_CONFLICT`` when the key was used for
        something else."""

        for event in instructions.events:
            if event.event_id == event_id:
                if event.action is not action:
                    raise WorkflowError(ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different action.")

                return instructions

        return None
