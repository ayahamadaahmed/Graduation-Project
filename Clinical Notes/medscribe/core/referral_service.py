"""Referral workflow: draft (from what the doctor stated, or written by the doctor), then edit, approve, discard, record what happened to it, or cancel.

What the service guarantees:

* **Drafts only.** A referral is a document for a clinician to decide on. Nothing here sends it, books an appointment or contacts the
  patient or another provider, and no port for doing so exists: ``approved`` means a clinician stands behind the text; ``sent``,
  ``accepted``, ``declined`` and ``completed`` are facts a person records after they happened elsewhere.
* **No model.** The drafts are built in code from the approved note's own words (``referral_drafter``): the specialty is the one the doctor
  named, the reason is the doctor's own sentence, the context is copied from the approved note. Nothing is written by a model.
* **A clinician decides.** Drafting needs ``referrals:draft``; editing, approving, discarding and cancelling need ``referrals:decide``;
  recording that it was sent, accepted, declined or completed needs ``referrals:status``; reading needs ``referrals:view``. Only the
  referring doctor of the referral can act on it.
* **Who:** permission first (a caller without it learns nothing), then tenant (another tenant's referral looks like one that does not
  exist), then the doctor: the database decides tenant and patient, the doctor of a referral is decided here.
* **Consent:** the patient's consent to have their clinical context shared in a referral is required to draft, to write one, to edit
  and to approve. Withdrawing something (discard, cancel) and recording that something happened never need it. An unanswerable consent
  check is a refusal (``CONSENT_UNAVAILABLE``), never a yes.
* **Destination:** a named destination provider must be authorized by the directory when it is set and again when the referral is
  approved. A destination that cannot be checked is ``DESTINATION_UNAVAILABLE``, an unauthorized one ``DESTINATION_NOT_AUTHORIZED``;
  neither is ever read as a yes.
* **Only approved notes.** Drafts come from an approved, current note of the caller's own, and every draft names the note version (and,
  for an AI draft, the plan item) it came from.
* **What was reviewed is what is decided:** each decision names the revision the doctor was looking at; a newer one is
  ``VERSION_CONFLICT`` and nothing changes.
* **Audit:** every change appends one event (who, when, from/to status, reason) in the same transaction as the change.
* **Idempotency:** a decision needs an ``Idempotency-Key``. Repeating the same request returns the referral as it is and adds nothing;
  the key used for a different action is ``IDEMPOTENCY_CONFLICT``. An AI draft is idempotent by construction (its ids come from the
  note); a referral the doctor writes takes its id from the key.

Error messages never contain note, reason or context text.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable

from medscribe.core.referral_drafter import context_of, draft_referrals
from medscribe.domain.enums import ErrorCode, NoteStatus
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.referral import (
    ALLOWED_ACTIONS,
    MAX_EVENT_REASON_CHARS,
    REASON_REQUIRED,
    CreateReferralRequest,
    EditReferralRequest,
    Referral,
    ReferralAction,
    ReferralDecisionRequest,
    ReferralEvent,
    ReferralEvidence,
    ReferralSource,
    ReferralStatus,
    resulting_status,
)
from medscribe.domain.review import Author, ReviewerContext
from medscribe.domain.types import (
    PERM_REFERRAL_DECIDE,
    PERM_REFERRAL_DRAFT,
    PERM_REFERRAL_STATUS,
    PERM_REFERRAL_VIEW,
    utcnow,
)
from medscribe.ports.consent import ConsentPort, ConsentPurpose
from medscribe.ports.note_repository import NoteRepository
from medscribe.ports.referral_destinations import ReferralDestinationDirectory
from medscribe.ports.referral_repository import MAX_LIST, ReferralRepository

CHECK_TIMEOUT_SECONDS = 5.0

_DENIED = "The caller is not permitted to perform this action."
_NOTE_NOT_FOUND = "Note not found."
_NOT_FOUND = "Referral not found."
_KEY = re.compile(r"^[A-Za-z0-9_\-.:]{8,64}$")


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:40]


def referral_id_for(tenant_id: str, note_id: str, note_version: int, source_item_id: str) -> str:
    """The id of the draft for one plan item of one note version: the same plan item always gets the same id."""

    return "rf_" + _digest("item", tenant_id, note_id, str(note_version), source_item_id)


def written_referral_id(tenant_id: str, doctor_ref: str, note_id: str, idempotency_key: str) -> str:
    """The id of a referral the doctor writes: it comes from the request's key, so repeating the request finds the same referral."""

    return "rf_" + _digest("written", tenant_id, doctor_ref, note_id, idempotency_key)


