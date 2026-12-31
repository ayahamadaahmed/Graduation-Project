"""Storage interface for patient instructions.

The real implementation is the SQL store over the ``pins`` tables. The service only needs these operations, so it works with any store that
offers them. Like the note, follow-up, referral and care plan stores:

* instructions are looked up by ``(tenant_id, instruction_id)``, so one tenant never reads another tenant's;
* ``replace`` is a compare-and-set on the revision (the number of events): a stale revision raises ``WorkflowError(VERSION_CONFLICT)`` and
  changes nothing;
* ``add`` refuses a second set that is live (draft or approved) for the same care plan and language: a care plan has at most one per language;
* history is only appended: a replacement is the stored set plus exactly one new event, with the fields that cannot change (patient, care plan,
  note, language, doctor, encounter, creation time) untouched, and with the lines untouched once the set has left ``draft``.
  ``check_replacement`` states that rule once, for every store.
"""

from __future__ import annotations

from typing import Protocol

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.patient_instructions import CONTENT_FIELDS, InstructionStatus, PatientInstructions

MAX_LIST = 200

_IMMUTABLE = (
    "instruction_id", "tenant_id", "patient_ref", "care_plan_id", "care_plan_revision", "note_id", "note_version", "language", "doctor_ref",
    "encounter_ref", "created_at",
)


def check_replacement(stored: PatientInstructions, new: PatientInstructions, *, expected_revision: int) -> None:
    """Raise ``INVALID_INPUT`` unless ``new`` is ``stored`` plus exactly one more event (the caller has already checked that ``stored`` is at
    ``expected_revision``), and unless the lines are unchanged whenever ``stored`` is no longer a draft."""

    if (
        new.revision != expected_revision + 1
        or new.events[:expected_revision] != stored.events
        or any(getattr(new, name) != getattr(stored, name) for name in _IMMUTABLE)
        or new.updated_at < stored.updated_at
        or (stored.status is not InstructionStatus.DRAFT and any(getattr(new, name) != getattr(stored, name) for name in CONTENT_FIELDS))
    ):
        raise WorkflowError(ErrorCode.INVALID_INPUT, "The new state does not extend the stored patient instructions.")


class PatientInstructionsRepository(Protocol):

    async def get(self, tenant_id: str, instruction_id: str) -> PatientInstructions | None:
        ...

    async def add(self, instructions: PatientInstructions) -> None:
        """Store a new set (with exactly one event). An id that already exists raises ``INVALID_INPUT``; a second live set for the care plan and
        language raises ``VERSION_CONFLICT``; either way nothing changes."""
        ...

    async def replace(self, instructions: PatientInstructions, *, expected_revision: int) -> None:
        ...

    async def list_for_care_plan(self, tenant_id: str, care_plan_id: str) -> list[PatientInstructions]:
        """Every set of the care plan, oldest first (by creation time, then id)."""
        ...

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: InstructionStatus | None = None, limit: int = 100
    ) -> list[PatientInstructions]:
        """The doctor's sets, newest first, at most ``limit`` (1..MAX_LIST), optionally only one status."""
        ...
