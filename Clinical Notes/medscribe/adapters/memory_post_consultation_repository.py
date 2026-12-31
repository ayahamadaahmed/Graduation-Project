"""In-memory post-consultation run store for tests, demos and the MVP.

Not a production store: nothing is persisted. All methods are ``async`` but contain no ``await``, so each one runs to completion without
another task interleaving, which makes every compare-and-set atomic under asyncio.
"""

from __future__ import annotations

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.post_consultation import PostConsultationRun, RunStatus
from medscribe.ports.post_consultation_repository import MAX_LIST, check_replacement

_CONFLICT = "The run was changed by someone else. Reload it and try again."


class InMemoryPostConsultationRepository:

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], PostConsultationRun] = {}

    def __len__(self) -> int:
        return len(self._items)

    async def get(self, tenant_id: str, run_id: str) -> PostConsultationRun | None:
        return self._items.get((tenant_id, run_id))

    async def add(self, run: PostConsultationRun) -> None:
        if (run.tenant_id, run.run_id) in self._items:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A run with this id already exists.")

        if run.revision != 1:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A new run has exactly one event.")

        taken = {(o.tenant_id, e.event_id) for o in self._items.values() for e in o.events}

        if (run.tenant_id, run.events[0].event_id) in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        if run.status is not RunStatus.CANCELLED and any(
            o.tenant_id == run.tenant_id and o.note_id == run.note_id and o.note_version == run.note_version and o.status is not RunStatus.CANCELLED
            for o in self._items.values()
        ):
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(run.tenant_id, run.run_id)] = run

    async def replace(self, run: PostConsultationRun, *, expected_revision: int) -> None:
        stored = self._items.get((run.tenant_id, run.run_id))

        if stored is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Run not found.")

        if stored.revision != expected_revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        check_replacement(stored, run, expected_revision=expected_revision)

        taken = {e.event_id for other in self._items.values() if other.tenant_id == run.tenant_id for e in other.events}

        if run.events[-1].event_id in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(run.tenant_id, run.run_id)] = run

    async def list_for_note(self, tenant_id: str, note_id: str) -> list[PostConsultationRun]:
        found = [r for r in self._items.values() if r.tenant_id == tenant_id and r.note_id == note_id]

        return sorted(found, key=lambda r: (r.created_at, r.run_id))

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: RunStatus | None = None, limit: int = 100
    ) -> list[PostConsultationRun]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [
            r for r in self._items.values()
            if r.tenant_id == tenant_id and r.doctor_ref == doctor_ref and (status is None or r.status is status)
        ]

        return sorted(found, key=lambda r: (r.created_at, r.run_id), reverse=True)[:limit]
