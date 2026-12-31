"""Automatic Speaker Resolution: who spoke each segment -- DOCTOR, PATIENT or an explicit UNCERTAIN -- from acoustic evidence only.

The doctor no longer has to confirm every segment before a SOAP draft. Instead, every segment gets an automatic resolution with a confidence and
the evidence behind it (``medscribe.domain.voice.AutoSpeaker``), and the note workflow keeps uncertain attribution out of clinician content and turns
what matters clinically into review items before approval.

Rules (a pure function of the stored session: no model, no network, no audio, and NEVER the words of the transcript):

1. The clinician's own decision always wins: a role chosen for the segment (``role_override``) or for its voice (``SpeakerAssignment``). A
   decision of "unknown" stays uncertain.
2. The doctor is identified by the enrolled voiceprint: the diarization label the live reference match named (``ReferenceMatch``, set while the audio
   existed). The patient is the one other real voice of the recording, and only when there are exactly two (a third voice could be a companion).
   With no confident reference match nobody is named the doctor automatically: every segment the clinician has not decided is UNCERTAIN.
3. A segment of the doctor's or the patient's label takes that role when its own audio does not contradict it. When its own audio sounds like the
   OTHER role by ``CONFLICT_MARGIN`` or more, it is UNCERTAIN (an attribution conflict), whatever the label says.
4. A segment with no such label (a short reply, a stretch two voices shared, a fresh uncertain label) is resolved from its own audio against the
   doctor's voice in this consultation and a temporary patient profile (built from the patient's reliable longer utterances):
   * clearly one voice (``STRONG_SIMILARITY`` and ``STRONG_MARGIN``, the floors fix 5 measured for "sounds like that voice") -> that role;
   * less clearly (``WEAK_SIMILARITY`` / ``WEAK_MARGIN``, at least ``WEAK_MIN_MS`` of its own audio) -> that role ONLY when the neighbouring diarization
     agrees: the diarized turn overlapping it most is that role's voice, or the segments right before and after it (within ``NEIGHBOUR_GAP_MS``) were
     both resolved to that role;
   * otherwise UNCERTAIN. Nothing is ever given to the patient by default, and a segment of a third voice is UNCERTAIN.
4b. A segment whose first or last second sounds like the OTHER role (``EDGE_MARGIN``) holds two voices -- a short answer or question the speaker
   grouping joined to the other person's line -- and is UNCERTAIN, whatever its label or overall sound: its words are never all given to one person.
5. A segment marked "not speech" by the doctor is not resolved at all.

The thresholds were measured on this project's synthetic two-voice fixtures with the local speaker model (no wrong role at these floors, segments cut
to 0.4 - 1.5 s included). Real rooms, microphones and voices are harder: the floors are deliberately conservative, and a segment that does not clear
them stays UNCERTAIN -- the safe direction.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from medscribe.domain.enums import Speaker
from medscribe.domain.voice import AutoRole, AutoSpeaker, ReferenceMatchStatus, VoiceSegment, VoiceSession
from medscribe.ports.diarization import EDGE_MIN_SEGMENT_MS

VERSION = "asr-2"
STRONG_SIMILARITY = 0.6
STRONG_MARGIN = 0.25
WEAK_SIMILARITY = 0.45
WEAK_MARGIN = 0.15
WEAK_MIN_MS = 500
STRONG_MIN_MS = 400                      # the shortest clips the thresholds were measured on
CONFLICT_MARGIN = 0.15
OVERLAP_MIN_SHARE = 0.3
NEIGHBOUR_GAP_MS = 1_000
# two voices in one segment: its first or last second (its halves below 2 s; ``VoiceEvidence.head_*`` / ``tail_*``) sounds like the OTHER role by
# EDGE_MARGIN or more, with a similarity of at least EDGE_MIN_SIMILARITY. Measured on the synthetic fixtures with the local model: lines of 2 s or
# more, 116 of 120 joined lines caught (1 s or more of the other voice: all of them; 0.6 s: 45 of 48); lines of 1.7 - 2.4 s, 169 of 192; no
# single-speaker line flagged (22 of 2 s or more, 160 of 1.2 - 1.9 s). A line of 1.2 s or more whose edges could not be measured (no patient
# profile, a failed measurement, a session stored before this) is never confirmed above 0.75: it cannot be shown to hold one voice.
EDGE_MARGIN = 0.15
EDGE_MIN_SIMILARITY = 0.3

# confidence of each way a role is reached (the grounding of the note uses CLINICIAN_CONTENT_MIN: medscribe.core.grounding)
CONFIDENCE = {
    "clinician": 1.0,
    "voice_label_confirmed": 0.95,        # the label's voice, and the segment's own audio agrees
    "acoustic_strong": 0.9,               # no usable label, the segment's own audio clearly sounds like one voice
    "voice_label": 0.85,                  # the label's voice; the segment's own audio is too short to measure (a word or two)
    "voice_label_undecided": 0.75,        # the label's voice; its own audio leans its way only a little (less than 0.1): not enough for the note
    "voice_label_unmeasured": 0.75,       # the label's voice; a line of 0.3 s or more whose audio or edges could not be measured: not enough either
    "voice_label_weak": 0.75,             # the label's voice, but its own audio leans (a little) the other way or barely sounds like it
    "acoustic_with_diarization": 0.75,    # leans one way, and the neighbouring diarization agrees
    "acoustic_with_neighbours": 0.75,
}
# Only a resolution at or above this reaches the note as an (inferred) speaker; below it the segment reaches the note as unknown, so what rests
# on it is unclear or withheld there, and a review item when it matters clinically. Equal to grounding.CLINICIAN_CONTENT_MIN.
NOTE_MIN_CONFIDENCE = 0.85


@dataclass(frozen=True)
class Resolution:
    seq: int
    speaker: AutoSpeaker


def _roles_of_labels(session: VoiceSession) -> Tuple[Optional[str], Optional[str]]:
    """(doctor label, patient label) from the live reference match and the measured evidence -- never from the words."""

    match = session.reference_match
    doctor = match.label if match is not None and match.status is ReferenceMatchStatus.MATCHED else None
    patient = None

    if doctor is not None and _contradicted(session, doctor):
        return None, None

    for s in session.segments:
        evidence = s.voice_evidence

        if evidence is not None and evidence.patient_label is not None and evidence.doctor_label == doctor and doctor is not None:
            patient = evidence.patient_label
            break

    return doctor, patient


def _contradicted(session: VoiceSession, doctor_label: str) -> bool:
    """The clinician's own confirmation of the voices disagrees with the voice match (the matched label is not the doctor, or another voice is):
    the profiles were built on the match, so nothing undecided is resolved from them."""

    for assignment in session.speakers:
        if (assignment.label == doctor_label) != (assignment.role is Speaker.DOCTOR):
            return True

    return False


def _acoustic(segment: VoiceSegment) -> Optional[Tuple[AutoRole, float, float, int]]:
    """(the role it sounds closer to, its similarity, the margin over the other, the audio measured) -- None when not measured against both."""

    evidence = segment.voice_evidence

    if evidence is None or evidence.measured_ms <= 0 or evidence.doctor is None or evidence.patient is None:
        return None

    if evidence.doctor >= evidence.patient:
        return AutoRole.DOCTOR, evidence.doctor, evidence.doctor - evidence.patient, evidence.measured_ms

    return AutoRole.PATIENT, evidence.patient, evidence.patient - evidence.doctor, evidence.measured_ms


def _edges_unmeasured(segment: VoiceSegment) -> bool:
    """A line long enough to hold two voices whose edges were not measured."""

    evidence = segment.voice_evidence
    long_enough = segment.end_ms - segment.start_ms >= EDGE_MIN_SEGMENT_MS

    return long_enough and (evidence is None or None in (evidence.head_doctor, evidence.head_patient, evidence.tail_doctor, evidence.tail_patient))


def _two_voices(segment: VoiceSegment) -> Optional[str]:
    """The edge of the segment (``"head"`` / ``"tail"``) that sounds like the OTHER role than the segment as a whole, or None. Compared with the
    line's own overall sound, not with any label or decision: a line that sounds like one person from start to end is one voice, whoever that is."""

    whole = _acoustic(segment)
    evidence = segment.voice_evidence

    if whole is None or evidence is None:
        return None

    for name, doctor, patient in (("head", evidence.head_doctor, evidence.head_patient), ("tail", evidence.tail_doctor, evidence.tail_patient)):
        if doctor is None or patient is None:
            continue

        other, mine = (patient, doctor) if whole[0] is AutoRole.DOCTOR else (doctor, patient)

        if other - mine >= EDGE_MARGIN and other >= EDGE_MIN_SIMILARITY:
            return name

    return None


