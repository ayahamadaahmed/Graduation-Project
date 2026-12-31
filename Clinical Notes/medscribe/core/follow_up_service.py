"""Follow-up workflow: propose (AI draft), then edit, accept, dismiss, complete or cancel (clinician).

What the service guarantees:

* **Drafts only.** The agent creates items as ``proposed``. Nothing here sends a message, books an appointment or
  contacts a patient, and no port for doing so exists: accepting an item records a decision, it does not carry it out.
* **A clinician decides.** Only a caller with ``follow_ups:decide`` can edit, accept, dismiss, complete or cancel, and
  only on their own items. The AI author can appear only on the ``proposed`` event.
* **Who:** permission first (a caller without it learns nothing), then tenant (another tenant's item looks like one
  that does not exist), then the doctor: the database decides tenant and patient, the doctor of an item is decided here.
* **Consent:** the patient's consent for follow-up planning is required to propose (before any plan text reaches the
  model), to accept and to edit. Withdrawing something (dismiss, cancel) and recording that it happened (complete) never
  need it. An unanswerable consent check is a refusal (``CONSENT_UNAVAILABLE``), never a yes.
* **Only approved notes.** Proposals come from the follow-up and investigation items of an approved, current note, and
  every proposal names the item and note version it came from.
* **What was reviewed is what is decided:** each decision names the revision the doctor was looking at; a newer one is
  ``VERSION_CONFLICT`` and nothing changes.
* **Audit:** every change appends one event (who, when, from/to status, reason) in the same transaction as the change.
* **Idempotency:** a decision needs an ``Idempotency-Key``. Repeating the same request returns the item as it is and adds
  nothing; the key used for a different action is ``IDEMPOTENCY_CONFLICT``. A proposal is idempotent by construction: its
  ids come from the note, so the same note never gets two sets of proposals.

Error messages never contain note, plan or follow-up text.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable

from medscribe.core.follow_up_proposer import (
    CATEGORY_FOLLOW_UP,
    CATEGORY_INVESTIGATION,
    FollowUpProposer,
    SourceItem,
)
from medscribe.domain.enums import ErrorCode, NoteStatus
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.follow_up import (
    ALLOWED_ACTIONS,
    REASON_REQUIRED,
    EditFollowUpRequest,
    FollowUpAction,
    FollowUpDecisionRequest,
    FollowUpEvent,
    FollowUpEvidence,
    FollowUpItem,
    FollowUpSource,
    FollowUpStatus,
    MAX_REASON_CHARS,
    resulting_status,
)
from medscribe.domain.review import Author, NoteDraft, ReviewerContext
from medscribe.domain.types import PERM_FU_DECIDE, PERM_FU_PROPOSE, PERM_FU_VIEW, utcnow
from medscribe.ports.consent import ConsentPort, ConsentPurpose
from medscribe.ports.follow_up_repository import MAX_LIST, FollowUpRepository
from medscribe.ports.note_repository import NoteRepository

CONSENT_TIMEOUT_SECONDS = 5.0

_DENIED = "The caller is not permitted to perform this action."
_NOTE_NOT_FOUND = "Note not found."
_ITEM_NOT_FOUND = "Follow-up item not found."
_KEY = re.compile(r"^[A-Za-z0-9_\-.:]{8,64}$")


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:40]


def item_id_for(tenant_id: str, note_id: str, note_version: int, source_item_id: str) -> str:
    """The id of the proposal for one plan item of one note version: the same plan item always gets the same id."""

    return "fu_" + _digest("item", tenant_id, note_id, str(note_version), source_item_id)


def proposed_event_id(item_id: str) -> str:
    return "fe_" + _digest("proposed", item_id)


def decision_event_id(tenant_id: str, item_id: str, doctor_ref: str, idempotency_key: str) -> str:
    return "fe_" + _digest("decision", tenant_id, item_id, doctor_ref, idempotency_key)


@dataclass(frozen=True)
class ProposalResult:
    items: list[FollowUpItem]
    created: int  # how many were created by this call (0 when the note already had proposals)


class FollowUpService:

    def __init__(
        self,
        repository: FollowUpRepository,
        notes: NoteRepository,
        proposer: FollowUpProposer,
        consent: ConsentPort,
        *,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self._repository = repository
        self._notes = notes
        self._proposer = proposer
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

    async def _load_item(self, ctx: ReviewerContext, item_id: str) -> FollowUpItem:
        item = await self._repository.get(ctx.tenant_id, item_id)

        if item is None or item.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _ITEM_NOT_FOUND)

        if item.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return item

    async def _require_consent(self, ctx: ReviewerContext, patient_ref: str) -> None:
        """Fails closed: only an explicit ``True`` passes."""

        try:
            granted = await asyncio.wait_for(
                self._consent.is_granted(ctx, patient_ref, ConsentPurpose.FOLLOW_UP_PLANNING),
                timeout=CONSENT_TIMEOUT_SECONDS,
            )
        except Exception:
            raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.") from None

        if granted is True:
            return

        if granted is False:
            raise AuthorizationError(
                ErrorCode.CONSENT_REQUIRED, "The patient's consent for follow-up planning is not on record."
            )

        raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.")

    @staticmethod
    def _check_key(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not _KEY.match(idempotency_key):
            raise WorkflowError(
                ErrorCode.INVALID_INPUT, "An Idempotency-Key of 8 to 64 letters, digits or - _ . : is required."
            )

        return idempotency_key

    # --- propose -----------------------------------------------------------------------------------------------------------

    @staticmethod
    def _sources(draft: NoteDraft) -> list[SourceItem]:
        plan = draft.current_version.soap.plan
        sources = []

        for category, items in ((CATEGORY_FOLLOW_UP, plan.follow_up), (CATEGORY_INVESTIGATION, plan.investigations)):
            for item in items:
                sources.append(
                    SourceItem(
                        item.item_id, category, item.text, tuple(e.quote for e in item.evidence)[:5], item.uncertain
                    )
                )

        return sources

    async def propose(self, ctx: ReviewerContext, note_id: str) -> ProposalResult:
        """Draft follow-up items from the approved note. Calling it again returns the items that exist."""

        self._authorize(ctx, PERM_FU_PROPOSE)

        record = await self._load_note(ctx, note_id)
        draft = record.draft

        if draft.status is not NoteStatus.APPROVED or record.superseded_by is not None:
            raise WorkflowError(
                ErrorCode.INVALID_TRANSITION, "Follow-ups can only be proposed for an approved, current note."
            )

        if not draft.patient_ref:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note has no patient reference.")

        await self._require_consent(ctx, draft.patient_ref)  # before any plan text reaches the model

        existing = await self._mine_for_note(ctx, note_id)

        if existing:
            return ProposalResult(existing, 0)

        sources = self._sources(draft)

        if not sources:
            return ProposalResult([], 0)

        result = await self._proposer.propose(sources, language=draft.output_language.value)
        version = draft.current_version.version
        start = self._now()
        items = []

        for position, proposal in enumerate(result.proposals):
            # one microsecond apart, so the lists (oldest first / newest first) keep the order of the note
            now = start + timedelta(microseconds=position)
            item_id = item_id_for(ctx.tenant_id, draft.note_id, version, proposal.source_item_id)
            items.append(
                FollowUpItem(
                    item_id=item_id,
                    tenant_id=ctx.tenant_id,
                    patient_ref=draft.patient_ref,
                    note_id=draft.note_id,
                    doctor_ref=ctx.doctor_ref,
                    kind=proposal.kind,
                    title=proposal.title,
                    priority=proposal.priority,
                    timeframe_days=proposal.timeframe_days,
                    status=FollowUpStatus.PROPOSED,
                    source=FollowUpSource.AI,
                    evidence=FollowUpEvidence(
                        note_id=draft.note_id,
                        note_version=version,
                        source_item_id=proposal.source_item_id,
                        source_uncertain=proposal.uncertain,
                        prompt_version=result.prompt_version,
                        quotes=list(proposal.quotes),
                    ),
                    events=[
                        FollowUpEvent(
                            event_id=proposed_event_id(item_id),
                            action=FollowUpAction.PROPOSED,
                            actor=Author(kind="ai"),
                            at=now,
                            to_status=FollowUpStatus.PROPOSED,
                        )
                    ],
                    created_at=now,
                    updated_at=now,
                )
            )

        try:
            await self._repository.add_all(items)
        except WorkflowError as exc:
            if exc.code not in (ErrorCode.INVALID_INPUT, ErrorCode.VERSION_CONFLICT):
                raise

            # another request proposed for this note at the same moment: its items are the note's items
            existing = await self._mine_for_note(ctx, note_id)

            if not existing:
                raise

            return ProposalResult(existing, 0)

        return ProposalResult(items, len(items))

    async def _mine_for_note(self, ctx: ReviewerContext, note_id: str) -> list[FollowUpItem]:
        found = await self._repository.list_for_note(ctx.tenant_id, note_id)

        return [i for i in found if i.tenant_id == ctx.tenant_id and i.doctor_ref == ctx.doctor_ref]

    # --- read --------------------------------------------------------------------------------------------------------------

    async def get(self, ctx: ReviewerContext, item_id: str) -> FollowUpItem:
        self._authorize(ctx, PERM_FU_VIEW)

        return await self._load_item(ctx, item_id)

    async def list_for_note(self, ctx: ReviewerContext, note_id: str) -> list[FollowUpItem]:
        self._authorize(ctx, PERM_FU_VIEW)
        await self._load_note(ctx, note_id)

        return await self._mine_for_note(ctx, note_id)

    async def list_mine(
        self, ctx: ReviewerContext, *, status: FollowUpStatus | None = None, limit: int = 100
    ) -> list[FollowUpItem]:
        self._authorize(ctx, PERM_FU_VIEW)

        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        return await self._repository.list_for_doctor(ctx.tenant_id, ctx.doctor_ref, status=status, limit=limit)

    # --- decide ------------------------------------------------------------------------------------------------------------

    async def accept(
        self, ctx: ReviewerContext, item_id: str, request: FollowUpDecisionRequest, *, idempotency_key: str
    ) -> FollowUpItem:
        return await self._act(ctx, item_id, FollowUpAction.ACCEPTED, request, idempotency_key, consent=True)

    async def dismiss(
        self, ctx: ReviewerContext, item_id: str, request: FollowUpDecisionRequest, *, idempotency_key: str
    ) -> FollowUpItem:
        return await self._act(ctx, item_id, FollowUpAction.DISMISSED, request, idempotency_key)

    async def complete(
        self, ctx: ReviewerContext, item_id: str, request: FollowUpDecisionRequest, *, idempotency_key: str
    ) -> FollowUpItem:
        return await self._act(ctx, item_id, FollowUpAction.COMPLETED, request, idempotency_key)

    async def cancel(
        self, ctx: ReviewerContext, item_id: str, request: FollowUpDecisionRequest, *, idempotency_key: str
    ) -> FollowUpItem:
        return await self._act(ctx, item_id, FollowUpAction.CANCELLED, request, idempotency_key)

    async def edit(
        self, ctx: ReviewerContext, item_id: str, request: EditFollowUpRequest, *, idempotency_key: str
    ) -> FollowUpItem:
        return await self._act(ctx, item_id, FollowUpAction.EDITED, request, idempotency_key, consent=True)

    async def _act(
        self,
        ctx: ReviewerContext,
        item_id: str,
        action: FollowUpAction,
        request: FollowUpDecisionRequest | EditFollowUpRequest,
        idempotency_key: str,
        *,
        consent: bool = False,
    ) -> FollowUpItem:
        self._authorize(ctx, PERM_FU_DECIDE)

        key = self._check_key(idempotency_key)
        item = await self._load_item(ctx, item_id)
        event_id = decision_event_id(ctx.tenant_id, item.item_id, ctx.doctor_ref, key)

        replay = await self._replayed(item, event_id, action)

        if replay is not None:
            return replay

        if request.base_revision != item.revision:
            raise WorkflowError(
                ErrorCode.VERSION_CONFLICT, "The follow-up item has changed. Reload it and try again."
            )

        if action not in ALLOWED_ACTIONS[item.status]:
            raise WorkflowError(
                ErrorCode.INVALID_TRANSITION, f"A follow-up item that is {item.status.value} cannot be {action.value}."
            )

        reason = (request.reason or "").strip() or None

        if action in REASON_REQUIRED and (reason is None or len(reason) < 3):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A reason is required for this action.")

        changes: dict[str, Any] = {}

        if action is FollowUpAction.EDITED:
            assert isinstance(request, EditFollowUpRequest)
            changes = {k: v for k, v in request.changes().items() if getattr(item, k) != v}

            if not changes:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "The edit contains no changes.")

            reason = ("changed: " + ", ".join(sorted(changes)) + (f"; {reason}" if reason else ""))[:MAX_REASON_CHARS]

        if consent:
            await self._require_consent(ctx, item.patient_ref)

        now = max(self._now(), item.updated_at)  # never before the item's last change: server clocks can differ by milliseconds
        new_status = resulting_status(action, item.status)
        event = FollowUpEvent(
            event_id=event_id,
            action=action,
            actor=Author(kind="clinician", ref=ctx.doctor_ref),
            at=now,
            from_status=item.status,
            to_status=new_status,
            reason=reason,
        )
        data = {name: getattr(item, name) for name in FollowUpItem.model_fields}
        data.update(changes)
        data.update(status=new_status, events=[*item.events, event], updated_at=max(now, item.updated_at))

        if action is not FollowUpAction.EDITED:
            data.update(decided_by_ref=ctx.doctor_ref, decided_at=now)

        updated = FollowUpItem.model_validate(data)

        try:
            await self._repository.replace(updated, expected_revision=item.revision)
        except WorkflowError as exc:
            if exc.code is not ErrorCode.VERSION_CONFLICT:
                raise

            # the same request arriving twice at once: the first one won, and this is a repeat of it
            current = await self._repository.get(ctx.tenant_id, item.item_id)
            replay = None if current is None else await self._replayed(current, event_id, action)

            if replay is None:
                raise

            return replay

        return updated

    @staticmethod
    async def _replayed(item: FollowUpItem, event_id: str, action: FollowUpAction) -> FollowUpItem | None:
        """The item as it is, when this exact request was already carried out; ``IDEMPOTENCY_CONFLICT`` when the key
        was used for something else."""

        for event in item.events:
            if event.event_id == event_id:
                if event.action is not action:
                    raise WorkflowError(
                        ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different action."
                    )

                return item

        return None
