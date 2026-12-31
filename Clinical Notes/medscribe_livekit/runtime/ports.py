"""The ports through which the Backend (SQL Server) drives the Clinical Notes LiveKit agent. Plain types and Protocols only."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, List, Optional, Protocol, Sequence

from medscribe_livekit.engine.consent_gate import ConsentCheck, ConsentUnavailable  # noqa: F401  (re-exported: the Backend's consent source raises this)
from medscribe_livekit.engine.contracts import JoinGrant  # noqa: F401  (re-exported)

AGENT_DISPLAY_NAME = "MedMind Clinical Notes AI"      # shown to everyone in the room: the AI participant is never anonymous
AGENT_IDENTITY_PREFIX = "in-"                          # the engine's own prefix for the notes intake


@dataclass(frozen=True)
class SessionBinding:
    """One OPEN, persisted consultation, as the Backend proved it when the doctor opened it. Identifiers only (no name, phone or text)."""

    session_ref: str                     # the transcript session reference (cs-...)
    room: str                            # the LiveKit room (created by the Backend)
    tenant_id: str                       # the PoC name of the tenant (providers.tenant_key)
    patient_ref: str
    appointment_ref: str
    timeline_origin: datetime            # consent times are milliseconds after this instant (timezone-aware)

    def __repr__(self) -> str:
        return "SessionBinding(<identifiers hidden>)"


@dataclass(frozen=True)
class TranscriptLine:
    """One committed utterance: only ever produced AFTER the consent gate confirmed consent for its whole duration."""

    utterance_seq: int
    start_ms: int
    end_ms: int
    epoch: int
    text: str = field(repr=False)
    status: str = "unknown"                 # attributed | unknown
    role: Optional[str] = None              # doctor | patient, only when attributed
    method: Optional[str] = None            # track_voice_checked | track_owner
    reason: Optional[str] = None            # why unknown
    evidence_codes: tuple = ()


@dataclass(frozen=True)
class CompletenessReport:
    potentially_incomplete: bool
    reasons: tuple = ()                      # short codes only
    gaps: int = 0
    stops: tuple = ()                        # (reason code, cut_ms) of every consent stop


class TranscriptSink(Protocol):
    """Where committed lines go (SQL Server, append-only). Called from a worker thread, never inside the consent gate's lock."""

    def append(self, binding: SessionBinding, lines: Sequence[TranscriptLine]) -> None: ...

    def completeness(self, binding: SessionBinding, report: CompletenessReport) -> None: ...


class SessionSource(Protocol):
    """The consultations that are open RIGHT NOW (status open, a confirmed online appointment). Read fresh on every call."""

    def open_sessions(self) -> List[SessionBinding]: ...


class RoomTokenIssuer(Protocol):
    def intake_token(self, room: str, identity: str) -> str: ...


ConsentSourceFactory = Callable[[SessionBinding], object]            # -> engine ConsentSource (check(session_ref) -> ConsentCheck)
GrantLookupFactory = Callable[[SessionBinding], Callable[[str], Optional[JoinGrant]]]
SttPortFactory = Callable[[], object]                                # -> medscribe SpeechToTextPort
