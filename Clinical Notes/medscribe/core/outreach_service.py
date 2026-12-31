"""Outreach workflow: prepare (agent draft), then edit, authorize, send or cancel (clinician).

The only code path that can contact a patient. What the service guarantees:

* **Nothing happens by itself.** No timer, no event and no status change sends anything. A request is sent only by a clinician's explicit
  ``dispatch`` call, only after the same clinician (or another one with the grant) authorized this exact wording, and only for a
  follow-up item that is still accepted and unchanged. Preparing a draft never contacts anyone.
* **A clinician decides.** Only a caller with ``outreach:prepare`` (draft, edit, cancel) or ``outreach:authorize`` (authorize, send,
  cancel) can act, and only on their own follow-up items. Viewing needs ``outreach:view``. Permission first (a caller without it learns
  nothing), then tenant (another tenant's request looks like one that does not exist), then the doctor.
* **Consent, per channel, at every step that matters.** The patient's consent for THIS channel (booking, message or call) is required to
  prepare, edit, authorize and send. Cancelling never needs it. It is asked again at the moment of sending, because consent can be
  withdrawn between authorization and sending. An unanswerable check is a refusal (``CONSENT_UNAVAILABLE``), never a yes. No real
  consent source is wired yet: see ``ports/consent.py``.
* **Only what was reviewed is sent.** The request names the follow-up revision it was prepared from; authorizing and sending are refused
  if the item has since changed or is no longer accepted. The authorization stores the hash of the wording and sending checks it. After
  authorization the wording cannot change: cancel and prepare again.
* **Exactly once, as far as this side can make it.** Every action needs an ``Idempotency-Key``; repeating a request returns the stored
  result and sends nothing again. The gateway receives the request id as its own idempotency key, so a retry after an unknown outcome
  (timeout, crash) cannot deliver twice if the gateway honours it (``ports/outreach_gateway.py``).
* **A missing gateway is a refusal.** A channel without a gateway is ``INTEGRATION_UNAVAILABLE`` and nothing is recorded as an attempt.
  A refusal by a gateway, or a failure, is recorded as a ``dispatch_failed`` event (code only) and the request stays authorized.
* **Audit.** Every change appends one event (who, when, from/to status, reason, receipt or failure code) in the same transaction as the
  change. Error messages never contain the wording, a follow-up title, or any patient detail.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from medscribe.core.outreach_drafter import draft_content
from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import AuthorizationError, ClinicalNotesError, WorkflowError
from medscribe.domain.follow_up import FollowUpItem, FollowUpStatus
from medscribe.domain.outreach import (
    ALLOWED_ACTIONS,
    BOOKABLE_KINDS,
    MAX_REASON_CHARS,
    EditOutreachRequest,
    OutreachAction,
    OutreachChannel,
    OutreachDecisionRequest,
    OutreachEvent,
    OutreachRequest,
    OutreachStatus,
    PrepareOutreachRequest,
    content_sha256,
    resulting_status,
)
from medscribe.domain.review import Author, ReviewerContext
from medscribe.domain.types import PERM_OUTREACH_AUTHORIZE, PERM_OUTREACH_PREPARE, PERM_OUTREACH_VIEW, utcnow
from medscribe.ports.consent import ConsentPort, ConsentPurpose
from medscribe.ports.follow_up_repository import FollowUpRepository
from medscribe.ports.outreach_gateway import GatewayRejected, OutreachDispatch, OutreachGateways
from medscribe.ports.outreach_repository import MAX_LIST, OutreachRepository

CONSENT_TIMEOUT_SECONDS = 5.0
GATEWAY_TIMEOUT_SECONDS = 20.0
RECORD_ATTEMPTS = 3

_DENIED = "The caller is not permitted to perform this action."
_NOT_FOUND = "Outreach request not found."
_ITEM_NOT_FOUND = "Follow-up item not found."
_KEY = re.compile(r"^[A-Za-z0-9_\-.:]{8,64}$")
_CODE = re.compile(r"^[a-z0-9_]{1,40}$")
_REFERENCE = re.compile(r"^[A-Za-z0-9_\-.:/=+]{1,128}$")

CONSENT_PURPOSE = {
    OutreachChannel.BOOKING: ConsentPurpose.OUTREACH_BOOKING,
    OutreachChannel.NOTIFICATION: ConsentPurpose.OUTREACH_NOTIFICATION,
    OutreachChannel.VOICE_CALL: ConsentPurpose.OUTREACH_VOICE_CALL,
}


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:40]


def outreach_id_for(tenant_id: str, item_id: str, channel: OutreachChannel, idempotency_key: str) -> str:
    """The id of the request prepared with this key for this item and channel: the same key always gives the same id."""

    return "or_" + _digest("outreach", tenant_id, item_id, channel.value, idempotency_key)


def prepared_event_id(outreach_id: str) -> str:
    return "oe_" + _digest("prepared", outreach_id)


def decision_event_id(tenant_id: str, outreach_id: str, doctor_ref: str, idempotency_key: str) -> str:
    return "oe_" + _digest("decision", tenant_id, outreach_id, doctor_ref, idempotency_key)


def attempt_event_id(tenant_id: str, outreach_id: str, doctor_ref: str, idempotency_key: str, revision: int) -> str:
    """A failed attempt: unlike a decision it can happen again with the same key, so the revision is part of its id."""

    return "oe_" + _digest("attempt", tenant_id, outreach_id, doctor_ref, idempotency_key, str(revision))


@dataclass(frozen=True)
class PrepareResult:
    request: OutreachRequest
    created: bool  # False when the same preparation had already been made


class OutreachService:

    def __init__(
        self,
        repository: OutreachRepository,
        follow_ups: FollowUpRepository,
        consent: ConsentPort,
        gateways: OutreachGateways = OutreachGateways(),
        *,
        now: Callable[[], datetime] = utcnow,
        gateway_timeout: float = GATEWAY_TIMEOUT_SECONDS,
    ) -> None:
        self._repository = repository
        self._follow_ups = follow_ups
        self._consent = consent
        self._gateways = gateways
        self._now = now
        self._gateway_timeout = gateway_timeout

    # --- helpers ---------------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext, *permissions: str) -> None:
        """The caller needs at least one of the permissions."""

        if not isinstance(ctx, ReviewerContext) or not any(p in ctx.permissions for p in permissions):
            raise _denied()

    async def _load_item(self, ctx: ReviewerContext, item_id: str) -> FollowUpItem:
        item = await self._follow_ups.get(ctx.tenant_id, item_id)

        if item is None or item.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _ITEM_NOT_FOUND)

        if item.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return item

    async def _load(self, ctx: ReviewerContext, outreach_id: str) -> OutreachRequest:
        request = await self._repository.get(ctx.tenant_id, outreach_id)

        if request is None or request.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

        if request.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return request

    async def _require_consent(self, ctx: ReviewerContext, patient_ref: str, channel: OutreachChannel) -> None:
        """Fails closed: only an explicit ``True`` passes."""

        purpose = CONSENT_PURPOSE[channel]

        try:
            granted = await asyncio.wait_for(self._consent.is_granted(ctx, patient_ref, purpose), timeout=CONSENT_TIMEOUT_SECONDS)
        except Exception:
            raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.") from None

        if granted is True:
            return

        if granted is False:
            raise AuthorizationError(ErrorCode.CONSENT_REQUIRED, "The patient's consent for this kind of contact is not on record.")

        raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.")

    def _clock(self, current: OutreachRequest) -> datetime:
        """The time of a new event: never before the request's last change. Two servers whose clocks differ by a few milliseconds must not
        make a valid action fail because its event would be older than the one before it."""

        return max(self._now(), current.updated_at)

    @staticmethod
    def _check_key(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not _KEY.match(idempotency_key):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An Idempotency-Key of 8 to 64 letters, digits or - _ . : is required.")

        return idempotency_key

    async def _require_item_unchanged(self, ctx: ReviewerContext, request: OutreachRequest) -> None:
        """The follow-up item is still accepted and is the revision this request was prepared from."""

        item = await self._load_item(ctx, request.item_id)

        if item.status is not FollowUpStatus.ACCEPTED:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "The follow-up item is no longer accepted.")

        if item.revision != request.item_revision or item.patient_ref != request.patient_ref:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The follow-up item changed after this request was prepared. Prepare it again.")

    # --- prepare -----------------------------------------------------------------------------------------------------------

    async def prepare(
        self, ctx: ReviewerContext, item_id: str, request: PrepareOutreachRequest, *, idempotency_key: str
    ) -> PrepareResult:
        """Draft an outreach request for an accepted follow-up item. Repeating the call with the same key returns the same request."""

        self._authorize(ctx, PERM_OUTREACH_PREPARE)

        key = self._check_key(idempotency_key)
        item = await self._load_item(ctx, item_id)
        outreach_id = outreach_id_for(ctx.tenant_id, item.item_id, request.channel, key)
        existing = await self._repository.get(ctx.tenant_id, outreach_id)

        if existing is not None:
            return PrepareResult(existing, False)

        if item.status is not FollowUpStatus.ACCEPTED:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "Outreach can only be prepared for an accepted follow-up item.")

        if request.base_item_revision != item.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The follow-up item has changed. Reload it and try again.")

        if request.channel is OutreachChannel.BOOKING and item.kind not in BOOKABLE_KINDS:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "This kind of follow-up cannot be booked.")

        await self._require_consent(ctx, item.patient_ref, request.channel)  # before anything is drafted

        open_requests = [
            r for r in await self._repository.list_for_item(ctx.tenant_id, item.item_id)
            if r.channel is request.channel and not r.is_final
        ]

        if open_requests:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "There is already an open outreach request for this follow-up and channel.")

        now = self._now()
        content = draft_content(request.channel, request.language, item.kind, item.priority, item.timeframe_days, item.due_on)
        drafted = OutreachRequest(
            outreach_id=outreach_id,
            tenant_id=ctx.tenant_id,
            patient_ref=item.patient_ref,
            item_id=item.item_id,
            doctor_ref=ctx.doctor_ref,
            channel=request.channel,
            language=request.language,
            content=content,
            content_sha256=content_sha256(content),
            item_kind=item.kind,
            item_revision=item.revision,
            priority=item.priority,
            timeframe_days=item.timeframe_days,
            due_on=item.due_on,
            status=OutreachStatus.DRAFT,
            events=[
                OutreachEvent(
                    event_id=prepared_event_id(outreach_id),
                    action=OutreachAction.PREPARED,
                    actor=Author(kind="ai"),
                    at=now,
                    to_status=OutreachStatus.DRAFT,
                )
            ],
            created_at=now,
            updated_at=now,
        )

        try:
            await self._repository.add(drafted)
        except WorkflowError as exc:
            if exc.code not in (ErrorCode.INVALID_INPUT, ErrorCode.VERSION_CONFLICT):
                raise

            # the same preparation arriving twice at once: the first one won, and this is a repeat of it
            existing = await self._repository.get(ctx.tenant_id, outreach_id)

            if existing is None:
                raise

            return PrepareResult(existing, False)

        return PrepareResult(drafted, True)

    # --- read --------------------------------------------------------------------------------------------------------------

    async def get(self, ctx: ReviewerContext, outreach_id: str) -> OutreachRequest:
        self._authorize(ctx, PERM_OUTREACH_VIEW)

        return await self._load(ctx, outreach_id)

    async def list_for_item(self, ctx: ReviewerContext, item_id: str) -> list[OutreachRequest]:
        self._authorize(ctx, PERM_OUTREACH_VIEW)
        await self._load_item(ctx, item_id)
        found = await self._repository.list_for_item(ctx.tenant_id, item_id)

        return [r for r in found if r.tenant_id == ctx.tenant_id and r.doctor_ref == ctx.doctor_ref]

    async def list_mine(
        self, ctx: ReviewerContext, *, status: OutreachStatus | None = None, limit: int = 100
    ) -> list[OutreachRequest]:
        self._authorize(ctx, PERM_OUTREACH_VIEW)

        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        return await self._repository.list_for_doctor(ctx.tenant_id, ctx.doctor_ref, status=status, limit=limit)

    # --- decide ------------------------------------------------------------------------------------------------------------

    async def edit(
        self, ctx: ReviewerContext, outreach_id: str, request: EditOutreachRequest, *, idempotency_key: str
    ) -> OutreachRequest:
        """Change the wording of a draft."""

        return await self._act(ctx, outreach_id, OutreachAction.EDITED, request, idempotency_key, (PERM_OUTREACH_PREPARE,))

    async def authorize(
        self, ctx: ReviewerContext, outreach_id: str, request: OutreachDecisionRequest, *, idempotency_key: str
    ) -> OutreachRequest:
        """Approve this exact wording for sending. Nothing is sent."""

        return await self._act(ctx, outreach_id, OutreachAction.AUTHORIZED, request, idempotency_key, (PERM_OUTREACH_AUTHORIZE,))

    async def cancel(
        self, ctx: ReviewerContext, outreach_id: str, request: OutreachDecisionRequest, *, idempotency_key: str
    ) -> OutreachRequest:
        return await self._act(
            ctx, outreach_id, OutreachAction.CANCELLED, request, idempotency_key, (PERM_OUTREACH_PREPARE, PERM_OUTREACH_AUTHORIZE)
        )

    async def _act(
        self,
        ctx: ReviewerContext,
        outreach_id: str,
        action: OutreachAction,
        request: EditOutreachRequest | OutreachDecisionRequest,
        idempotency_key: str,
        permissions: tuple[str, ...],
    ) -> OutreachRequest:
        self._authorize(ctx, *permissions)

        key = self._check_key(idempotency_key)
        current = await self._load(ctx, outreach_id)
        event_id = decision_event_id(ctx.tenant_id, current.outreach_id, ctx.doctor_ref, key)
        replay = self._replayed(current, event_id, action)

        if replay is not None:
            return replay

        if request.base_revision != current.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The outreach request has changed. Reload it and try again.")

        if action not in ALLOWED_ACTIONS[current.status]:
            raise WorkflowError(
                ErrorCode.INVALID_TRANSITION, f"An outreach request that is {current.status.value} cannot be {action.value}."
            )

        reason = (request.reason or "").strip() or None
        changes: dict = {}

        if action is OutreachAction.CANCELLED and (reason is None or len(reason) < 3):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A reason is required for this action.")

        if action is OutreachAction.EDITED:
            assert isinstance(request, EditOutreachRequest)

            if request.content == current.content:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "The edit contains no changes.")

            changes = {"content": request.content, "content_sha256": content_sha256(request.content)}
            reason = ("changed: wording" + (f"; {reason}" if reason else ""))[:MAX_REASON_CHARS]

        if action in (OutreachAction.EDITED, OutreachAction.AUTHORIZED):
            await self._require_consent(ctx, current.patient_ref, current.channel)

        if action is OutreachAction.AUTHORIZED:
            await self._require_item_unchanged(ctx, current)

        now = self._clock(current)
        new_status = resulting_status(action, current.status)
        event = OutreachEvent(
            event_id=event_id,
            action=action,
            actor=Author(kind="clinician", ref=ctx.doctor_ref),
            at=now,
            from_status=current.status,
            to_status=new_status,
            reason=reason,
        )
        data = {name: getattr(current, name) for name in OutreachRequest.model_fields}
        data.update(changes)
        data.update(status=new_status, events=[*current.events, event], updated_at=max(now, current.updated_at))

        if action is OutreachAction.AUTHORIZED:
            data.update(authorized_by_ref=ctx.doctor_ref, authorized_at=now, authorized_content_sha256=current.content_sha256)

        updated = OutreachRequest.model_validate(data)

        try:
            await self._repository.replace(updated, expected_revision=current.revision)
        except WorkflowError as exc:
            if exc.code is not ErrorCode.VERSION_CONFLICT:
                raise

            # the same request arriving twice at once: the first one won, and this is a repeat of it
            latest = await self._repository.get(ctx.tenant_id, current.outreach_id)
            replay = None if latest is None else self._replayed(latest, event_id, action)

            if replay is None:
                raise

            return replay

        return updated

    # --- send --------------------------------------------------------------------------------------------------------------

    async def dispatch(
        self, ctx: ReviewerContext, outreach_id: str, request: OutreachDecisionRequest, *, idempotency_key: str
    ) -> OutreachRequest:
        """Send an authorized request through the gateway of its channel. The only call that can reach a patient."""

        self._authorize(ctx, PERM_OUTREACH_AUTHORIZE)

        key = self._check_key(idempotency_key)
        current = await self._load(ctx, outreach_id)
        sent_event_id = decision_event_id(ctx.tenant_id, current.outreach_id, ctx.doctor_ref, key)
        replay = self._replayed(current, sent_event_id, OutreachAction.SENT)

        if replay is not None:
            return replay

        if request.base_revision != current.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The outreach request has changed. Reload it and try again.")

        if OutreachAction.SENT not in ALLOWED_ACTIONS[current.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"An outreach request that is {current.status.value} cannot be sent.")

        await self._require_item_unchanged(ctx, current)
        await self._require_consent(ctx, current.patient_ref, current.channel)  # asked again: consent can be withdrawn after authorization

        if current.authorized_content_sha256 != content_sha256(current.content):
            raise ClinicalNotesError(ErrorCode.INTERNAL_ERROR, "The outreach wording does not match what was authorized.")

        gateway = self._gateways.for_channel(current.channel)

        if gateway is None:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, "No gateway is configured for this channel. Nothing was sent.")

        dispatch = OutreachDispatch(
            outreach_id=current.outreach_id,
            idempotency_key=current.outreach_id,
            tenant_id=current.tenant_id,
            patient_ref=current.patient_ref,
            doctor_ref=current.authorized_by_ref or current.doctor_ref,
            channel=current.channel,
            language=current.language.value,
            content=current.content,
            item_kind=current.item_kind,
            priority=current.priority,
            timeframe_days=current.timeframe_days,
            due_on=current.due_on,
        )

        try:
            receipt = await asyncio.wait_for(gateway.send(dispatch), timeout=self._gateway_timeout)
        except GatewayRejected as exc:
            code = exc.code if isinstance(exc.code, str) and _CODE.match(exc.code) else "rejected"
            await self._record_failure(ctx, current, key, code)

            raise WorkflowError(ErrorCode.INTEGRATION_FAILED, "The gateway refused this request. Nothing was sent.") from None
        except Exception:
            await self._record_failure(ctx, current, key, "unknown_outcome")

            raise WorkflowError(
                ErrorCode.INTEGRATION_FAILED, "The result of sending is not known. It is safe to try again with the same request."
            ) from None

        reference = getattr(receipt, "reference", None)

        if not isinstance(reference, str) or not _REFERENCE.match(reference):
            # the gateway took the request but answered with something that cannot be stored: it WAS sent, so it must not look unsent
            reference = "unreadable:" + _digest("receipt", repr(reference))

        return await self._record_sent(ctx, current, sent_event_id, reference)

    async def _record_sent(self, ctx: ReviewerContext, current: OutreachRequest, event_id: str, reference: str) -> OutreachRequest:
        """Store the receipt. If the request moved on in the meantime, look again: it may already be recorded as sent."""

        for _ in range(RECORD_ATTEMPTS):
            now = self._clock(current)
            event = OutreachEvent(
                event_id=event_id,
                action=OutreachAction.SENT,
                actor=Author(kind="clinician", ref=ctx.doctor_ref),
                at=now,
                from_status=OutreachStatus.AUTHORIZED,
                to_status=OutreachStatus.SENT,
                reference=reference,
            )
            data = {name: getattr(current, name) for name in OutreachRequest.model_fields}
            data.update(
                status=OutreachStatus.SENT, events=[*current.events, event], updated_at=max(now, current.updated_at),
                sent_at=now, gateway_reference=reference,
            )
            updated = OutreachRequest.model_validate(data)

            try:
                await self._repository.replace(updated, expected_revision=current.revision)

                return updated
            except WorkflowError as exc:
                if exc.code is not ErrorCode.VERSION_CONFLICT:
                    raise

            latest = await self._repository.get(ctx.tenant_id, current.outreach_id)

            if latest is None:
                raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

            if latest.status is OutreachStatus.SENT:
                return latest  # recorded by the same request arriving twice at once (the gateway delivered it once)

            if latest.status is not OutreachStatus.AUTHORIZED:
                raise WorkflowError(
                    ErrorCode.INVALID_TRANSITION, "The outreach request was cancelled while it was being sent. The gateway accepted it."
                )

            current = latest  # a failed attempt was recorded in between: record the success on top of it

        raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The outreach request keeps changing. Reload it and check whether it was sent.")

    async def _record_failure(self, ctx: ReviewerContext, current: OutreachRequest, key: str, code: str) -> None:
        """Record a failed attempt. Best effort: the caller is about to report the failure either way, and a failure to record it must
        not hide it."""

        now = self._clock(current)

        try:
            event = OutreachEvent(
                event_id=attempt_event_id(ctx.tenant_id, current.outreach_id, ctx.doctor_ref, key, current.revision),
                action=OutreachAction.DISPATCH_FAILED,
                actor=Author(kind="clinician", ref=ctx.doctor_ref),
                at=now,
                from_status=OutreachStatus.AUTHORIZED,
                to_status=OutreachStatus.AUTHORIZED,
                reference=code,
            )
            data = {name: getattr(current, name) for name in OutreachRequest.model_fields}
            data.update(events=[*current.events, event], updated_at=max(now, current.updated_at))
            await self._repository.replace(OutreachRequest.model_validate(data), expected_revision=current.revision)
        except Exception:
            return

    @staticmethod
    def _replayed(request: OutreachRequest, event_id: str, action: OutreachAction) -> OutreachRequest | None:
        """The request as it is, when this exact request was already carried out; ``IDEMPOTENCY_CONFLICT`` when the key was used for
        something else."""

        for event in request.events:
            if event.event_id == event_id:
                if event.action is not action:
                    raise WorkflowError(ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different action.")

                return request

        return None
