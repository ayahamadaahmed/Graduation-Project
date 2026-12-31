"""In-memory voice-session store for tests, demos and the MVP.

Not a production store: nothing is persisted. All methods are ``async`` but contain no ``await``, so each one runs to completion without
another task interleaving, which makes every compare-and-set atomic under asyncio.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.voice import VoiceSession, VoiceStatus
from medscribe.ports.voice_repository import MAX_LIST, check_replacement

_CONFLICT = "The voice session was changed by someone else. Reload it and try again."


class InMemoryVoiceRepository:

    def __init__(self) -> None:
        self._sessions: Dict[Tuple[str, str], VoiceSession] = {}

    def __len__(self) -> int:
        return len(self._sessions)

    def _event_ids(self, tenant_id: str) -> set:
        return {e.event_id for (tenant, _), s in self._sessions.items() if tenant == tenant_id for e in s.events}

    async def get(self, tenant_id: str, session_id: str) -> VoiceSession | None:
        return self._sessions.get((tenant_id, session_id))

    async def add(self, session: VoiceSession) -> None:
        key = (session.tenant_id, session.session_id)

        if key in self._sessions:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A voice session with this id already exists.")

        if session.revision != 1 or session.segments or session.speakers:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A new voice session has exactly one event and no transcript.")

        if self._event_ids(session.tenant_id) & {e.event_id for e in session.events}:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._sessions[key] = session

    async def replace(self, session: VoiceSession, *, expected_revision: int) -> None:
        stored = self._sessions.get((session.tenant_id, session.session_id))

        if stored is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, "Voice session not found.")

        if stored.revision != expected_revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        check_replacement(stored, session, expected_revision=expected_revision)

        if session.events[-1].event_id in self._event_ids(session.tenant_id):
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

        self._sessions[(session.tenant_id, session.session_id)] = session

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: VoiceStatus | None = None, limit: int = 100
    ) -> List[VoiceSession]:
        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        found = [
            s for s in self._sessions.values()
            if s.tenant_id == tenant_id and s.doctor_ref == doctor_ref and (status is None or s.status is status)
        ]

        return sorted(found, key=lambda s: (s.created_at, s.session_id), reverse=True)[:limit]
