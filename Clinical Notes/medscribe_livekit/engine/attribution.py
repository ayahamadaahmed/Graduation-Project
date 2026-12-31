"""TrackAttributionEngine: the 7-step decision procedure of design section 5. Pure, deterministic, no I/O, and it never reads the text.

Steps, in order; the first that decides wins:
  1. source unresolved                         -> unknown (unresolved_source)
  2. a second live track for the same grant    -> unknown (unresolved_source)
  3. a conclusive leakage copy                 -> Dropped
  4. possible leakage that is not conclusive   -> unknown (overlap_ambiguous)
  5. too little audio for the voice checks     -> unknown (insufficient_audio)
  6. another voice / the other person's voice  -> unknown (voice_mismatch)
  7. otherwise                                 -> attributed to the track owner, method track_voice_checked

No score is identity: ``provisional_score`` only ranks how consistent the audio is with the track's own reliable turns. The component's
NOTE_MIN_CONFIDENCE is not read here at all; it governs only what the existing note pipeline cites.

Reused from the Clinical Notes component, unchanged and read-only: the ``VoiceEvidence`` type, the public ``two_voices`` rule, and its measured
floors (WEAK_SIMILARITY, CONFLICT_MARGIN, EDGE_MIN_SEGMENT_MS). Every other number below is a provisional Phase 0 setting.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple, Union

from .contracts import Attribution, Dropped, LeakageMatch, ResolvedOwner, UnresolvedSource, UtteranceCandidate


from medscribe.core import speaker_resolution as _sr  # noqa: E402  (read-only reuse)
from medscribe.domain.enums import Language  # noqa: E402
from medscribe.domain.voice import Provenance, VoiceEvidence, VoiceSegment  # noqa: E402
from medscribe.ports.diarization import EDGE_MIN_SEGMENT_MS  # noqa: E402

ENGINE_VERSION = "poc-track-1"


@dataclass(frozen=True)
class Settings:
    """Provisional Phase 0 settings (design section 5). To be measured, never treated as validated."""

    min_voiced_ms: int = 1_000           # below this: insufficient_audio
    leak_correlation: float = 0.6        # conclusive leakage: at least this correlation ...
    leak_max_lag_ms: int = 300           # ... within this lag ...
    leak_min_gap_db: float = 10.0        # ... and at least this much quieter
    ambiguous_correlation: float = 0.3   # overlap with correlation at or above this, but not conclusive: overlap_ambiguous
    own_floor: float = _sr.WEAK_SIMILARITY       # 0.45: below this the audio does not sound like the track's own speaker
    conflict_margin: float = _sr.CONFLICT_MARGIN  # 0.15: sounds like the OTHER person by this much or more


DEFAULT_SETTINGS = Settings()


def _unknown(c: UtteranceCandidate, reason: str, *codes: str) -> Attribution:
    owner = c.source if isinstance(c.source, ResolvedOwner) else None
    return Attribution(
        utterance_seq=c.utterance_seq,
        status="unknown",
        participant_seq=None,
        role=None,
        source_participant_seq=owner.participant_seq if owner else None,
        source_track_seq=owner.track_seq if owner else None,
        method=None,
        provisional_score=None,
        reason=reason,  # type: ignore[arg-type]
        evidence_codes=tuple(codes),
        engine_version=ENGINE_VERSION,
    )


def _leakage(m: Optional[LeakageMatch], overlap: bool, s: Settings) -> Optional[str]:
    """'conclusive', 'ambiguous' or None (clear: real overlap or no overlap)."""
    if m is None:
        return "ambiguous" if overlap else None      # overlap that was not measured cannot be shown to be clean
    if m.correlation >= s.leak_correlation and m.lag_ms <= s.leak_max_lag_ms and m.level_gap_db >= s.leak_min_gap_db:
        return "conclusive"
    if m.correlation >= s.ambiguous_correlation:
        return "ambiguous"
    return None


def _own_other(ev: VoiceEvidence, role: str) -> Tuple[Optional[float], Optional[float]]:
    return (ev.doctor, ev.patient) if role == "doctor" else (ev.patient, ev.doctor)


def _segment_for_component(c: UtteranceCandidate, ev: VoiceEvidence) -> VoiceSegment:
    """A minimal VoiceSegment so the component's own ``two_voices`` rule can be called as it is. The text is a placeholder: the real text never
    reaches the engine's decisions."""
    return VoiceSegment(
        seq=max(1, c.utterance_seq), text="-", original_text="-", start_ms=c.start_ms, end_ms=c.end_ms,
        language=Language.EN, provenance=Provenance(provider="poc", synthetic=True), voice_evidence=ev,
    )


class TrackAttributionEngine:
    def __init__(self, settings: Settings = DEFAULT_SETTINGS) -> None:
        self.settings = settings

    def attribute(self, c: UtteranceCandidate) -> Union[Attribution, Dropped]:
        s = self.settings

        # 1. the source
        if isinstance(c.source, UnresolvedSource):
            return _unknown(c, "unresolved_source", f"source_{c.source.reason}")
        if not isinstance(c.source, ResolvedOwner):
            return _unknown(c, "unresolved_source", "source_not_resolved")

        # 2. a second device for the same grant
        if c.second_device:
            return _unknown(c, "unresolved_source", "source_second_device")

        # 3 and 4. leakage
        leak = _leakage(c.leakage, c.overlap, s)
        if leak == "conclusive":
            return Dropped(c.utterance_seq, ("leakage_copy",))
        if leak == "ambiguous":
            return _unknown(c, "overlap_ambiguous", "possible_leakage" if c.leakage is not None else "overlap_unmeasured")

        # 5. enough audio for the voice checks
        ev = c.evidence
        if not isinstance(ev, VoiceEvidence):
            return _unknown(c, "insufficient_audio", "no_acoustic_evidence")
        if c.voiced_ms < s.min_voiced_ms or ev.measured_ms < s.min_voiced_ms:
            return _unknown(c, "insufficient_audio", "too_short")
        own, other = _own_other(ev, c.source.role)
        if own is None:
            return _unknown(c, "insufficient_audio", "own_profile_missing")
        if other is None:
            return _unknown(c, "insufficient_audio", "other_profile_missing")
        if c.end_ms - c.start_ms >= EDGE_MIN_SEGMENT_MS and None in (ev.head_doctor, ev.head_patient, ev.tail_doctor, ev.tail_patient):
            return _unknown(c, "insufficient_audio", "edges_unmeasured")

        # 6. does it sound like the track's own speaker, and only that speaker
        if other - own >= s.conflict_margin:
            return _unknown(c, "voice_mismatch", "label_audio_conflict")
        edge = _sr.two_voices(_segment_for_component(c, ev))
        if edge is not None:
            return _unknown(c, "voice_mismatch", "two_voices_in_segment", f"{edge}_sounds_like_other_voice")
        if own < s.own_floor:
            return _unknown(c, "voice_mismatch", "another_voice")

        # 7. the track owner
        return Attribution(
            utterance_seq=c.utterance_seq,
            status="attributed",
            participant_seq=c.source.participant_seq,
            role=c.source.role,
            source_participant_seq=c.source.participant_seq,
            source_track_seq=c.source.track_seq,
            method="track_voice_checked",
            provisional_score=round(max(0.0, own), 4),
            reason=None,
            evidence_codes=("track_owner", "own_audio_consistent"),
            engine_version=ENGINE_VERSION,
        )
