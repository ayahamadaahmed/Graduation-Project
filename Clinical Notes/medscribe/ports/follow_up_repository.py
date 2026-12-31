"""Storage interface for follow-up items.

The real implementation is the SQL store over the ``fu`` tables. The service only needs these
operations, so it works with any store that offers them. Like the note store:

* items are looked up by ``(tenant_id, item_id)``, so one tenant never reads another tenant's item;
* ``replace`` is a compare-and-set on the item's revision (its number of events): a stale revision raises
  ``WorkflowError(VERSION_CONFLICT)`` and changes nothing;
* history is only appended: a replacement is the stored item plus exactly one new event, with the fields that cannot
  change (kind, source, evidence, patient, note, doctor, creation time) untouched. ``check_replacement`` states that
  rule once, for every store.
"""

from __future__ import annotations

from typing import Protocol, Sequence

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.follow_up import FollowUpItem, FollowUpStatus

MAX_LIST = 200

_IMMUTABLE = ("item_id", "tenant_id", "patient_ref", "note_id", "doctor_ref", "kind", "source", "evidence", "created_at")


def check_replacement(stored: FollowUpItem, new: FollowUpItem, *, expected_revision: int) -> None:
    """Raise ``INVALID_INPUT`` unless ``new`` is ``stored`` plus exactly one more event (the caller has already
    checked that ``stored`` is at ``expected_revision``)."""

    if (
        new.revision != expected_revision + 1
        or new.events[:expected_revision] != stored.events
        or any(getattr(new, name) != getattr(stored, name) for name in _IMMUTABLE)
        or new.updated_at < stored.updated_at
    ):
        raise WorkflowError(ErrorCode.INVALID_INPUT, "The new state does not extend the stored follow-up item.")


class FollowUpRepository(Protocol):

    async def get(self, tenant_id: str, item_id: str) -> FollowUpItem | None:
        ...

    async def add_all(self, items: Sequence[FollowUpItem]) -> None:
        """Store new items (each with exactly one event) in ONE transaction: all or none. An item or event id that
        already exists raises ``INVALID_INPUT`` or ``VERSION_CONFLICT`` and changes nothing."""
        ...

    async def replace(self, item: FollowUpItem, *, expected_revision: int) -> None:
        ...

    async def list_for_note(self, tenant_id: str, note_id: str) -> list[FollowUpItem]:
        """Every item of the note, oldest first (by creation time, then id)."""
        ...

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: FollowUpStatus | None = None, limit: int = 100
    ) -> list[FollowUpItem]:
        """The doctor's items, newest first, at most ``limit`` (1..MAX_LIST), optionally only one status."""
        ...
