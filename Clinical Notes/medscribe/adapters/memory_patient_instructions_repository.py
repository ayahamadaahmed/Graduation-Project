"""In-memory patient instructions store for tests, demos and the MVP.

Not a production store: nothing is persisted. All methods are ``async`` but contain no ``await``, so each one runs to completion without
another task interleaving, which makes every compare-and-set atomic under asyncio.
"""

from __future__ import annotations

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.patient_instructions import LIVE_STATUSES, InstructionStatus, PatientInstructions
from medscribe.ports.patient_instructions_repository import MAX_LIST, check_replacement

_CONFLICT = "The patient instructions were changed by someone else. Reload them and try again."


class InMemoryPatientInstructionsRepository:

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], PatientInstructions] = {}

    def __len__(self) -> int:
        return len(self._items)

    async def get(self, tenant_id: str, instruction_id: str) -> PatientInstructions | None:
        return self._items.get((tenant_id, instruction_id))

    async def add(self, instructions: PatientInstructions) -> None:
        if (instructions.tenant_id, instructions.instruction_id) in self._items:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "Patient instructions with this id already exist.")

        if instructions.revision != 1:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "New patient instructions have exactly one event.")

        taken = {(o.tenant_id, e.event_id) for o in self._items.values() for e in o.events}

        if (instructions.tenant_id, instructions.events[0].event_id) in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        if instructions.status in LIVE_STATUSES and any(
            o.tenant_id == instructions.tenant_id and o.care_plan_id == instructions.care_plan_id and o.language is instructions.language
            and o.status in LIVE_STATUSES
            for o in self._items.values()
        ):
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(instructions.tenant_id, instructions.instruction_id)] = instructions

    async def replace(self, instructions: PatientInstructions, *, expected_revision: int) -> None:
        stored = self._items.get((instructions.tenant_id, instructions.instruction_id))

        if stored is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Patient instructions not found.")

        if stored.revision != expected_revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        check_replacement(stored, instructions, expected_revision=expected_revision)

        taken = {e.event_id for other in self._items.values() if other.tenant_id == instructions.tenant_id for e in other.events}

        if instructions.events[-1].event_id in taken:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._items[(instructions.tenant_id, instructions.instruction_id)] = instructions

    async def list_for_care_plan(self, tenant_id: str, care_plan_id: str) -> list[PatientInstructions]:
        found = [i for i in self._items.values() if i.tenant_id == tenant_id and i.care_plan_id == care_plan_id]

        return sorted(found, key=lambda i: (i.created_at, i.instruction_id))

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: InstructionStatus | None = None, limit: int = 100
    ) -> list[PatientInstructions]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [
            i for i in self._items.values()
            if i.tenant_id == tenant_id and i.doctor_ref == doctor_ref and (status is None or i.status is status)
        ]

        return sorted(found, key=lambda i: (i.created_at, i.instruction_id), reverse=True)[:limit]
