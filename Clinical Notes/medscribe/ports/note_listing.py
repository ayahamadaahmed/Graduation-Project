"""A read-only list of a doctor's notes (headers only), for the workspace.

The note store (``NoteRepository``) looks one note up by id; it cannot list. This is the one extra read the workspace needs, kept apart so a store that
cannot list does not have to change. It returns the few facts of ``NoteHeader`` and never note content.
"""

from __future__ import annotations

from typing import Protocol

from medscribe.domain.enums import NoteStatus
from medscribe.domain.workspace import NoteHeader

MAX_LIST = 200


class NoteListing(Protocol):

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: NoteStatus | None = None, include_superseded: bool = False, limit: int = 50
    ) -> list[NoteHeader]:
        """The doctor's notes, most recently changed first (then by id, newest first), at most ``limit`` (1..MAX_LIST), optionally one status.
        Notes replaced by a regeneration are left out unless ``include_superseded``."""
        ...


class ApprovedNotesOfPatient(Protocol):
    """The ids of a patient's APPROVED notes, most recently approved first (the patient's history before a new consultation). Separate
    from ``NoteListing`` so a store that cannot list by patient does not have to change. The caller checks that the doctor may see the
    patient first; in SQL Server the row-level rule (065_cn_security.sql) limits the rows to the doctor's tenant and patients anyway."""

    async def approved_note_ids(self, tenant_id: str, patient_ref: str, *, limit: int = 20) -> list[str]:
        ...
