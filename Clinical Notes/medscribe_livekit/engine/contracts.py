"""The Phase 0 contracts (design section 7). Plain frozen dataclasses: no I/O, no clock, no text in any repr."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional, Union

Role = Literal["doctor", "patient"]
Channel = Literal["livekit", "zoom", "teams", "file"]


@dataclass(frozen=True)
class JoinGrant:
    grant_id: str                 # opaque; the room identity; never parsed
    appointment_ref: str
    role: Role
    medmind_ref: str              # doctors.id or patients.id (synthetic in Phase 0)
    assurance: Literal["staff_session", "patient_phone_session", "patient_account_session"]   # how MedMind verified the person (M2: the real MedMind contracts)
    expires_at: datetime


@dataclass(frozen=True)
class SourceRef:
    channel: Channel
    external_identity: str        # LiveKit: the grant id
    track_ref: str


# --- the track -> participant mapping: always an explicit answer (revision 2) ---
@dataclass(frozen=True)
class ResolvedOwner:
    participant_seq: int
    track_seq: int
    role: Role
    medmind_ref: str = field(repr=False)


UnresolvedReason = Literal["no_grant", "grant_expired", "grant_revoked", "unknown_identity", "second_device"]


@dataclass(frozen=True)
class UnresolvedSource:
    source: SourceRef
    reason: UnresolvedReason


TrackOwnership = Union[ResolvedOwner, UnresolvedSource]


# --- attribution ---
@dataclass(frozen=True)
class LeakageMatch:
    """The strongest overlapping speech on another track, compared with this utterance's audio."""

    correlation: float            # 0..1
    lag_ms: int                   # absolute offset of the best match
    level_gap_db: float           # how much quieter this utterance is than the other track's speech (positive = quieter)


@dataclass(frozen=True)
class UtteranceCandidate:
    utterance_seq: int
    epoch: int                    # the consent epoch its first frame was accepted in
    source: TrackOwnership
    start_ms: int
    end_ms: int
    voiced_ms: int                # voiced audio inside the utterance
    text: str = field(repr=False)  # PHI; never used to decide the speaker
    evidence: Optional[object] = None    # medscribe.domain.voice.VoiceEvidence, measured against this track's own profile and the other's
    leakage: Optional[LeakageMatch] = None
    overlap: bool = False
    second_device: bool = False


ReasonCode = Literal["unresolved_source", "overlap_ambiguous", "insufficient_audio", "voice_mismatch"]
Status = Literal["attributed", "unknown"]


@dataclass(frozen=True)
class Attribution:
    utterance_seq: int
    status: Status                        # there is no "verified" status
    participant_seq: Optional[int]        # set only when attributed
    role: Optional[Role]                  # set only when attributed
    source_participant_seq: Optional[int]  # the track it came from, kept even when unknown
    source_track_seq: Optional[int]
    method: Optional[Literal["track_voice_checked", "track_owner", "doctor_review"]]
    provisional_score: Optional[float]    # a ranking value, never a probability of identity
    reason: Optional[ReasonCode]          # set only when unknown
    evidence_codes: tuple[str, ...]
    engine_version: str

    def __post_init__(self) -> None:
        attributed = self.status == "attributed"
        if attributed != (self.participant_seq is not None) or attributed != (self.role is not None):
            raise ValueError("only an attributed utterance names a participant and a role")
        if attributed == (self.reason is not None):
            raise ValueError("a reason is set exactly when the status is unknown")
        if self.status not in ("attributed", "unknown"):
            raise ValueError("status is attributed or unknown")


@dataclass(frozen=True)
class Dropped:
    """A conclusive leakage copy: not an utterance at all."""

    utterance_seq: int
    evidence_codes: tuple[str, ...]


# --- consent (section 4) ---
ConsentState = Literal["not_authorized", "capturing", "stopped"]


@dataclass(frozen=True)
class ConsentSnapshot:
    state: ConsentState
    epoch: int
    watermark_ms: int             # W
    capture_from_ms: Optional[int]  # start of the current epoch's capture (T_c)
    cut_ms: Optional[int]         # T_cut of the withdrawal that stopped the current state; None while capturing
    reason: Optional[str]


# --- join refusals (M2) ---
JoinRefusalCode = Literal[
    "CALLER_INVALID", "SESSION_NOT_OPEN", "APPOINTMENT_NOT_FOUND", "APPOINTMENT_NOT_CONFIRMED", "NOT_ONLINE", "OUTSIDE_WINDOW",
    "NOT_A_PARTICIPANT",
]


class JoinRefused(Exception):
    """Refusal with a code only: no names, ids or reasons that would tell an outsider whether an appointment exists."""

    def __init__(self, code: JoinRefusalCode) -> None:
        super().__init__(code)
        self.code = code