def drafted_event_id(referral_id: str) -> str:
    return "re_" + _digest("drafted", referral_id)


def decision_event_id(tenant_id: str, referral_id: str, doctor_ref: str, idempotency_key: str) -> str:
    return "re_" + _digest("decision", tenant_id, referral_id, doctor_ref, idempotency_key)


@dataclass(frozen=True)
class DraftResult:
    referrals: list[Referral]
    created: int  # how many were created by this call (0 when the note already had referrals)


class ReferralService:

    def __init__(
        self,
        repository: ReferralRepository,
        notes: NoteRepository,
        destinations: ReferralDestinationDirectory,
        consent: ConsentPort,
        *,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self._repository = repository
        self._notes = notes
        self._destinations = destinations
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
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "Referrals can only be drafted for an approved, current note.")

        if not draft.patient_ref:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note has no patient reference.")

        return record

    async def _load(self, ctx: ReviewerContext, referral_id: str) -> Referral:
        item = await self._repository.get(ctx.tenant_id, referral_id)

        if item is None or item.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

        if item.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return item

    async def _require_consent(self, ctx: ReviewerContext, patient_ref: str) -> None:
        """Fails closed: only an explicit ``True`` passes."""

        try:
            granted = await asyncio.wait_for(
                self._consent.is_granted(ctx, patient_ref, ConsentPurpose.REFERRAL_SHARING), timeout=CHECK_TIMEOUT_SECONDS
            )
        except Exception:
            raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.") from None

        if granted is True:
            return

        if granted is False:
            raise AuthorizationError(ErrorCode.CONSENT_REQUIRED, "The patient's consent for a referral is not on record.")

        raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.")

    async def _require_destination(self, ctx: ReviewerContext, destination_ref: str) -> None:
        """Fails closed: only an explicit ``True`` passes."""

        try:
            allowed = await asyncio.wait_for(
                self._destinations.is_authorized(ctx, destination_ref), timeout=CHECK_TIMEOUT_SECONDS
            )
        except Exception:
            raise WorkflowError(ErrorCode.DESTINATION_UNAVAILABLE, "The destination could not be verified.") from None

        if allowed is True:
            return

        if allowed is False:
            raise AuthorizationError(ErrorCode.DESTINATION_NOT_AUTHORIZED, "This destination is not authorized for referrals.")

        raise WorkflowError(ErrorCode.DESTINATION_UNAVAILABLE, "The destination could not be verified.")

    @staticmethod
    def _check_key(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not _KEY.match(idempotency_key):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An Idempotency-Key of 8 to 64 letters, digits or - _ . : is required.")

        return idempotency_key

    # --- draft -------------------------------------------------------------------------------------------------------------

    async def draft(self, ctx: ReviewerContext, note_id: str) -> DraftResult:
        """Draft the referrals the doctor stated in the approved note. Calling it again returns the referrals that exist."""

        self._authorize(ctx, PERM_REFERRAL_DRAFT)

        record = await self._load_approved_note(ctx, note_id)
        draft = record.draft

        await self._require_consent(ctx, draft.patient_ref)

        existing = await self._mine_for_note(ctx, note_id)

        if existing:
            return DraftResult(existing, 0)

        soap = draft.current_version.soap
        specs = draft_referrals(soap)

        if not specs:
            return DraftResult([], 0)

        context = context_of(soap)
        version = draft.current_version.version
        start = self._now()
        items = []

        for position, spec in enumerate(specs):
            now = start + timedelta(microseconds=position)  # one microsecond apart, so the lists keep the order of the note
            referral_id = referral_id_for(ctx.tenant_id, draft.note_id, version, spec.source_item_id)
            items.append(
                Referral(
                    referral_id=referral_id,
                    tenant_id=ctx.tenant_id,
                    patient_ref=draft.patient_ref,
                    note_id=draft.note_id,
                    doctor_ref=ctx.doctor_ref,
                    encounter_ref=draft.encounter_ref,
                    specialty=spec.specialty,
                    reason=spec.reason,
                    urgency=spec.urgency,
                    status=ReferralStatus.DRAFT,
                    source=ReferralSource.AI,
                    evidence=ReferralEvidence(
                        note_id=draft.note_id,
                        note_version=version,
                        source_item_id=spec.source_item_id,
                        source_uncertain=spec.uncertain,
                        quotes=list(spec.quotes),
                        context=context,
                        specialty_hints=list(spec.specialty_hints),
                    ),
                    events=[
                        ReferralEvent(
                            event_id=drafted_event_id(referral_id),
                            action=ReferralAction.DRAFTED,
                            actor=Author(kind="ai"),
                            at=now,
                            to_status=ReferralStatus.DRAFT,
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

            # another request drafted for this note at the same moment: its referrals are the note's referrals
            existing = await self._mine_for_note(ctx, note_id)

            if not existing:
                raise

            return DraftResult(existing, 0)

        return DraftResult(items, len(items))

    async def create(
        self, ctx: ReviewerContext, note_id: str, request: CreateReferralRequest, *, idempotency_key: str
    ) -> Referral:
        """A referral the doctor writes for an approved note of their own. It is a draft like any other."""

        self._authorize(ctx, PERM_REFERRAL_DRAFT)

        key = self._check_key(idempotency_key)
        record = await self._load_approved_note(ctx, note_id)
        draft = record.draft
        referral_id = written_referral_id(ctx.tenant_id, ctx.doctor_ref, draft.note_id, key)
        same = await self._repository.get(ctx.tenant_id, referral_id)

        if same is not None:
            return self._same_request(same, request)

        await self._require_consent(ctx, draft.patient_ref)

        if request.destination_ref is not None:
            await self._require_destination(ctx, request.destination_ref)

        now = self._now()
        item = Referral(
            referral_id=referral_id,
            tenant_id=ctx.tenant_id,
            patient_ref=draft.patient_ref,
            note_id=draft.note_id,
            doctor_ref=ctx.doctor_ref,
            encounter_ref=draft.encounter_ref,
            specialty=request.specialty,
            reason=request.reason,
            urgency=request.urgency,
            destination_ref=request.destination_ref,
            status=ReferralStatus.DRAFT,
            source=ReferralSource.CLINICIAN,
            evidence=ReferralEvidence(
                note_id=draft.note_id, note_version=draft.current_version.version, context=context_of(draft.current_version.soap)
            ),
            events=[
                ReferralEvent(
                    event_id=drafted_event_id(referral_id),
                    action=ReferralAction.DRAFTED,
                    actor=Author(kind="clinician", ref=ctx.doctor_ref),
                    at=now,
                    to_status=ReferralStatus.DRAFT,
                )
            ],
            created_at=now,
            updated_at=now,
        )

        try:
            await self._repository.add_all([item])
        except WorkflowError as exc:
            if exc.code not in (ErrorCode.INVALID_INPUT, ErrorCode.VERSION_CONFLICT):
                raise

            current = await self._repository.get(ctx.tenant_id, referral_id)

            if current is None:
                raise

            return self._same_request(current, request)

        return item

    @staticmethod
    def _same_request(stored: Referral, request: CreateReferralRequest) -> Referral:
        """The referral this key already created, when the request is the same one; ``IDEMPOTENCY_CONFLICT`` when the key was used for
        a different request. The first draft is compared, so later edits do not make a repeat look different."""

        first = stored.events[0]

        if (
            stored.source is not ReferralSource.CLINICIAN
            or first.action is not ReferralAction.DRAFTED
            or (stored.revision == 1 and (stored.specialty, stored.reason, stored.urgency, stored.destination_ref)
                != (request.specialty, request.reason, request.urgency, request.destination_ref))
        ):
            raise WorkflowError(ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different request.")

        return stored

    async def _mine_for_note(self, ctx: ReviewerContext, note_id: str) -> list[Referral]:
        found = await self._repository.list_for_note(ctx.tenant_id, note_id)

        return [i for i in found if i.tenant_id == ctx.tenant_id and i.doctor_ref == ctx.doctor_ref]

    # --- read --------------------------------------------------------------------------------------------------------------

    async def get(self, ctx: ReviewerContext, referral_id: str) -> Referral:
        self._authorize(ctx, PERM_REFERRAL_VIEW)

        return await self._load(ctx, referral_id)

    async def list_for_note(self, ctx: ReviewerContext, note_id: str) -> list[Referral]:
        self._authorize(ctx, PERM_REFERRAL_VIEW)
        await self._load_note(ctx, note_id)

        return await self._mine_for_note(ctx, note_id)

    async def list_mine(
        self, ctx: ReviewerContext, *, status: ReferralStatus | None = None, limit: int = 100
    ) -> list[Referral]:
        self._authorize(ctx, PERM_REFERRAL_VIEW)

        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        return await self._repository.list_for_doctor(ctx.tenant_id, ctx.doctor_ref, status=status, limit=limit)

    # --- decide and record -------------------------------------------------------------------------------------------------

    async def approve(
        self, ctx: ReviewerContext, referral_id: str, request: ReferralDecisionRequest, *, idempotency_key: str
    ) -> Referral:
        return await self._act(ctx, referral_id, ReferralAction.APPROVED, request, idempotency_key, PERM_REFERRAL_DECIDE, consent=True)

    async def discard(
        self, ctx: ReviewerContext, referral_id: str, request: ReferralDecisionRequest, *, idempotency_key: str
    ) -> Referral:
        return await self._act(ctx, referral_id, ReferralAction.DISCARDED, request, idempotency_key, PERM_REFERRAL_DECIDE)

    async def cancel(
        self, ctx: ReviewerContext, referral_id: str, request: ReferralDecisionRequest, *, idempotency_key: str
    ) -> Referral:
        return await self._act(ctx, referral_id, ReferralAction.CANCELLED, request, idempotency_key, PERM_REFERRAL_DECIDE)

    async def edit(
        self, ctx: ReviewerContext, referral_id: str, request: EditReferralRequest, *, idempotency_key: str
    ) -> Referral:
        return await self._act(ctx, referral_id, ReferralAction.EDITED, request, idempotency_key, PERM_REFERRAL_DECIDE, consent=True)

    async def mark_sent(
        self, ctx: ReviewerContext, referral_id: str, request: ReferralDecisionRequest, *, idempotency_key: str
    ) -> Referral:
        return await self._act(ctx, referral_id, ReferralAction.SENT, request, idempotency_key, PERM_REFERRAL_STATUS)

    async def mark_accepted(
        self, ctx: ReviewerContext, referral_id: str, request: ReferralDecisionRequest, *, idempotency_key: str
    ) -> Referral:
        return await self._act(ctx, referral_id, ReferralAction.ACCEPTED, request, idempotency_key, PERM_REFERRAL_STATUS)

    async def mark_declined(
        self, ctx: ReviewerContext, referral_id: str, request: ReferralDecisionRequest, *, idempotency_key: str
    ) -> Referral:
        return await self._act(ctx, referral_id, ReferralAction.DECLINED, request, idempotency_key, PERM_REFERRAL_STATUS)

    async def mark_completed(
        self, ctx: ReviewerContext, referral_id: str, request: ReferralDecisionRequest, *, idempotency_key: str
    ) -> Referral:
        return await self._act(ctx, referral_id, ReferralAction.COMPLETED, request, idempotency_key, PERM_REFERRAL_STATUS)

    async def _act(
        self,
        ctx: ReviewerContext,
        referral_id: str,
        action: ReferralAction,
        request: ReferralDecisionRequest | EditReferralRequest,
        idempotency_key: str,
        permission: str,
        *,
        consent: bool = False,
    ) -> Referral:
        self._authorize(ctx, permission)

        key = self._check_key(idempotency_key)
        item = await self._load(ctx, referral_id)
        event_id = decision_event_id(ctx.tenant_id, item.referral_id, ctx.doctor_ref, key)

        replay = self._replayed(item, event_id, action)

        if replay is not None:
            return replay

        if request.base_revision != item.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The referral has changed. Reload it and try again.")

        if action not in ALLOWED_ACTIONS[item.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"A referral that is {item.status.value} cannot be {action.value}.")

        if action is ReferralAction.EDITED:
            assert isinstance(request, EditReferralRequest)
            reason = (request.note or "").strip() or None
        else:
            reason = (request.reason or "").strip() or None

        if action in REASON_REQUIRED and (reason is None or len(reason) < 3):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A reason is required for this action.")

        changes: dict[str, Any] = {}

        if action is ReferralAction.EDITED:
            changes = {k: v for k, v in request.changes().items() if getattr(item, k) != v}

            if not changes:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "The edit contains no changes.")

            reason = ("changed: " + ", ".join(sorted(changes)) + (f"; {reason}" if reason else ""))[:MAX_EVENT_REASON_CHARS]

        if action is ReferralAction.APPROVED and item.approval_blockers:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A specialty must be chosen before the referral can be approved.")

        if consent:
            await self._require_consent(ctx, item.patient_ref)

        if changes.get("destination_ref") is not None:
            await self._require_destination(ctx, changes["destination_ref"])

        if action is ReferralAction.APPROVED and item.destination_ref is not None:
            await self._require_destination(ctx, item.destination_ref)  # a destination chosen earlier may have lost its authorization

        now = max(self._now(), item.updated_at)  # never before the referral's last change: server clocks can differ by milliseconds
        new_status = resulting_status(action, item.status)
        event = ReferralEvent(
            event_id=event_id,
            action=action,
            actor=Author(kind="clinician", ref=ctx.doctor_ref),
            at=now,
            from_status=item.status,
            to_status=new_status,
            reason=reason,
        )
        data = {name: getattr(item, name) for name in Referral.model_fields}
        data.update(changes)
        data.update(status=new_status, events=[*item.events, event], updated_at=now)

        if action is not ReferralAction.EDITED:
            data.update(decided_by_ref=ctx.doctor_ref, decided_at=now)

        updated = Referral.model_validate(data)

        try:
            await self._repository.replace(updated, expected_revision=item.revision)
        except WorkflowError as exc:
            if exc.code is not ErrorCode.VERSION_CONFLICT:
                raise

            # the same request arriving twice at once: the first one won, and this is a repeat of it
            current = await self._repository.get(ctx.tenant_id, item.referral_id)
            replay = None if current is None else self._replayed(current, event_id, action)

            if replay is None:
                raise

            return replay

        return updated

    @staticmethod
    def _replayed(item: Referral, event_id: str, action: ReferralAction) -> Referral | None:
        """The referral as it is, when this exact request was already carried out; ``IDEMPOTENCY_CONFLICT`` when the key was used for
        something else."""

        for event in item.events:
            if event.event_id == event_id:
                if event.action is not action:
                    raise WorkflowError(ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different action.")

                return item

        return None
