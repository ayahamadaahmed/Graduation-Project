"""Storage interface for doctor voice-reference profiles (the SQL store over ``voice.doctor_reference`` -- task 3d).

Follows ``ports/voice_repository.py`` in everything that matters:

* a profile is looked up by ``(tenant_id, doctor_ref)``, so one tenant never reads another tenant's profile, and one
  doctor never reads another doctor's;
* ``replace`` is a compare-and-set on the profile's revision (its number of events): a stale revision raises
  ``WorkflowError(VERSION_CONFLICT)`` and changes nothing;
* history is only appended: a replacement is the stored profile plus exactly one new event, with the fields that
  cannot change untouched. ``check_replacement`` states that rule once, for every store;
* ``purge`` is the one operation that is NOT an event: it removes the stored profile outright (the doctor's right to
  have their voice data erased, not merely revoked -- see ``domain/voice_reference.py``'s module docstring). There is
  nothing to compare-and-set against afterwards, because nothing is left.
"""

from __future__ import annotations

from typing import Optional, Protocol

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.voice_reference import DoctorVoiceProfile

_IMMUTABLE = ("tenant_id", "doctor_ref", "created_at")


def check_replacement(stored: DoctorVoiceProfile, new: DoctorVoiceProfile, *, expected_revision: int) -> None:
    """Raise ``INVALID_INPUT`` unless ``new`` is ``stored`` plus exactly one more event (the caller has already
    checked that ``stored`` is at ``expected_revision``), and nothing immutable moved."""

    ok = (
        new.revision == expected_revision + 1
        and new.events[:expected_revision] == stored.events
        and all(getattr(new, name) == getattr(stored, name) for name in _IMMUTABLE)
        and new.updated_at >= stored.updated_at
    )

    if not ok:
        raise WorkflowError(ErrorCode.INVALID_INPUT, "The new state does not extend the stored voice reference profile.")


class VoiceReferenceRepository(Protocol):

    async def get(self, tenant_id: str, doctor_ref: str) -> Optional[DoctorVoiceProfile]:
        ...

    async def add(self, profile: DoctorVoiceProfile) -> None:
        """Store a brand-new profile (exactly one event, 'enrolled') in ONE transaction. A profile that already
        exists for this (tenant_id, doctor_ref) raises ``INVALID_INPUT`` and changes nothing."""
        ...

    async def replace(self, profile: DoctorVoiceProfile, *, expected_revision: int) -> None:
        ...

    async def purge(self, tenant_id: str, doctor_ref: str) -> bool:
        """Permanently remove the stored profile, if one exists. Returns whether anything was removed. This is NOT
        an event on the aggregate -- after it, there is no aggregate left to carry one."""
        ...
