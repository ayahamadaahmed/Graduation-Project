"""In-memory coding-suggestions store for tests, demos and the MVP.

Not a production store: nothing is persisted. All methods are ``async`` but contain no ``await``, so each one runs to completion without
another task interleaving, which makes every compare-and-set atomic under asyncio.
"""

from __future__ import annotations

from medscribe.domain.coding import LIVE_STATUSES, CodingStatus, CodingSuggestions
from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.ports.coding_repository import MAX_LIST, check_replacement

_CONFLICT = "The coding suggestions were changed by someone else. Reload them and try again."


class InMemoryCodingRepository:

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], CodingSuggestions] = {}

    def __len__(self) -> int:
        return len(self._items)

    async def get(self, tenant_id: str, set_id: str) -> CodingSuggestions | None:
        return self._items.get((tenant_id, set_id))

    async def add(self, suggestions: CodingSuggestions) -> None:
        if (suggestions.tenant_id, suggestions.set_id) in self._items:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "Coding suggestions with this id already exist.")

        if suggestions.revision != 1:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "New coding suggestions have exactly one event.")

        taken = {(o.tenant_id, e.event_id) for o in self._items.values() for e in o.events}

        if (suggestions.tenant_id, suggestions.events[0].event_id) in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        if suggestions.status in LIVE_STATUSES and any(
            o.tenant_id == suggestions.tenant_id and o.note_id == suggestions.note_id and o.status in LIVE_STATUSES
            for o in self._items.values()
        ):
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(suggestions.tenant_id, suggestions.set_id)] = suggestions

    async def replace(self, suggestions: CodingSuggestions, *, expected_revision: int) -> None:
        stored = self._items.get((suggestions.tenant_id, suggestions.set_id))

        if stored is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Coding suggestions not found.")

        if stored.revision != expected_revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        check_replacement(stored, suggestions, expected_revision=expected_revision)

        taken = {e.event_id for other in self._items.values() if other.tenant_id == suggestions.tenant_id for e in other.events}

        if suggestions.events[-1].event_id in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(suggestions.tenant_id, suggestions.set_id)] = suggestions

    async def list_for_note(self, tenant_id: str, note_id: str) -> list[CodingSuggestions]:
        found = [s for s in self._items.values() if s.tenant_id == tenant_id and s.note_id == note_id]

        return sorted(found, key=lambda s: (s.created_at, s.set_id))

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: CodingStatus | None = None, limit: int = 100
    ) -> list[CodingSuggestions]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [
            s for s in self._items.values()
            if s.tenant_id == tenant_id and s.doctor_ref == doctor_ref and (status is None or s.status is status)
        ]

        return sorted(found, key=lambda s: (s.created_at, s.set_id), reverse=True)[:limit]
