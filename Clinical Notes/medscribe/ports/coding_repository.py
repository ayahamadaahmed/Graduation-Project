"""Storage interface for coding suggestions.

The real implementation is the SQL store over the ``cod`` tables. The service only needs these operations, so it works with any store that
offers them. Like the note, follow-up, referral, care plan and patient-instructions stores:

* lists are looked up by ``(tenant_id, set_id)``, so one tenant never reads another tenant's;
* ``replace`` is a compare-and-set on the revision (the number of events): a stale revision raises ``WorkflowError(VERSION_CONFLICT)`` and
  changes nothing;
* ``add`` refuses a second list that is live (draft or confirmed) for the same note: a note has at most one;
* history is only appended: a replacement is the stored list plus exactly one new event, with the fields that cannot change (patient, note,
  doctor, encounter, reference version, creation time) untouched, and with the entries untouched once the list has left ``draft``.
  ``check_replacement`` states that rule once, for every store.
"""

from __future__ import annotations

from typing import Protocol

from medscribe.domain.coding import CONTENT_FIELDS, CodingStatus, CodingSuggestions
from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError

MAX_LIST = 200

_IMMUTABLE = (
    "set_id", "tenant_id", "patient_ref", "note_id", "note_version", "doctor_ref", "encounter_ref", "reference_version_id", "reference_system",
    "reference_edition", "created_at",
)


def check_replacement(stored: CodingSuggestions, new: CodingSuggestions, *, expected_revision: int) -> None:
    """Raise ``INVALID_INPUT`` unless ``new`` is ``stored`` plus exactly one more event (the caller has already checked that ``stored`` is at
    ``expected_revision``), and unless the entries are unchanged whenever ``stored`` is no longer a draft."""

    if (
        new.revision != expected_revision + 1
        or new.events[:expected_revision] != stored.events
        or any(getattr(new, name) != getattr(stored, name) for name in _IMMUTABLE)
        or new.updated_at < stored.updated_at
        or (stored.status is not CodingStatus.DRAFT and any(getattr(new, name) != getattr(stored, name) for name in CONTENT_FIELDS))
    ):
        raise WorkflowError(ErrorCode.INVALID_INPUT, "The new state does not extend the stored coding suggestions.")


class CodingRepository(Protocol):

    async def get(self, tenant_id: str, set_id: str) -> CodingSuggestions | None:
        ...

    async def add(self, suggestions: CodingSuggestions) -> None:
        """Store a new list (with exactly one event). An id that already exists raises ``INVALID_INPUT``; a second live list for the note
        raises ``VERSION_CONFLICT``; either way nothing changes."""
        ...

    async def replace(self, suggestions: CodingSuggestions, *, expected_revision: int) -> None:
        ...

    async def list_for_note(self, tenant_id: str, note_id: str) -> list[CodingSuggestions]:
        """Every list of the note, oldest first (by creation time, then id)."""
        ...

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: CodingStatus | None = None, limit: int = 100
    ) -> list[CodingSuggestions]:
        """The doctor's lists, newest first, at most ``limit`` (1..MAX_LIST), optionally only one status."""
        ...
