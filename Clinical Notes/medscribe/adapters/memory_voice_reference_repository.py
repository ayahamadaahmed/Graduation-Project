"""In-memory doctor voice-reference store for tests, demos and the MVP.

Not a production store: nothing is persisted. All methods are ``async`` but contain no ``await``, so each one runs to
completion without another task interleaving, which makes every compare-and-set atomic under asyncio -- the same
property ``memory_voice_repository.py`` relies on.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.voice_reference import DoctorVoiceProfile
from medscribe.ports.voice_reference import check_replacement

_CONFLICT = "The voice reference profile was changed by someone else. Reload it and try again."


class InMemoryVoiceReferenceRepository:

    def __init__(self) -> None:
        self._profiles: Dict[Tuple[str, str], DoctorVoiceProfile] = {}

    def __len__(self) -> int:
        return len(self._profiles)

    async def get(self, tenant_id: str, doctor_ref: str) -> Optional[DoctorVoiceProfile]:
        return self._profiles.get((tenant_id, doctor_ref))

    async def add(self, profile: DoctorVoiceProfile) -> None:
        key = (profile.tenant_id, profile.doctor_ref)

        if key in self._profiles:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A voice reference profile already exists for this doctor.")

        if profile.revision != 1:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A new voice reference profile has exactly one event.")

        self._profiles[key] = profile

    async def replace(self, profile: DoctorVoiceProfile, *, expected_revision: int) -> None:
        key = (profile.tenant_id, profile.doctor_ref)
        stored = self._profiles.get(key)

        if stored is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Voice reference profile not found.")

        if stored.revision != expected_revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        check_replacement(stored, profile, expected_revision=expected_revision)

        self._profiles[key] = profile

    async def purge(self, tenant_id: str, doctor_ref: str) -> bool:
        return self._profiles.pop((tenant_id, doctor_ref), None) is not None
