"""In-memory outreach store for tests, demos and the MVP.

Not a production store: nothing is persisted. All methods are ``async`` but contain no ``await``, so each one runs to completion without
another task interleaving, which makes every compare-and-set atomic under asyncio.
"""

from __future__ import annotations

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.outreach import OutreachRequest, OutreachStatus
from medscribe.ports.outreach_repository import MAX_LIST, check_replacement

_CONFLICT = "The outreach request was changed by someone else. Reload it and try again."


class InMemoryOutreachRepository:

    def __init__(self) -> None:
        self._requests: dict[tuple[str, str], OutreachRequest] = {}

    def __len__(self) -> int:
        return len(self._requests)

    async def get(self, tenant_id: str, outreach_id: str) -> OutreachRequest | None:
        return self._requests.get((tenant_id, outreach_id))

    async def add(self, request: OutreachRequest) -> None:
        key = (request.tenant_id, request.outreach_id)

        if key in self._requests:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An outreach request with this id already exists.")

        if request.revision != 1:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A new outreach request has exactly one event.")

        if self._event_ids(request.tenant_id) & {e.event_id for e in request.events}:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._requests[key] = request

    async def replace(self, request: OutreachRequest, *, expected_revision: int) -> None:
        stored = self._requests.get((request.tenant_id, request.outreach_id))

        if stored is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Outreach request not found.")

        if stored.revision != expected_revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        check_replacement(stored, request, expected_revision=expected_revision)

        if request.events[-1].event_id in self._event_ids(request.tenant_id):
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._requests[(request.tenant_id, request.outreach_id)] = request

    async def list_for_item(self, tenant_id: str, item_id: str) -> list[OutreachRequest]:
        found = [r for r in self._requests.values() if r.tenant_id == tenant_id and r.item_id == item_id]

        return sorted(found, key=lambda r: (r.created_at, r.outreach_id))

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: OutreachStatus | None = None, limit: int = 100
    ) -> list[OutreachRequest]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [
            r for r in self._requests.values()
            if r.tenant_id == tenant_id and r.doctor_ref == doctor_ref and (status is None or r.status is status)
        ]

        return sorted(found, key=lambda r: (r.created_at, r.outreach_id), reverse=True)[:limit]

    def _event_ids(self, tenant_id: str) -> set[str]:
        return {e.event_id for r in self._requests.values() if r.tenant_id == tenant_id for e in r.events}
