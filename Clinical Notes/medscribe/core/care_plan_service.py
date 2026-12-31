"""Care plan workflow: draft (from what the doctor stated in an approved note), then edit, approve, discard or withdraw.

What the service guarantees:

* **Drafts only.** A care plan is a document for a clinician to decide on. It is built in code from the approved note's own statements
  (``care_plan_drafter``): nothing is written by a model, nothing is invented, and a planned medication can be removed but never added or
  reworded. Nothing here sends the plan to a patient or books anything, and no port for doing so exists.
* **Released only when approved.** ``released`` returns the approved plan in its release shape (items, who approved, when) and nothing else;
  a draft, a discarded plan and a withdrawn plan are not released. A plan the doctor withdraws stops being released at once.
* **A clinician decides.** Drafting needs ``care_plans:draft``; editing, approving, discarding and withdrawing need ``care_plans:decide``;
  reading and releasing need ``care_plans:view``. Only the doctor of the note can act on its plan.
* **Who:** permission first (a caller without it learns nothing), then tenant (another tenant's plan looks like one that does not exist),
  then the doctor: the database decides tenant and patient, the doctor of a plan is decided here.
* **Consent:** the patient's consent to care planning is required to draft, edit, approve and release. Discarding and withdrawing never
  need it. An unanswerable consent check is a refusal (``CONSENT_UNAVAILABLE``), never a yes.
* **Uncertain statements:** an item the note flags as uncertain must be confirmed or reworded by the doctor before the plan can be approved.
* **One live plan per note:** a note has at most one plan that is a draft or approved. Drafting again returns it. After a plan is discarded or
  withdrawn, drafting makes a new one.
* **Only approved notes.** Drafts come from an approved, current note of the caller's own, and name the note version they came from.
* **What was reviewed is what is decided:** each decision names the revision the doctor was looking at; a newer one is ``VERSION_CONFLICT``.
* **Audit:** every change appends one event (who, when, from/to status, reason) in the same transaction as the change.
* **Idempotency:** a decision needs an ``Idempotency-Key``. Repeating the same request returns the plan as it is and adds nothing; the key
  used for a different action is ``IDEMPOTENCY_CONFLICT``. A draft is idempotent by construction.

Error messages never contain note, item or context text.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from medscribe.core.care_plan_drafter import context_of, draft_items
from medscribe.domain.care_plan import (
    ALLOWED_ACTIONS,
    LIVE_STATUSES,
    MAX_EVENT_REASON_CHARS,
    MAX_ITEMS,
    REASON_REQUIRED,
    CarePlan,
    CarePlanAction,
    CarePlanDecisionRequest,
    CarePlanEditError,
    CarePlanEvent,
    CarePlanItem,
    CarePlanItemSource,
    CarePlanStatus,
    EditCarePlanRequest,
    ReleasedCarePlan,
    apply_edit,
    edit_summary,
    resulting_status,
)
from medscribe.domain.enums import ErrorCode, NoteStatus
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.review import Author, ReviewerContext
from medscribe.domain.types import PERM_CARE_PLAN_DECIDE, PERM_CARE_PLAN_DRAFT, PERM_CARE_PLAN_VIEW, utcnow
from medscribe.ports.care_plan_repository import MAX_LIST, CarePlanRepository
from medscribe.ports.consent import ConsentPort, ConsentPurpose
from medscribe.ports.note_repository import NoteRepository

CHECK_TIMEOUT_SECONDS = 5.0

_DENIED = "The caller is not permitted to perform this action."
_NOTE_NOT_FOUND = "Note not found."
_NOT_FOUND = "Care plan not found."
_NO_APPROVED = "There is no approved care plan for this note."
_KEY = re.compile(r"^[A-Za-z0-9_\-.:]{8,64}$")

_EDIT_ERRORS = {
    "unknown_item": "The edit names an item that is not in the plan.",
    "medication_locked": "A planned medication cannot be reworded: change and approve the note instead. It can be removed.",
    "nothing_to_confirm": "The edit confirms an item that needs no confirmation.",
    "no_change": "The edit contains no changes.",
    "too_many_items": f"A care plan holds at most {MAX_ITEMS} items.",
}


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:40]


def care_plan_id_for(tenant_id: str, note_id: str, note_version: int, sequence: int) -> str:
    """The id of the ``sequence``-th plan (0, 1, ...) drafted for one version of one note: drafting twice at once makes the same id."""

    return "cp_" + _digest("plan", tenant_id, note_id, str(note_version), str(sequence))


def item_id_for(care_plan_id: str, source_item_id: str) -> str:
    return "ci_" + _digest("item", care_plan_id, source_item_id)


def added_item_id(care_plan_id: str, event_id: str, position: int) -> str:
    return "ci_" + _digest("added", care_plan_id, event_id, str(position))


def drafted_event_id(care_plan_id: str) -> str:
    return "ce_" + _digest("drafted", care_plan_id)


def decision_event_id(tenant_id: str, care_plan_id: str, doctor_ref: str, idempotency_key: str) -> str:
    return "ce_" + _digest("decision", tenant_id, care_plan_id, doctor_ref, idempotency_key)


@dataclass(frozen=True)
class DraftResult:
    care_plan: CarePlan
    created: bool  # True when this call made the plan; False when the note already had a live one, which is returned as it is


class CarePlanService:

    def __init__(
        self,
        repository: CarePlanRepository,
        notes: NoteRepository,
        consent: ConsentPort,
        *,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self._repository = repository
        self._notes = notes
        self._consent = consent
        self._now = now

    # --- helpers ---------------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext, permission: str) -> None:
        if not isinstance(ctx, ReviewerContext) or permission not in ctx.permissions:
            raise _denied()

    async def _load_note(self, ctx: ReviewerContext, note_id: str):
        record = await self._notes.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOTE_NOT_FOUND)

        if record.draft.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return record

    async def _load_approved_note(self, ctx: ReviewerContext, note_id: str):
        record = await self._load_note(ctx, note_id)
        draft = record.draft

        if draft.status is not NoteStatus.APPROVED or record.superseded_by is not None:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "Care plans can only be drafted for an approved, current note.")

        if not draft.patient_ref:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note has no patient reference.")

        return record

    async def _load(self, ctx: ReviewerContext, care_plan_id: str) -> CarePlan:
        plan = await self._repository.get(ctx.tenant_id, care_plan_id)

        if plan is None or plan.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

        if plan.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return plan

    async def _require_consent(self, ctx: ReviewerContext, patient_ref: str) -> None:
        """Fails closed: only an explicit ``True`` passes."""

        try:
            granted = await asyncio.wait_for(
                self._consent.is_granted(ctx, patient_ref, ConsentPurpose.CARE_PLANNING), timeout=CHECK_TIMEOUT_SECONDS
            )
        except Exception:
            raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.") from None

        if granted is True:
            return

        if granted is False:
            raise AuthorizationError(ErrorCode.CONSENT_REQUIRED, "The patient's consent for care planning is not on record.")

        raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.")

    @staticmethod
    def _check_key(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not _KEY.match(idempotency_key):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An Idempotency-Key of 8 to 64 letters, digits or - _ . : is required.")

        return idempotency_key

    async def _mine_for_note(self, ctx: ReviewerContext, note_id: str) -> list[CarePlan]:
        found = await self._repository.list_for_note(ctx.tenant_id, note_id)

        return [i for i in found if i.tenant_id == ctx.tenant_id and i.doctor_ref == ctx.doctor_ref]

    # --- draft -------------------------------------------------------------------------------------------------------------

    async def draft(self, ctx: ReviewerContext, note_id: str) -> DraftResult:
        """Draft the care plan of the approved note. Calling it again returns the live plan (a draft or an approved plan) when there is one."""

        self._authorize(ctx, PERM_CARE_PLAN_DRAFT)

        record = await self._load_approved_note(ctx, note_id)
        note = record.draft

        await self._require_consent(ctx, note.patient_ref)

        existing = await self._mine_for_note(ctx, note_id)
        live = [p for p in existing if p.status in LIVE_STATUSES]

        if live:
            return DraftResult(live[0], False)

        soap = note.current_version.soap
        specs = draft_items(soap)

        if len(specs) > MAX_ITEMS:
            raise WorkflowError(
                ErrorCode.INVALID_INPUT,
                f"The note has more than {MAX_ITEMS} plan statements: a care plan cannot be drafted from it without leaving some out.",
            )

        version = note.current_version.version
        plan_id = care_plan_id_for(ctx.tenant_id, note.note_id, version, len(existing))
        now = self._now()
        plan = CarePlan(
            care_plan_id=plan_id,
            tenant_id=ctx.tenant_id,
            patient_ref=note.patient_ref,
            note_id=note.note_id,
            note_version=version,
            doctor_ref=ctx.doctor_ref,
            encounter_ref=note.encounter_ref,
            status=CarePlanStatus.DRAFT,
            items=[
                CarePlanItem(
                    item_id=item_id_for(plan_id, spec.source_item_id),
                    section=spec.section,
                    text=spec.text,
                    source=CarePlanItemSource.AI,
                    source_item_id=spec.source_item_id,
                    needs_confirmation=spec.needs_confirmation,
                    quotes=list(spec.quotes),
                )
                for spec in specs
            ],
            context=context_of(soap),
            events=[CarePlanEvent(event_id=drafted_event_id(plan_id), action=CarePlanAction.DRAFTED, actor=Author(kind="ai"),
                                  at=now, to_status=CarePlanStatus.DRAFT)],
            created_at=now,
            updated_at=now,
        )

        try:
            await self._repository.add(plan)
        except WorkflowError as exc:
            if exc.code not in (ErrorCode.INVALID_INPUT, ErrorCode.VERSION_CONFLICT):
                raise

            # another request drafted for this note at the same moment: its plan is the note's plan
            live = [p for p in await self._mine_for_note(ctx, note_id) if p.status in LIVE_STATUSES]

            if not live:
                raise

            return DraftResult(live[0], False)

        return DraftResult(plan, True)

    # --- read --------------------------------------------------------------------------------------------------------------

    async def get(self, ctx: ReviewerContext, care_plan_id: str) -> CarePlan:
        self._authorize(ctx, PERM_CARE_PLAN_VIEW)

        return await self._load(ctx, care_plan_id)

    async def list_for_note(self, ctx: ReviewerContext, note_id: str) -> list[CarePlan]:
        self._authorize(ctx, PERM_CARE_PLAN_VIEW)
        await self._load_note(ctx, note_id)

        return await self._mine_for_note(ctx, note_id)

    async def list_mine(self, ctx: ReviewerContext, *, status: CarePlanStatus | None = None, limit: int = 100) -> list[CarePlan]:
        self._authorize(ctx, PERM_CARE_PLAN_VIEW)

        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        return await self._repository.list_for_doctor(ctx.tenant_id, ctx.doctor_ref, status=status, limit=limit)

    async def released(self, ctx: ReviewerContext, note_id: str) -> ReleasedCarePlan:
        """The approved care plan of the note in its release shape. Draft, discarded and withdrawn plans are never released, and a patient who
        has withdrawn consent gets nothing released."""

        self._authorize(ctx, PERM_CARE_PLAN_VIEW)
        record = await self._load_note(ctx, note_id)

        approved = [p for p in await self._mine_for_note(ctx, note_id) if p.status is CarePlanStatus.APPROVED]

        if not approved:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NO_APPROVED)

        await self._require_consent(ctx, record.draft.patient_ref)

        return approved[0].released()

    # --- decide ------------------------------------------------------------------------------------------------------------

    async def approve(
        self, ctx: ReviewerContext, care_plan_id: str, request: CarePlanDecisionRequest, *, idempotency_key: str
    ) -> CarePlan:
        return await self._act(ctx, care_plan_id, CarePlanAction.APPROVED, request, idempotency_key, consent=True)

    async def discard(
        self, ctx: ReviewerContext, care_plan_id: str, request: CarePlanDecisionRequest, *, idempotency_key: str
    ) -> CarePlan:
        return await self._act(ctx, care_plan_id, CarePlanAction.DISCARDED, request, idempotency_key)

    async def withdraw(
        self, ctx: ReviewerContext, care_plan_id: str, request: CarePlanDecisionRequest, *, idempotency_key: str
    ) -> CarePlan:
        return await self._act(ctx, care_plan_id, CarePlanAction.WITHDRAWN, request, idempotency_key)

    async def edit(
        self, ctx: ReviewerContext, care_plan_id: str, request: EditCarePlanRequest, *, idempotency_key: str
    ) -> CarePlan:
        return await self._act(ctx, care_plan_id, CarePlanAction.EDITED, request, idempotency_key, consent=True)

    async def _act(
        self,
        ctx: ReviewerContext,
        care_plan_id: str,
        action: CarePlanAction,
        request: CarePlanDecisionRequest | EditCarePlanRequest,
        idempotency_key: str,
        *,
        consent: bool = False,
    ) -> CarePlan:
        self._authorize(ctx, PERM_CARE_PLAN_DECIDE)

        key = self._check_key(idempotency_key)
        plan = await self._load(ctx, care_plan_id)
        event_id = decision_event_id(ctx.tenant_id, plan.care_plan_id, ctx.doctor_ref, key)

        replay = self._replayed(plan, event_id, action)

        if replay is not None:
            return replay

        if request.base_revision != plan.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The care plan has changed. Reload it and try again.")

        if action not in ALLOWED_ACTIONS[plan.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"A care plan that is {plan.status.value} cannot be {action.value}.")

        if action is CarePlanAction.EDITED:
            assert isinstance(request, EditCarePlanRequest)
            reason = (request.note or "").strip() or None
        else:
            reason = (request.reason or "").strip() or None

        if action in REASON_REQUIRED and (reason is None or len(reason) < 3):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A reason is required for this action.")

        items = plan.items

        if action is CarePlanAction.EDITED:
            try:
                items = apply_edit(plan.items, request, lambda position: added_item_id(plan.care_plan_id, event_id, position))
            except CarePlanEditError as exc:
                raise WorkflowError(ErrorCode.INVALID_INPUT, _EDIT_ERRORS.get(str(exc), "The edit cannot be applied.")) from None

            reason = (f"changed: {edit_summary(request)}" + (f"; {reason}" if reason else ""))[:MAX_EVENT_REASON_CHARS]

        if action is CarePlanAction.APPROVED and plan.approval_blockers:
            raise WorkflowError(
                ErrorCode.INVALID_INPUT, "The care plan cannot be approved yet: " + ", ".join(plan.approval_blockers) + ".",
            )

        if consent:
            await self._require_consent(ctx, plan.patient_ref)

        now = max(self._now(), plan.updated_at)  # never before the plan's last change: server clocks can differ by milliseconds
        new_status = resulting_status(action, plan.status)
        event = CarePlanEvent(
            event_id=event_id,
            action=action,
            actor=Author(kind="clinician", ref=ctx.doctor_ref),
            at=now,
            from_status=plan.status,
            to_status=new_status,
            reason=reason,
        )
        data = {name: getattr(plan, name) for name in CarePlan.model_fields}
        data.update(items=[i.model_dump() for i in items], status=new_status, events=[*plan.events, event], updated_at=now)

        if action is not CarePlanAction.EDITED:
            data.update(decided_by_ref=ctx.doctor_ref, decided_at=now)

        updated = CarePlan.model_validate(data)

        try:
            await self._repository.replace(updated, expected_revision=plan.revision)
        except WorkflowError as exc:
            if exc.code is not ErrorCode.VERSION_CONFLICT:
                raise

            # the same request arriving twice at once: the first one won, and this is a repeat of it
            current = await self._repository.get(ctx.tenant_id, plan.care_plan_id)
            replay = None if current is None else self._replayed(current, event_id, action)

            if replay is None:
                raise

            return replay

        return updated

    @staticmethod
    def _replayed(plan: CarePlan, event_id: str, action: CarePlanAction) -> CarePlan | None:
        """The plan as it is, when this exact request was already carried out; ``IDEMPOTENCY_CONFLICT`` when the key was used for something
        else."""

        for event in plan.events:
            if event.event_id == event_id:
                if event.action is not action:
                    raise WorkflowError(ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different action.")

                return plan

        return None