def two_voices(segment: VoiceSegment) -> Optional[str]:
    """Public: the edge ("head" / "tail") of ``segment`` that sounds like the other person than the line as a whole, or None (also used by the
    manual draft: a voice confirmed by the clinician is not a confirmation of a line that holds two voices)."""

    return _two_voices(segment)


def _why_not_measured(segment: VoiceSegment) -> str:
    evidence = segment.voice_evidence

    if evidence is None:
        return "no_acoustic_evidence"

    if evidence.measured_ms <= 0:
        return "own_audio_too_short"

    return "no_patient_profile" if evidence.patient is None else "no_doctor_profile"


def _uncertain(*codes: str) -> AutoSpeaker:
    return AutoSpeaker(role=AutoRole.UNCERTAIN, confidence=0.0, method="uncertain", evidence=list(codes)[:12], version=VERSION)


def _resolved(role: AutoRole, method: str, *codes: str) -> AutoSpeaker:
    return AutoSpeaker(role=role, confidence=CONFIDENCE[method], method=method, evidence=list(codes)[:12], version=VERSION)


def _clinician(session: VoiceSession, segment: VoiceSegment) -> Optional[AutoSpeaker]:
    for_this_line = segment.role_override is not None
    decided = for_this_line or any(a.label == segment.speaker_label for a in session.speakers if segment.speaker_label)

    if not decided:
        return None

    role = session.segment_role(segment)
    edge = _two_voices(segment)

    # a decision about a VOICE (its label) is not a decision about a line that holds two voices: only a decision about the line itself is
    if not for_this_line and edge is not None:
        return _uncertain("two_voices_in_segment", f"{edge}_sounds_like_other_voice", "clinician_decided_voice_not_line")

    if role is Speaker.DOCTOR:
        return _resolved(AutoRole.DOCTOR, "clinician", "clinician_decision")

    if role is Speaker.PATIENT:
        return _resolved(AutoRole.PATIENT, "clinician", "clinician_decision")

    return _uncertain("clinician_decided_not_doctor_or_patient")


