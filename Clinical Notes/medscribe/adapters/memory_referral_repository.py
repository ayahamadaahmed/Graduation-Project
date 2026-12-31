"""In-memory referral store and destination directory for tests, demos and the MVP.

Not a production store: nothing is persisted. All methods are ``async`` but contain no ``await``, so each one runs to completion without
another task interleaving, which makes every compare-and-set atomic under asyncio.
"""

from __future__ import annotations

from typing import Sequence

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.referral import Referral, ReferralStatus
from medscribe.domain.review import ReviewerContext
from medscribe.ports.referral_repository import MAX_LIST, check_replacement


_CONFLICT = "The referral was changed by someone else. Reload it and try again."


class InMemoryReferralRepository:

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], Referral] = {}

    def __len__(self) -> int:
        return len(self._items)

    async def get(self, tenant_id: str, referral_id: str) -> Referral | None:
        return self._items.get((tenant_id, referral_id))

    async def add_all(self, referrals: Sequence[Referral]) -> None:
        # Check everything first, then write: all referrals or none.
        seen_items: set[tuple[str, str]] = set()
        seen_events: set[tuple[str, str]] = set()
        taken = {(o.tenant_id, e.event_id) for o in self._items.values() for e in o.events}

        for item in referrals:
            key = (item.tenant_id, item.referral_id)

            if key in self._items or key in seen_items:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "A referral with this id already exists.")

            if item.revision != 1:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "A new referral has exactly one event.")

            events = {(item.tenant_id, e.event_id) for e in item.events}

            if events & taken or events & seen_events:
                raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

            seen_items.add(key)
            seen_events |= events

        for item in referrals:
            self._items[(item.tenant_id, item.referral_id)] = item

    async def replace(self, referral: Referral, *, expected_revision: int) -> None:
        stored = self._items.get((referral.tenant_id, referral.referral_id))

        if stored is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Referral not found.")

        if stored.revision != expected_revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        check_replacement(stored, referral, expected_revision=expected_revision)

        taken = {e.event_id for other in self._items.values() if other.tenant_id == referral.tenant_id for e in other.events}

        if referral.events[-1].event_id in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(referral.tenant_id, referral.referral_id)] = referral

    async def list_for_note(self, tenant_id: str, note_id: str) -> list[Referral]:
        found = [i for i in self._items.values() if i.tenant_id == tenant_id and i.note_id == note_id]

        return sorted(found, key=lambda i: (i.created_at, i.referral_id))

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: ReferralStatus | None = None, limit: int = 100
    ) -> list[Referral]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [
            i for i in self._items.values()
            if i.tenant_id == tenant_id and i.doctor_ref == doctor_ref and (status is None or i.status is status)
        ]

        return sorted(found, key=lambda i: (i.created_at, i.referral_id), reverse=True)[:limit]


class InMemoryReferralDestinations:
    """Providers that may be named as a destination, per tenant. Nothing is authorized until ``allow`` is called. ``fail`` makes the check
    itself raise, to test the fail-closed path."""

    def __init__(self) -> None:
        self._allowed: set[tuple[str, str]] = set()
        self.unavailable = False

    def allow(self, tenant_id: str, destination_ref: str) -> None:
        self._allowed.add((tenant_id, destination_ref))

    def revoke(self, tenant_id: str, destination_ref: str) -> None:
        self._allowed.discard((tenant_id, destination_ref))

    async def is_authorized(self, ctx: ReviewerContext, destination_ref: str) -> bool:
        if self.unavailable:
            raise RuntimeError("directory unavailable")

        return (ctx.tenant_id, destination_ref) in self._allowed
