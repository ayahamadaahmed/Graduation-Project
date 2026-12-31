"""A ``NoteListing`` over the in-memory note store (tests and the local demo)."""

from __future__ import annotations

from medscribe.adapters.memory_note_repository import InMemoryNoteRepository
from medscribe.domain.enums import ErrorCode, NoteStatus
from medscribe.domain.errors import WorkflowError
from medscribe.domain.workspace import NoteHeader, header_from_draft
from medscribe.ports.note_listing import MAX_LIST


class InMemoryNoteListing:

    def __init__(self, notes: InMemoryNoteRepository) -> None:
        self._notes = notes

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: NoteStatus | None = None, include_superseded: bool = False, limit: int = 50
    ) -> list[NoteHeader]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [
            r for r in self._notes.records_of(tenant_id)
            if r.draft.doctor_ref == doctor_ref
            and (status is None or r.draft.status is status)
            and (include_superseded or r.superseded_by is None)
        ]
        found.sort(key=lambda r: (r.draft.updated_at, r.draft.note_id), reverse=True)

        return [header_from_draft(r.draft, superseded=r.superseded_by is not None) for r in found[:limit]]

    async def approved_note_ids(self, tenant_id: str, patient_ref: str, *, limit: int = 20) -> list[str]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [r for r in self._notes.records_of(tenant_id)
                 if r.draft.patient_ref == patient_ref and r.draft.status is NoteStatus.APPROVED and r.draft.approval is not None]
        found.sort(key=lambda r: (r.draft.approval.approved_at, r.draft.note_id), reverse=True)

        return [r.draft.note_id for r in found[:limit]]