def resolve(session: VoiceSession) -> List[Resolution]:
    """The automatic resolution of every speech segment, in segment order."""

    doctor_label, patient_label = _roles_of_labels(session)
    label_role = {label: role for label, role in ((doctor_label, AutoRole.DOCTOR), (patient_label, AutoRole.PATIENT)) if label is not None}
    voices = set(session.labels())
    first: Dict[int, AutoSpeaker] = {}
    pending: List[VoiceSegment] = []

    for segment in session.segments:
        if not segment.is_speech:
            continue

        decided = _clinician(session, segment)

        if decided is not None:
            first[segment.seq] = decided
            continue

        if doctor_label is None:
            matched = session.reference_match is not None and session.reference_match.status is ReferenceMatchStatus.MATCHED
            first[segment.seq] = _uncertain("clinician_contradicts_voice_match" if matched else "no_enrolled_voice_match")
            continue

        acoustic = _acoustic(segment)
        role = label_role.get(segment.speaker_label or "")

        if role is not None:
            edge = _two_voices(segment)

            if edge is not None:                                       # the other voice at its start or end: two speakers joined in one line
                first[segment.seq] = _uncertain("two_voices_in_segment", f"{edge}_sounds_like_other_voice", f"label_{role.value}")
                continue

            if acoustic is None:
                why = _why_not_measured(segment)
                # a word or two (under 0.3 s) keeps its voice; a longer line that could not be measured cannot be shown to hold one voice
                method = "voice_label" if why == "own_audio_too_short" else "voice_label_unmeasured"
                first[segment.seq] = _resolved(role, method, f"label_{role.value}", why)
            elif acoustic[0] is not role and acoustic[2] >= CONFLICT_MARGIN:
                first[segment.seq] = _uncertain("label_audio_conflict", f"label_{role.value}", f"audio_{acoustic[0].value}")
            elif acoustic[0] is not role or acoustic[1] < WEAK_SIMILARITY:
                first[segment.seq] = _resolved(role, "voice_label_weak", f"label_{role.value}", "own_audio_leans_away" if acoustic[0] is not role else "own_audio_faint")
            elif _edges_unmeasured(segment):
                first[segment.seq] = _resolved(role, "voice_label_unmeasured", f"label_{role.value}", "edges_not_measured")
            elif acoustic[2] >= 0.1:
                first[segment.seq] = _resolved(role, "voice_label_confirmed", f"label_{role.value}", "own_audio_agrees")
            else:
                first[segment.seq] = _resolved(role, "voice_label_undecided", f"label_{role.value}", "own_audio_not_decisive")
            continue

        if segment.speaker_label is not None and segment.speaker_label in voices and segment.speaker_label not in label_role:
            first[segment.seq] = _uncertain("another_voice")           # a third voice of the recording: maybe a companion, never guessed
            continue

        if _two_voices(segment) is not None:
            first[segment.seq] = _uncertain("two_voices_in_segment", f"{_two_voices(segment)}_sounds_like_other_voice")
            continue

        if (acoustic is not None and acoustic[1] >= STRONG_SIMILARITY and acoustic[2] >= STRONG_MARGIN and acoustic[3] >= STRONG_MIN_MS
                and not _edges_unmeasured(segment)):
            first[segment.seq] = _resolved(acoustic[0], "acoustic_strong", f"audio_{acoustic[0].value}")
            continue

        pending.append(segment)

    # weaker acoustic evidence needs the neighbouring diarization to agree (decided after every stronger resolution is known)
    ordered = [s for s in session.segments if s.is_speech]
    position = {s.seq: i for i, s in enumerate(ordered)}

    for segment in pending:
        acoustic = _acoustic(segment)

        if acoustic is None:
            first[segment.seq] = _uncertain(_why_not_measured(segment))
            continue

        role, similarity, margin, measured = acoustic

        if similarity < WEAK_SIMILARITY or margin < WEAK_MARGIN or measured < WEAK_MIN_MS:
            first[segment.seq] = _uncertain("audio_not_decisive")
            continue

        overlap = [o for o in (segment.voice_evidence.overlap if segment.voice_evidence else []) if o.share >= OVERLAP_MIN_SHARE]

        if overlap and label_role.get(overlap[0].label) is role:
            first[segment.seq] = _resolved(role, "acoustic_with_diarization", f"audio_{role.value}", "diarization_agrees")
            continue

        i = position[segment.seq]
        before = ordered[i - 1] if i > 0 else None
        after = ordered[i + 1] if i + 1 < len(ordered) else None
        close = (before is not None and after is not None and segment.start_ms - before.end_ms <= NEIGHBOUR_GAP_MS
                 and after.start_ms - segment.end_ms <= NEIGHBOUR_GAP_MS)

        if close and all(n.seq in first and first[n.seq].role is role and first[n.seq].method != "uncertain" for n in (before, after)):
            first[segment.seq] = _resolved(role, "acoustic_with_neighbours", f"audio_{role.value}", "neighbours_agree")
            continue

        first[segment.seq] = _uncertain("audio_not_corroborated")

    return [Resolution(seq, first[seq]) for seq in sorted(first)]


def summary(resolutions: List[Resolution]) -> Dict[str, int]:
    counts = {"doctor": 0, "patient": 0, "uncertain": 0}

    for r in resolutions:
        counts[r.speaker.role.value] += 1

    return counts


def review_reason(resolutions: List[Resolution]) -> str:
    """The reason of the ``reviewed`` event of an automatic draft: says it was automatic, with the version and the counts."""

    from medscribe.domain.voice import AUTOMATIC_REVIEW

    counts = summary(resolutions)

    return f"{AUTOMATIC_REVIEW} {VERSION}: {counts['doctor']} doctor, {counts['patient']} patient, {counts['uncertain']} uncertain segment(s)"
