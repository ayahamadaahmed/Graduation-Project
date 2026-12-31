"""In-memory follow-up store and consent registry for tests, demos and the MVP.

Not a production store: nothing is persisted. All methods are ``async`` but contain no ``await``, so each one runs to
completion without another task interleaving, which makes every compare-and-set atomic under asyncio.
"""

from __future__ import annotations

from typing import Sequence

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.follow_up import FollowUpItem, FollowUpStatus
from medscribe.domain.review import ReviewerContext
from medscribe.ports.consent import ConsentPurpose
from medscribe.ports.follow_up_repository import MAX_LIST, check_replacement


_CONFLICT = "The follow-up item was changed by someone else. Reload it and try again."


class InMemoryFollowUpRepository:

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], FollowUpItem] = {}

    def __len__(self) -> int:
        return len(self._items)

    async def get(self, tenant_id: str, item_id: str) -> FollowUpItem | None:
        return self._items.get((tenant_id, item_id))

    async def add_all(self, items: Sequence[FollowUpItem]) -> None:
        # Check everything first, then write: all items or none.
        seen_items: set[tuple[str, str]] = set()
        seen_events: set[tuple[str, str]] = set()
        taken = {(o.tenant_id, e.event_id) for o in self._items.values() for e in o.events}

        for item in items:
            key = (item.tenant_id, item.item_id)

            if key in self._items or key in seen_items:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "A follow-up item with this id already exists.")

            if item.revision != 1:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "A new follow-up item has exactly one event.")

            events = {(item.tenant_id, e.event_id) for e in item.events}

            if events & taken or events & seen_events:
                raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

            seen_items.add(key)
            seen_events |= events

        for item in items:
            self._items[(item.tenant_id, item.item_id)] = item

    async def replace(self, item: FollowUpItem, *, expected_revision: int) -> None:
        stored = self._items.get((item.tenant_id, item.item_id))

        if stored is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Follow-up item not found.")

        if stored.revision != expected_revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        check_replacement(stored, item, expected_revision=expected_revision)

        taken = {e.event_id for other in self._items.values() if other.tenant_id == item.tenant_id for e in other.events}

        if item.events[-1].event_id in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(item.tenant_id, item.item_id)] = item

    async def list_for_note(self, tenant_id: str, note_id: str) -> list[FollowUpItem]:
        found = [i for i in self._items.values() if i.tenant_id == tenant_id and i.note_id == note_id]

        return sorted(found, key=lambda i: (i.created_at, i.item_id))

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: FollowUpStatus | None = None, limit: int = 100
    ) -> list[FollowUpItem]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [
            i for i in self._items.values()
            if i.tenant_id == tenant_id and i.doctor_ref == doctor_ref and (status is None or i.status is status)
        ]

        return sorted(found, key=lambda i: (i.created_at, i.item_id), reverse=True)[:limit]


class InMemoryConsentRegistry:
    """Consent granted per (tenant, patient, purpose). Nothing is granted until ``grant`` is called."""

    def __init__(self) -> None:
        self._granted: set[tuple[str, str, ConsentPurpose]] = set()

    def grant(self, tenant_id: str, patient_ref: str, purpose: ConsentPurpose = ConsentPurpose.FOLLOW_UP_PLANNING) -> None:
        self._granted.add((tenant_id, patient_ref, purpose))

    def revoke(self, tenant_id: str, patient_ref: str, purpose: ConsentPurpose = ConsentPurpose.FOLLOW_UP_PLANNING) -> None:
        self._granted.discard((tenant_id, patient_ref, purpose))

    async def is_granted(self, ctx: ReviewerContext, patient_ref: str, purpose: ConsentPurpose) -> bool:
        return (ctx.tenant_id, patient_ref, purpose) in self._granted
