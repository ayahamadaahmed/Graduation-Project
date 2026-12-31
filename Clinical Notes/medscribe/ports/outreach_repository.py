"""Storage interface for outreach requests (the SQL store over ``fu.outreach_request`` and ``fu.outreach_event``).

It follows the follow-up store in everything that matters:

* requests are looked up by ``(tenant_id, outreach_id)``, so one tenant never reads another tenant's request;
* ``replace`` is a compare-and-set on the request's revision (its number of events): a stale revision raises
  ``WorkflowError(VERSION_CONFLICT)`` and changes nothing;
* history is only appended: a replacement is the stored request plus exactly one new event, with the fields that cannot change
  (patient, follow-up item, doctor, channel, language, the follow-up values copied at preparation, creation time) untouched.
  ``check_replacement`` states that rule once, for every store. The wording changes only while the request is a draft, and the
  authorization, the receipt and the status change only with the event that makes them.
"""

from __future__ import annotations

from typing import Protocol

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.outreach import OutreachAction, OutreachRequest, OutreachStatus

MAX_LIST = 200

_IMMUTABLE = (
    "outreach_id", "tenant_id", "patient_ref", "item_id", "doctor_ref", "channel", "language", "item_kind", "item_revision", "priority",
    "timeframe_days", "due_on", "created_at",
)


def check_replacement(stored: OutreachRequest, new: OutreachRequest, *, expected_revision: int) -> None:
    """Raise ``INVALID_INPUT`` unless ``new`` is ``stored`` plus exactly one more event (the caller has already checked that ``stored``
    is at ``expected_revision``)."""

    ok = (
        new.revision == expected_revision + 1
        and new.events[:expected_revision] == stored.events
        and all(getattr(new, name) == getattr(stored, name) for name in _IMMUTABLE)
        and new.updated_at >= stored.updated_at
    )

    if ok:
        last = new.events[-1].action

        # the wording changes only with an edit; the authorization only with 'authorized'; the receipt only with 'sent'
        if (new.content != stored.content) != (last is OutreachAction.EDITED):
            ok = False
        elif (new.authorized_by_ref, new.authorized_at, new.authorized_content_sha256) != (
            stored.authorized_by_ref, stored.authorized_at, stored.authorized_content_sha256
        ) and last is not OutreachAction.AUTHORIZED:
            ok = False
        elif (new.sent_at, new.gateway_reference) != (stored.sent_at, stored.gateway_reference) and last is not OutreachAction.SENT:
            ok = False

    if not ok:
        raise WorkflowError(ErrorCode.INVALID_INPUT, "The new state does not extend the stored outreach request.")


class OutreachRepository(Protocol):

    async def get(self, tenant_id: str, outreach_id: str) -> OutreachRequest | None:
        ...

    async def add(self, request: OutreachRequest) -> None:
        """Store a new request (with exactly one event) in ONE transaction. An id or event id that already exists raises
        ``INVALID_INPUT`` or ``VERSION_CONFLICT`` and changes nothing."""
        ...

    async def replace(self, request: OutreachRequest, *, expected_revision: int) -> None:
        ...

    async def list_for_item(self, tenant_id: str, item_id: str) -> list[OutreachRequest]:
        """Every request of the follow-up item, oldest first (by creation time, then id)."""
        ...

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: OutreachStatus | None = None, limit: int = 100
    ) -> list[OutreachRequest]:
        """The doctor's requests, newest first, at most ``limit`` (1..MAX_LIST), optionally only one status."""
        ...
