"""Storage interface for care plans.

The real implementation is the SQL store over the ``cp`` tables. The service only needs these operations, so it works with any store that
offers them. Like the note, follow-up and referral stores:

* plans are looked up by ``(tenant_id, care_plan_id)``, so one tenant never reads another tenant's plan;
* ``replace`` is a compare-and-set on the plan's revision (its number of events): a stale revision raises
  ``WorkflowError(VERSION_CONFLICT)`` and changes nothing;
* ``add`` refuses a second plan that is live (draft or approved) for the same note: a note has at most one;
* history is only appended: a replacement is the stored plan plus exactly one new event, with the fields that cannot change (patient, note,
  note version, doctor, encounter, context, creation time) untouched, and with the items untouched once the plan has left ``draft``.
  ``check_replacement`` states that rule once, for every store.
"""

from __future__ import annotations

from typing import Protocol

from medscribe.domain.care_plan import CONTENT_FIELDS, CarePlan, CarePlanStatus
from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError

MAX_LIST = 200

_IMMUTABLE = ("care_plan_id", "tenant_id", "patient_ref", "note_id", "note_version", "doctor_ref", "encounter_ref", "context", "created_at")


def check_replacement(stored: CarePlan, new: CarePlan, *, expected_revision: int) -> None:
    """Raise ``INVALID_INPUT`` unless ``new`` is ``stored`` plus exactly one more event (the caller has already checked that ``stored`` is at
    ``expected_revision``), and unless the items are unchanged whenever ``stored`` is no longer a draft."""

    if (
        new.revision != expected_revision + 1
        or new.events[:expected_revision] != stored.events
        or any(getattr(new, name) != getattr(stored, name) for name in _IMMUTABLE)
        or new.updated_at < stored.updated_at
        or (stored.status is not CarePlanStatus.DRAFT and any(getattr(new, name) != getattr(stored, name) for name in CONTENT_FIELDS))
    ):
        raise WorkflowError(ErrorCode.INVALID_INPUT, "The new state does not extend the stored care plan.")


class CarePlanRepository(Protocol):

    async def get(self, tenant_id: str, care_plan_id: str) -> CarePlan | None:
        ...

    async def add(self, plan: CarePlan) -> None:
        """Store a new plan (with exactly one event). An id that already exists raises ``INVALID_INPUT``; a second live plan for the note raises
        ``VERSION_CONFLICT``; either way nothing changes."""
        ...

    async def replace(self, plan: CarePlan, *, expected_revision: int) -> None:
        ...

    async def list_for_note(self, tenant_id: str, note_id: str) -> list[CarePlan]:
        """Every plan of the note, oldest first (by creation time, then id)."""
        ...

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: CarePlanStatus | None = None, limit: int = 100
    ) -> list[CarePlan]:
        """The doctor's plans, newest first, at most ``limit`` (1..MAX_LIST), optionally only one status."""
        ...
