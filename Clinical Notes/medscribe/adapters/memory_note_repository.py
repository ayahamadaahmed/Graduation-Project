"""In-memory note store for tests, demos and the MVP.

Not a production store: nothing is persisted, and there is no size limit.
Production persistence, retention and encryption belong to the backend.

All methods are ``async`` but contain no ``await``, so each one runs to
completion without another task interleaving. That makes every compare-and-set
atomic under asyncio.
"""

from __future__ import annotations

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.ports.note_repository import NoteRecord


def _key(record: NoteRecord) -> tuple[str, str]:
    return (record.draft.tenant_id, record.draft.note_id)


class InMemoryNoteRepository:

    def __init__(self) -> None:
        self._records: dict[tuple[str, str], NoteRecord] = {}

    def __len__(self) -> int:
        return len(self._records)

    async def get(self, tenant_id: str, note_id: str) -> NoteRecord | None:
        return self._records.get((tenant_id, note_id))

    def records_of(self, tenant_id: str) -> list[NoteRecord]:
        """Every record of one tenant (for read-only listings; the order is not meaningful)."""

        return [r for (tenant, _), r in self._records.items() if tenant == tenant_id]

    async def add(self, record: NoteRecord) -> None:
        self._check_new(record)
        self._records[_key(record)] = record

    async def replace(self, record: NoteRecord, *, expected_revision: int) -> None:
        self._check_replace(record, expected_revision)
        self._records[_key(record)] = record

    async def replace_and_add(
        self,
        replaced: NoteRecord,
        *,
        expected_revision: int,
        added: NoteRecord,
    ) -> None:
        # Check everything first, then write: both writes or neither.
        self._check_replace(replaced, expected_revision)
        self._check_new(added)

        self._records[_key(replaced)] = replaced
        self._records[_key(added)] = added

    def _check_new(self, record: NoteRecord) -> None:
        if _key(record) in self._records:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A note with this id already exists.")

    def _check_replace(self, record: NoteRecord, expected_revision: int) -> None:
        current = self._records.get(_key(record))

        if current is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Note not found.")

        if current.revision != expected_revision:
            raise WorkflowError(
                ErrorCode.VERSION_CONFLICT,
                "The note was changed by someone else. Reload it and try again.",
            )