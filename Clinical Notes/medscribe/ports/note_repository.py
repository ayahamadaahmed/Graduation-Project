"""Storage interface for note drafts.

The real implementation belongs to the backend (SQL Server). The review
service only needs these four operations, so it works with any store that
can offer them. Every mutation is a compare-and-set on the note's revision,
which is how concurrent edits are detected without locks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from medscribe.domain.consultation import ClinicalContext
from medscribe.domain.review import NoteDraft
from medscribe.ports.chart_context import ChartStamp


@dataclass(frozen=True)
class NoteRecord:
    """A stored draft plus what the service needs to keep working on it.

    ``clinical_context`` is the chart context the backend supplied when the
    note was generated. It is kept so edits and regeneration are checked
    against the same allergies. It is PHI: keep it out of logs.

    ``chart`` is set when that context includes a read of the patient's chart:
    the time of the read and a fingerprint of what it found (no chart text).
    """

    draft: NoteDraft
    clinical_context: ClinicalContext | None = field(default=None, repr=False)
    supersedes: str | None = None
    superseded_by: str | None = None
    chart: ChartStamp | None = None

    def __post_init__(self) -> None:
        if self.chart is not None and self.clinical_context is None:
            raise ValueError("a chart stamp needs the clinical context it belongs to")

    @property
    def revision(self) -> int:
        """Grows by one with every state change (each appends one review event)."""

        return len(self.draft.review_events)


class NoteRepository(Protocol):
    """Tenant-scoped storage.

    Implementations must:

    * look notes up by ``(tenant_id, note_id)`` so one tenant can never read
      another tenant's note;
    * raise ``WorkflowError(VERSION_CONFLICT)`` when the stored revision is not
      ``expected_revision`` and change nothing;
    * apply ``replace_and_add`` as one transaction: both writes or neither.
    """

    async def get(self, tenant_id: str, note_id: str) -> NoteRecord | None:
        ...

    async def add(self, record: NoteRecord) -> None:
        ...

    async def replace(self, record: NoteRecord, *, expected_revision: int) -> None:
        ...

    async def replace_and_add(
        self,
        replaced: NoteRecord,
        *,
        expected_revision: int,
        added: NoteRecord,
    ) -> None:
        ...