"""In-memory care plan store for tests, demos and the MVP.

Not a production store: nothing is persisted. All methods are ``async`` but contain no ``await``, so each one runs to completion without
another task interleaving, which makes every compare-and-set atomic under asyncio.
"""

from __future__ import annotations

from medscribe.domain.care_plan import LIVE_STATUSES, CarePlan, CarePlanStatus
from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.ports.care_plan_repository import MAX_LIST, check_replacement

_CONFLICT = "The care plan was changed by someone else. Reload it and try again."


class InMemoryCarePlanRepository:

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], CarePlan] = {}

    def __len__(self) -> int:
        return len(self._items)

    async def get(self, tenant_id: str, care_plan_id: str) -> CarePlan | None:
        return self._items.get((tenant_id, care_plan_id))

    async def add(self, plan: CarePlan) -> None:
        if (plan.tenant_id, plan.care_plan_id) in self._items:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A care plan with this id already exists.")

        if plan.revision != 1:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A new care plan has exactly one event.")

        taken = {(o.tenant_id, e.event_id) for o in self._items.values() for e in o.events}

        if (plan.tenant_id, plan.events[0].event_id) in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        if plan.status in LIVE_STATUSES and any(
            o.tenant_id == plan.tenant_id and o.note_id == plan.note_id and o.status in LIVE_STATUSES for o in self._items.values()
        ):
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(plan.tenant_id, plan.care_plan_id)] = plan

    async def replace(self, plan: CarePlan, *, expected_revision: int) -> None:
        stored = self._items.get((plan.tenant_id, plan.care_plan_id))

        if stored is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Care plan not found.")

        if stored.revision != expected_revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        check_replacement(stored, plan, expected_revision=expected_revision)

        taken = {e.event_id for other in self._items.values() if other.tenant_id == plan.tenant_id for e in other.events}

        if plan.events[-1].event_id in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(plan.tenant_id, plan.care_plan_id)] = plan

    async def list_for_note(self, tenant_id: str, note_id: str) -> list[CarePlan]:
        found = [i for i in self._items.values() if i.tenant_id == tenant_id and i.note_id == note_id]

        return sorted(found, key=lambda i: (i.created_at, i.care_plan_id))

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: CarePlanStatus | None = None, limit: int = 100
    ) -> list[CarePlan]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [
            i for i in self._items.values()
            if i.tenant_id == tenant_id and i.doctor_ref == doctor_ref and (status is None or i.status is status)
        ]

        return sorted(found, key=lambda i: (i.created_at, i.care_plan_id), reverse=True)[:limit]
