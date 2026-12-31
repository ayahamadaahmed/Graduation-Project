"""Voice contracts: a consultation recorded, transcribed, reviewed by the doctor and only then handed to note generation.

A voice session is the only place in this code base where speech becomes text. Every rule that keeps that text honest is stated here and
mirrored by the constraints of ``voice.session`` and ``voice.event`` (063_voice_tables.sql):

* a session belongs to one doctor and one patient of one tenant; the doctor opens it, ends it, reviews it and cancels it;
* the speech-to-text provider only ever appends FINAL segments (text, times, confidence, a diarization label, provenance). A label such as
  ``speaker_0`` is NOT a medical role: a role exists only because the doctor confirmed it for that label (``SpeakerAssignment``);
* a segment the provider was not confident about (below ``LOW_CONFIDENCE``) must be corrected or acknowledged by the doctor before the
  session can be reviewed, and the correction keeps the original wording and who changed it;
* ``reviewed`` is the doctor's statement that this transcript, with these speaker roles, is what was said. It carries the SHA-256 of that
  exact transcript, and nothing about the transcript can change afterwards (the session can be reopened, which ends the review);
* AUTOMATIC SPEAKER RESOLUTION (``medscribe.core.speaker_resolution``): each segment may carry the acoustic evidence measured when it was
  recognised (``VoiceEvidence``: numbers only). When the doctor asks for an AUTOMATIC draft, the resolution of every segment (doctor, patient or
  UNCERTAIN, with its confidence and evidence codes: ``AutoSpeaker``) is stored with it in the same ``reviewed`` event, whose reason says it was
  automatic and whose SHA-256 covers the automatic roles too. It is never a doctor's confirmation: the doctor's own decisions (``SpeakerAssignment``,
  ``role_override``) always take precedence, and an uncertain segment stays uncertain;
* only a reviewed session can produce a note DRAFT, and only through the existing note workflow. Nothing here approves a note, and nothing
  here infers a clinical fact: uncertain segments keep their confidence so the note workflow flags them;
* the history is a chain of events, every one starting from the status the one before it ended in. ``note_created``, ``cancelled`` are final.

Nothing here talks to a provider, a database or a clock. Transcript text is PHI: it is kept out of ``repr`` and of every error message.
Partial (not yet final) recognition results are never stored; they only exist in the response to the call that produced them.
"""

from __future__ import annotations

import hashlib
import re
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import AwareDatetime, Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .consultation import ClinicalContext
from .enums import ArabicDialect, Language, OutputLanguage, Speaker
from .review import Author
from .types import MAX_SEGMENT_CHARS, MAX_SEGMENTS, MAX_TRANSCRIPT_CHARS, Ref, utcnow

# A segment recognised with less confidence than this must be looked at by the doctor. The note workflow uses the same number
# (medscribe.core.validator.DEFAULT_LOW_ASR_CONFIDENCE); a test keeps the two equal.
LOW_CONFIDENCE = 0.7
MAX_VOICE_EVENTS = 4_000
MAX_REFERENCE_CHARS = 128
MAX_REASON_CHARS = 1_000
MAX_SPEAKERS = 16

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_REFERENCE = re.compile(r"^[A-Za-z0-9_\-.:/=+]{1,128}$")
_LABEL = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_NAME = re.compile(r"^[A-Za-z0-9_\-.]{1,60}$")
_ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
_LATIN = re.compile(r"[A-Za-z]")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

# fewer letters than this in the other script are noise ("OK", "mg"), not code-switching
CODE_SWITCH_MIN_LETTERS = 3


class VoiceStatus(str, Enum):
    OPEN = "open"  # audio may still arrive
    CLOSED = "closed"  # the recording is over; the doctor is reviewing the transcript
    REVIEWED = "reviewed"  # the doctor confirmed the transcript and the speaker roles
    NOTE_CREATED = "note_created"  # a note DRAFT was made from it
    CANCELLED = "cancelled"
    FAILED = "failed"  # the provider failed; what was received is kept


class VoiceAction(str, Enum):
    CREATED = "created"
    SEGMENTS_ADDED = "segments_added"
    CLOSED = "closed"
    CORRECTED = "corrected"
    ACKNOWLEDGED = "acknowledged"
    SPEAKERS_CONFIRMED = "speakers_confirmed"
    REVIEWED = "reviewed"
    REOPENED = "reopened"
    NOTE_CREATED = "note_created"
    CANCELLED = "cancelled"
    FAILED = "failed"


class SegmentResolution(str, Enum):
    CORRECTED = "corrected"  # the doctor changed the text
    ACKNOWLEDGED = "acknowledged"  # the doctor looked at it and kept it as recognised
    # Phase 1, item 4, fix 3: the doctor listened and it is not speech (noise the recogniser turned into words). The segment is KEPT, with
    # what was recognised and who decided when, but it is no longer part of the transcript: no speaker is needed for it, and it never
    # reaches the note. The doctor can undo it. Nothing ever sets this automatically.
    NOT_SPEECH = "not_speech"


class WarningKind(str, Enum):
    LOW_CONFIDENCE = "low_confidence"
    UNKNOWN_CONFIDENCE = "unknown_confidence"
    LANGUAGE_MISMATCH = "language_mismatch"
    SPEAKER_UNCONFIRMED = "speaker_unconfirmed"
    INCOMPLETE_TRANSCRIPT = "incomplete_transcript"


AUTOMATIC_REVIEW = "automatic speaker resolution"     # the reason of a ``reviewed`` event made for an AUTOMATIC draft starts with this


class IssueKind(str, Enum):
    EMPTY_TRANSCRIPT = "empty_transcript"
    LOW_CONFIDENCE_UNRESOLVED = "low_confidence_unresolved"
    SPEAKER_UNASSIGNED = "speaker_unassigned"


_ACTION_STATUS = {
    VoiceAction.CREATED: VoiceStatus.OPEN,
    VoiceAction.CLOSED: VoiceStatus.CLOSED,
    VoiceAction.REVIEWED: VoiceStatus.REVIEWED,
    VoiceAction.REOPENED: VoiceStatus.CLOSED,
    VoiceAction.NOTE_CREATED: VoiceStatus.NOTE_CREATED,
    VoiceAction.CANCELLED: VoiceStatus.CANCELLED,
    VoiceAction.FAILED: VoiceStatus.FAILED,
}

_REVIEW_ACTIONS = frozenset({VoiceAction.CORRECTED, VoiceAction.ACKNOWLEDGED, VoiceAction.SPEAKERS_CONFIRMED})

# What may happen next. Corrections and role confirmations are possible until the doctor reviews; after that the session has to be
# reopened first, so a reviewed transcript is exactly the transcript that was reviewed.
ALLOWED_ACTIONS = {
    VoiceStatus.OPEN: frozenset({VoiceAction.SEGMENTS_ADDED, VoiceAction.CLOSED, VoiceAction.CANCELLED, VoiceAction.FAILED} | _REVIEW_ACTIONS),
    VoiceStatus.CLOSED: frozenset({VoiceAction.REVIEWED, VoiceAction.CANCELLED} | _REVIEW_ACTIONS),
    VoiceStatus.REVIEWED: frozenset({VoiceAction.REOPENED, VoiceAction.NOTE_CREATED, VoiceAction.CANCELLED}),
    VoiceStatus.NOTE_CREATED: frozenset(),
    VoiceStatus.CANCELLED: frozenset(),
    VoiceStatus.FAILED: frozenset({VoiceAction.CLOSED, VoiceAction.CANCELLED} | _REVIEW_ACTIONS),  # keep what was received, or drop it
}

AGENT_ACTIONS = frozenset({VoiceAction.SEGMENTS_ADDED, VoiceAction.FAILED})  # the speech-to-text side; everything else is the doctor
REASON_REQUIRED = frozenset({VoiceAction.CANCELLED})
REFERENCE_REQUIRED = frozenset({VoiceAction.SEGMENTS_ADDED, VoiceAction.FAILED, VoiceAction.REVIEWED, VoiceAction.NOTE_CREATED})
FINAL_STATUSES = frozenset({VoiceStatus.NOTE_CREATED, VoiceStatus.CANCELLED})


def resulting_status(action: VoiceAction, current: VoiceStatus) -> VoiceStatus:
    """The status after ``action`` taken in ``current`` (adding segments, correcting, acknowledging and confirming roles keep it)."""

    return _ACTION_STATUS.get(action, current)


def clean_text(value: str) -> str:
    """Transcript text as it will be stored: trimmed, no control characters, 1 to MAX_SEGMENT_CHARS characters."""

    if not isinstance(value, str):
        raise ValueError("the text must be text")

    value = value.strip()

    if not value or len(value) > MAX_SEGMENT_CHARS:
        raise ValueError("the text is blank or too long")

    if _CONTROL.search(value):
        raise ValueError("the text contains control characters")

    return value


def detect_language(text: str) -> Language:
    """Which script a piece of text is written in: Arabic, English, or mixed (code-switching).

    A few letters of the other script ("OK", "mg") are not code-switching. Text with no letters at all (digits only) is English, because the
    pipeline needs a resolved language and a number is not Arabic. This describes the TEXT; it does not recognise speech.
    """

    arabic = sum(1 for ch in text if ch.isalpha() and _ARABIC.match(ch))  # letters only: not Arabic-Indic digits or Arabic punctuation
    latin = len(_LATIN.findall(text))

    if arabic >= CODE_SWITCH_MIN_LETTERS and latin >= CODE_SWITCH_MIN_LETTERS:
        return Language.MIXED

    return Language.AR if arabic > latin else Language.EN


def aggregate_language(languages: List[Language]) -> Optional[Language]:
    """The language of a whole transcript from its segments: all Arabic, all English, otherwise mixed. ``None`` for no segments."""

    seen = {lang for lang in languages if lang is not Language.AUTO}

    if not seen:
        return None

    if seen == {Language.AR}:
        return Language.AR

    if seen == {Language.EN}:
        return Language.EN

    return Language.MIXED


class Provenance(DomainModel):
    """Where a segment came from. ``synthetic`` marks output of the test adapter, so it can never be mistaken for a real recognition."""

    provider: str = Field(pattern=_NAME.pattern)
    model: Optional[str] = Field(default=None, pattern=_NAME.pattern)
    result_id: Optional[str] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-.:]+$")
    received_at: AwareDatetime = Field(default_factory=utcnow)
    synthetic: bool = False


class LabelShare(DomainModel):
    label: str = Field(pattern=_LABEL.pattern)
    share: float = Field(ge=0.0, le=1.0)


class VoiceEvidence(DomainModel):
    """How a segment sounded, measured from its own audio when it was recognised (``medscribe.ports.diarization.SegmentVoiceEvidence``). Numbers and
    labels only: no audio, no voiceprint, no text. A similarity is None when it could not be measured."""

    measured_ms: int = Field(ge=0)
    doctor: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    patient: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    reference: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    overlap: List[LabelShare] = Field(default_factory=list, max_length=MAX_SPEAKERS)
    doctor_label: Optional[str] = Field(default=None, pattern=_LABEL.pattern)
    patient_label: Optional[str] = Field(default=None, pattern=_LABEL.pattern)
    # the first and the last second of a longer segment, measured the same way (None: not measured): a sign of two voices joined in one line
    head_doctor: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    head_patient: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    tail_doctor: Optional[float] = Field(default=None, ge=-1.0, le=1.0)
    tail_patient: Optional[float] = Field(default=None, ge=-1.0, le=1.0)


class AutoRole(str, Enum):
    DOCTOR = "doctor"
    PATIENT = "patient"
    UNCERTAIN = "uncertain"           # explicit: the evidence does not identify the speaker reliably. Never turned into a role by default.


class AutoSpeaker(DomainModel):
    """The automatic resolution of one segment, as accepted for an automatic draft. ``evidence`` are short codes (what supported or contradicted it);
    ``confidence`` is 0 for an uncertain segment."""

    role: AutoRole
    confidence: float = Field(ge=0.0, le=1.0)
    method: str = Field(pattern=r"^[a-z_]{1,40}$")
    evidence: List[str] = Field(default_factory=list, max_length=12)
    version: str = Field(pattern=r"^[a-z0-9_.-]{1,20}$")

    @field_validator("evidence")
    @classmethod
    def _codes(cls, v: List[str]) -> List[str]:
        if not all(re.fullmatch(r"[a-z_]{1,40}", code) for code in v):
            raise ValueError("evidence is a list of short codes")

        return v

    @model_validator(mode="after")
    def _consistent(self) -> "AutoSpeaker":
        if (self.role is AutoRole.UNCERTAIN) != (self.confidence == 0.0):
            raise ValueError("an uncertain segment has no confidence, and a resolved one has some")

        return self


class VoiceSegment(DomainModel):
    """One final utterance. ``original_text`` is what the provider said; ``text`` is what the transcript says now."""

    seq: int = Field(ge=1)
    text: str = Field(repr=False)
    original_text: str = Field(repr=False)
    speaker_label: Optional[str] = Field(default=None, pattern=_LABEL.pattern)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    language: Language
    asr_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    provenance: Provenance
    resolution: Optional[SegmentResolution] = None
    resolved_by_ref: Optional[Ref] = None
    resolved_at: Optional[AwareDatetime] = None
    # The doctor's own decision about who spoke THIS segment, for a segment the recogniser gave no voice (or the wrong voice). It is never set by a
    # recogniser, and it takes the place of the role of the segment's speaker label. ``unknown`` is a decision too: the doctor looked and could not tell.
    role_override: Optional[Speaker] = None
    role_override_by_ref: Optional[Ref] = None
    role_override_at: Optional[AwareDatetime] = None
    # Automatic speaker resolution: the evidence measured when the segment was recognised (set once, by the speech-to-text side), and the automatic
    # resolution accepted when the doctor asked for an automatic draft (set by that ``reviewed`` event). Neither is a doctor's decision.
    voice_evidence: Optional[VoiceEvidence] = None
    auto_speaker: Optional[AutoSpeaker] = None

    @field_validator("text", "original_text")
    @classmethod
    def _text_ok(cls, v: str) -> str:
        return clean_text(v)

    @field_validator("language")
    @classmethod
    def _language_resolved(cls, v: Language) -> Language:
        if v is Language.AUTO:
            raise ValueError("a segment's language must be resolved")

        return v

    @model_validator(mode="after")
    def _consistent(self) -> "VoiceSegment":
        if self.end_ms < self.start_ms:
            raise ValueError("end_ms is before start_ms")

        if (self.resolution is None) != (self.resolved_by_ref is None) or (self.resolution is None) != (self.resolved_at is None):
            raise ValueError("a resolution names who resolved the segment and when, and only then")

        if (self.role_override is None) != (self.role_override_by_ref is None) or (self.role_override is None) != (self.role_override_at is None):
            raise ValueError("a role chosen for a segment names who chose it and when, and only then")

        changed = self.text != self.original_text

        if changed != (self.resolution is SegmentResolution.CORRECTED):
            raise ValueError("a segment's text differs from the original exactly when the doctor corrected it")

        return self

    @property
    def needs_review(self) -> bool:
        """Recognised with low confidence. A missing confidence is a warning, not a requirement (the provider may not report one)."""

        return self.asr_confidence is not None and self.asr_confidence < LOW_CONFIDENCE

    @property
    def is_resolved(self) -> bool:
        return self.resolution is not None

    @property
    def is_speech(self) -> bool:
        """False only when the doctor marked the segment as not speech: it is then left out of the transcript and the note."""

        return self.resolution is not SegmentResolution.NOT_SPEECH


class SpeakerAssignment(DomainModel):
    """The doctor's decision about who a diarization label is. ``unknown`` is a decision too: it says the doctor did not identify them."""

    label: str = Field(pattern=_LABEL.pattern)
    role: Speaker
    confirmed_by_ref: Ref
    confirmed_at: AwareDatetime


class ReferenceMatchStatus(str, Enum):
    """Phase 1, item 3 ("persistent doctor voice enrollment"): what live comparison against the doctor's enrolled
    voiceprint found in THIS session, if a reference was loaded for it at all. Set once, by the speech-to-text
    side, from the one moment raw audio exists to compare (see medscribe_live.sherpa_engine's
    SherpaDiarizer.closest_to_reference) -- this is a HINT role_suggester.py may use alongside its other signals,
    never a role: it is never written by confirm_speakers() and never changes who the doctor has to confirm."""

    MATCHED = "matched"      # one diarization label cleared both the similarity and margin floors against the reference
    UNCERTAIN = "uncertain"  # a reference was loaded and checked, but no label was confidently closer than the rest


class ReferenceMatch(DomainModel):
    """Set at most once per session, the first time a reference comparison runs. ``label`` names the one
    diarization label this found closest to the doctor's own enrolled voice -- never anyone else's role, and
    never set when ``status`` is 'uncertain' (nothing here forces a guess)."""

    status: ReferenceMatchStatus
    label: Optional[str] = Field(default=None, pattern=_LABEL.pattern)
    similarity: float = Field(ge=-1.0, le=1.0)
    margin: float = Field(ge=0.0, le=2.0)
    model_name: str = Field(pattern=_NAME.pattern)
    matched_at: AwareDatetime

    @model_validator(mode="after")
    def _consistent(self) -> "ReferenceMatch":
        if (self.status is ReferenceMatchStatus.MATCHED) != (self.label is not None):
            raise ValueError("a label is given exactly when the match is confident")

        return self


class VoiceEvent(DomainModel):
    """Append-only history entry."""

    event_id: str = Field(min_length=1, max_length=64)
    action: VoiceAction
    actor: Author
    at: AwareDatetime = Field(default_factory=utcnow)
    from_status: Optional[VoiceStatus] = None
    to_status: VoiceStatus
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)
    reference: Optional[str] = Field(default=None, max_length=MAX_REFERENCE_CHARS)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v

        v = v.strip()

        return v or None

    @field_validator("reference")
    @classmethod
    def _reference_shape(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not _REFERENCE.match(v):
            raise ValueError("the reference has characters a reference does not have")

        return v

    @model_validator(mode="after")
    def _consistent(self) -> "VoiceEvent":
        if self.action is VoiceAction.CREATED:
            if self.from_status is not None or self.actor.kind != "clinician":
                raise ValueError("'created' is the doctor's event and has no previous status")

            if self.to_status is not VoiceStatus.OPEN:
                raise ValueError("to_status does not match the action")
        else:
            if self.from_status is None:
                raise ValueError("from_status is required")

            if self.action not in ALLOWED_ACTIONS[self.from_status]:
                raise ValueError("this action is not allowed from the previous status")

            if self.to_status is not resulting_status(self.action, self.from_status):
                raise ValueError("to_status does not match the action")

            if (self.actor.kind == "ai") != (self.action in AGENT_ACTIONS):
                raise ValueError("only the speech-to-text side adds segments or reports a failure, and only the doctor does anything else")

        if self.action in REASON_REQUIRED and not self.reason:
            raise ValueError("a reason is required for this action")

        if (self.action in REFERENCE_REQUIRED) != (self.reference is not None):
            raise ValueError("a reference goes with 'segments_added', 'failed', 'reviewed' and 'note_created' and only with them")

        if self.action is VoiceAction.REVIEWED and not _SHA256.match(self.reference or ""):
            raise ValueError("the reference of 'reviewed' is the SHA-256 of the reviewed transcript")

        return self


class ReviewIssue(DomainModel):
    kind: IssueKind
    seq: Optional[int] = None
    label: Optional[str] = None


class TranscriptWarning(DomainModel):
    kind: WarningKind
    seq: Optional[int] = None
    label: Optional[str] = None


class VoiceSession(DomainModel):
    """One consultation's recording, its transcript and the doctor's review of it."""

    session_id: str = Field(min_length=1, max_length=64)
    tenant_id: Ref
    patient_ref: Ref
    doctor_ref: Ref
    encounter_ref: Optional[Ref] = None

    language: Language = Language.AUTO  # what the doctor said the consultation is in (auto: decide from the text)
    dialect_hint: Optional[ArabicDialect] = None

    status: VoiceStatus = VoiceStatus.OPEN
    segments: List[VoiceSegment] = Field(default_factory=list, max_length=MAX_SEGMENTS)
    speakers: List[SpeakerAssignment] = Field(default_factory=list, max_length=MAX_SPEAKERS)
    # Phase 1, item 3: set at most once, the first time a live reference comparison runs (see ReferenceMatch).
    # None for every session that has no doctor voiceprint loaded, exactly as before this feature existed.
    reference_match: Optional[ReferenceMatch] = None
    note_id: Optional[str] = Field(default=None, min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_\-.:@]+$")

    events: List[VoiceEvent] = Field(min_length=1, max_length=MAX_VOICE_EVENTS)

    created_at: AwareDatetime = Field(default_factory=utcnow)
    updated_at: AwareDatetime = Field(default_factory=utcnow)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def revision(self) -> int:
        """Grows by one with every event. The compare-and-set value, and the ``base_revision`` the portal sends back."""

        return len(self.events)

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATUSES

    @property
    def partial(self) -> bool:
        """The provider failed at some point: the transcript may be missing the end of the consultation."""

        return any(e.action is VoiceAction.FAILED for e in self.events)

    # --- derived views (never stored) ---------------------------------------------------------------------------------------

    def role_of(self, label: Optional[str]) -> Speaker:
        if label is None:
            return Speaker.UNKNOWN

        for assignment in self.speakers:
            if assignment.label == label:
                return assignment.role

        return Speaker.UNKNOWN

    def segment_role(self, segment: "VoiceSegment") -> Speaker:
        """Who spoke a segment: the doctor's choice for that segment if there is one, else the role the doctor confirmed for its voice label, else unknown."""

        return segment.role_override if segment.role_override is not None else self.role_of(segment.speaker_label)

    def labels(self) -> List[str]:
        """Diarization labels in the order they first spoke."""

        seen: List[str] = []

        for segment in self.segments:
            if segment.is_speech and segment.speaker_label is not None and segment.speaker_label not in seen:
                seen.append(segment.speaker_label)

        return seen

    def detected_language(self) -> Optional[Language]:
        return aggregate_language([s.language for s in self.segments])

    def blocking_issues(self, *, automatic: bool = False) -> List[ReviewIssue]:
        """What stops the doctor from reviewing: an empty transcript, a low-confidence segment nobody resolved, a speaker nobody identified.

        ``automatic``: for an AUTOMATIC draft, a speaker nobody identified does not block -- every segment then carries its automatic resolution,
        an uncertain one included, and the note workflow turns what matters clinically into review items before approval."""

        issues: List[ReviewIssue] = []

        if not any(s.is_speech for s in self.segments):
            issues.append(ReviewIssue(kind=IssueKind.EMPTY_TRANSCRIPT))

        issues.extend(ReviewIssue(kind=IssueKind.LOW_CONFIDENCE_UNRESOLVED, seq=s.seq) for s in self.segments if s.needs_review and not s.is_resolved)

        if automatic:
            return issues

        assigned = {a.label for a in self.speakers}
        issues.extend(ReviewIssue(kind=IssueKind.SPEAKER_UNASSIGNED, label=label) for label in self.labels() if label not in assigned)
        # a segment with no voice at all must be given a role by the doctor (or marked unknown): nothing is guessed for it
        issues.extend(ReviewIssue(kind=IssueKind.SPEAKER_UNASSIGNED, seq=s.seq) for s in self.segments
                      if s.is_speech and s.speaker_label is None and s.role_override is None)

        return issues

    def warnings(self) -> List[TranscriptWarning]:
        out: List[TranscriptWarning] = []

        for s in self.segments:
            if not s.is_speech:
                continue

            if s.needs_review and not s.is_resolved:
                out.append(TranscriptWarning(kind=WarningKind.LOW_CONFIDENCE, seq=s.seq))
            elif s.asr_confidence is None and not s.is_resolved:
                out.append(TranscriptWarning(kind=WarningKind.UNKNOWN_CONFIDENCE, seq=s.seq))

            # the provider says one language and the text is plainly in the other script (mixed is never a contradiction)
            written = detect_language(s.text)

            if not s.is_resolved and Language.MIXED not in (written, s.language) and written is not s.language:
                out.append(TranscriptWarning(kind=WarningKind.LANGUAGE_MISMATCH, seq=s.seq))

        assigned = {a.label for a in self.speakers}
        out.extend(TranscriptWarning(kind=WarningKind.SPEAKER_UNCONFIRMED, label=label) for label in self.labels() if label not in assigned)

        if self.partial:
            out.append(TranscriptWarning(kind=WarningKind.INCOMPLETE_TRANSCRIPT))

        return out

    def last_review(self) -> Optional[VoiceEvent]:
        reviewed = [e for e in self.events if e.action is VoiceAction.REVIEWED]

        return reviewed[-1] if reviewed else None

    @property
    def automatic(self) -> bool:
        """The last review was the doctor's request for an AUTOMATIC draft (not a review of every segment)."""

        last = self.last_review()

        # the reserved reason AND every speech segment carrying its automatic resolution (only an automatic review can set those): a manual review
        # stored before this existed, whose free-text reason happened to start the same way, stays a manual review
        return (last is not None and (last.reason or "").startswith(AUTOMATIC_REVIEW)
                and all(s.auto_speaker is not None for s in self.segments if s.is_speech) and any(s.is_speech for s in self.segments))

    def automatic_digest(self) -> str:
        """SHA-256 of the transcript as accepted for an AUTOMATIC draft: everything ``transcript_digest`` covers, plus each segment's automatic
        resolution (role, confidence, method). A doctor's own decision is marked as such and takes precedence, exactly as in the note."""

        lines = []

        for s in sorted(self.segments, key=lambda s: (s.start_ms, s.seq)):
            auto = s.auto_speaker
            lines.append("|".join((
                str(s.seq), s.speaker_label or "", self.segment_role(s).value + ("*" if s.role_override is not None else ""),
                "" if auto is None else f"{auto.role.value}:{auto.confidence:.3f}:{auto.method}:{auto.version}",
                str(s.start_ms), str(s.end_ms), s.language.value, "" if s.asr_confidence is None else repr(s.asr_confidence),
                s.resolution.value if s.resolution else "", s.text,
            )))

        return hashlib.sha256(("automatic\n" + "\n".join(lines)).encode("utf-8")).hexdigest()

    def transcript_digest(self) -> str:
        """SHA-256 of the transcript as the doctor sees it: text, times, confidence, resolution and the confirmed role of each speaker."""

        lines = []

        for s in sorted(self.segments, key=lambda s: (s.start_ms, s.seq)):
            lines.append("|".join((
                str(s.seq), s.speaker_label or "", self.segment_role(s).value + ("*" if s.role_override is not None else ""), str(s.start_ms), str(s.end_ms), s.language.value,
                "" if s.asr_confidence is None else repr(s.asr_confidence), s.resolution.value if s.resolution else "", s.text,
            )))

        return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()

    @model_validator(mode="after")
    def _invariants(self) -> "VoiceSession":
        first = self.events[0]

        if first.action is not VoiceAction.CREATED:
            raise ValueError("the first event must be 'created'")

        previous = first

        for event in self.events[1:]:
            if event.action is VoiceAction.CREATED:
                raise ValueError("'created' can only be the first event")

            if event.from_status is not previous.to_status:
                raise ValueError("the events do not form a chain")

            if event.at < previous.at:
                raise ValueError("events must be in time order")

            previous = event

        if previous.to_status is not self.status:
            raise ValueError("status does not match the last event")

        if [s.seq for s in self.segments] != list(range(1, len(self.segments) + 1)):
            raise ValueError("segment numbers must be consecutive starting at 1")

        if sum(len(s.text) for s in self.segments) > MAX_TRANSCRIPT_CHARS:
            raise ValueError("the transcript exceeds the maximum allowed length")

        labels = [a.label for a in self.speakers]

        if len(set(labels)) != len(labels):
            raise ValueError("a speaker label can only be identified once")

        if not set(labels) <= set(self.labels()):
            raise ValueError("a role was confirmed for a speaker who is not in the transcript")

        if self.reference_match is not None and self.reference_match.label is not None and self.reference_match.label not in self.labels():
            raise ValueError("the reference match's label must be one of the session's own diarization labels")

        if (self.status is VoiceStatus.NOTE_CREATED) != (self.note_id is not None):
            raise ValueError("a note is linked exactly when the status is 'note_created'")

        if self.note_id is not None and previous.reference != self.note_id:
            raise ValueError("the linked note does not match the 'note_created' event")

        if self.status in (VoiceStatus.REVIEWED, VoiceStatus.NOTE_CREATED):
            automatic = self.automatic

            if self.blocking_issues(automatic=automatic):
                raise ValueError("a reviewed transcript has nothing left to resolve")

            if automatic and any(s.is_speech and s.auto_speaker is None for s in self.segments):
                raise ValueError("an automatic draft carries the automatic resolution of every segment")

            last = self.last_review()

            if last is None or last.reference != (self.automatic_digest() if automatic else self.transcript_digest()):
                raise ValueError("the transcript is not the one that was reviewed")

        if self.created_at > self.updated_at:
            raise ValueError("created_at is after updated_at")

        return self


class VoiceSessionView(DomainModel):
    """The session as the portal shows it: the stored state plus what the doctor still has to look at."""

    session: VoiceSession
    warnings: List[TranscriptWarning]
    blocking: List[ReviewIssue]
    detected_language: Optional[Language] = None
    ready_for_review: bool


def view_of(session: VoiceSession) -> VoiceSessionView:
    blocking = session.blocking_issues()

    return VoiceSessionView(
        session=session,
        warnings=session.warnings(),
        blocking=blocking,
        detected_language=session.detected_language(),
        ready_for_review=session.status in (VoiceStatus.CLOSED,) and not blocking,
    )


class PartialText(DomainModel):
    """A not-yet-final recognition result, shown to the doctor and then forgotten: never stored, never used."""

    text: str = Field(repr=False)
    start_ms: int = Field(ge=0)
    speaker_label: Optional[str] = Field(default=None, pattern=_LABEL.pattern)


class AudioAck(DomainModel):
    """The answer to one audio chunk."""

    chunk_seq: int = Field(ge=1)
    session_revision: int = Field(ge=1)
    new_segments: List[VoiceSegment]
    partials: List[PartialText] = Field(default_factory=list)
    rejected: int = Field(default=0, ge=0)  # results the provider sent that were not usable (and were dropped)
    # What the server has received of the recording so far, so the page can show that the audio it sent arrived whole: the number of bytes and the
    # SHA-256 of all the audio in order. Computed as the audio passes; the audio itself is not kept. A fingerprint of the audio, not of anyone.
    received_bytes: int = Field(default=0, ge=0)
    received_sha256: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{64}$")


# --- the recording stage and the transcription stage ---------------------------------------------------------------------------


class RecordingState(str, Enum):
    """Where the COMPLETE recording of a session is on the server. (RECORDING and RECORDED happen in the browser, before anything is uploaded.)"""

    NONE = "none"                      # nothing is held
    RECEIVING = "receiving"            # chunks are being uploaded (UPLOADING)
    READY = "ready"                    # complete and checked (READY_FOR_TRANSCRIPTION)
    TRANSCRIBING = "transcribing"      # the recogniser is working on it (TRANSCRIBING)
    TRANSCRIBED = "transcribed"        # the transcript was made and stored (TRANSCRIPT_REVIEW)


class TranscriptionPhase(str, Enum):
    IDLE = "idle"
    RUNNING = "running"
    FAILED = "failed"                  # the recording is still held, READY: it can be tried again
    DONE = "done"
    NO_SPEECH = "no_speech"            # the recogniser answered but found no speech; NOT a transcript


_WORD = r"^[a-z0-9_]{1,40}$"
_PIPELINE = {
    RecordingState.RECEIVING: "UPLOADING",
    RecordingState.READY: "READY_FOR_TRANSCRIPTION",
    RecordingState.TRANSCRIBING: "TRANSCRIBING",
    RecordingState.TRANSCRIBED: "TRANSCRIPT_REVIEW",
}


class TranscriptionFailure(DomainModel):
    """Why the last transcription did not finish: which layer of the pipeline, a short code, a sentence, and a few numbers. No audio, no text, no credential."""

    layer: str = Field(pattern=_WORD)
    code: str = Field(pattern=_WORD)
    message: str = Field(max_length=400)
    retryable: bool
    detail: Dict[str, Any] = Field(default_factory=dict)
    attempt: int = Field(ge=1)


class TranscriptionProgress(DomainModel):
    phase: TranscriptionPhase = TranscriptionPhase.IDLE
    attempts: int = Field(default=0, ge=0)
    stage: Optional[str] = Field(default=None, pattern=_WORD)
    counts: Dict[str, int] = Field(default_factory=dict)
    elapsed_ms: Optional[int] = Field(default=None, ge=0)
    segments_added: int = Field(default=0, ge=0)
    failure: Optional[TranscriptionFailure] = None
    provider: Optional[str] = Field(default=None, pattern=_NAME.pattern)
    model: Optional[str] = Field(default=None, pattern=_NAME.pattern)


class RecordingStatus(DomainModel):
    """The complete recording of a session as the server holds it: facts only (never the audio)."""

    session_id: str
    state: RecordingState = RecordingState.NONE
    pipeline: Optional[str] = None
    chunks: int = Field(default=0, ge=0)
    bytes: int = Field(default=0, ge=0)
    duration_ms: int = Field(default=0, ge=0)
    sha256: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    sample_rate_hz: int = 16_000
    encoding: str = "pcm_s16le"
    channels: int = 1
    peak_percent: Optional[int] = Field(default=None, ge=0, le=100)
    audio_held: bool = False
    max_bytes: int = Field(ge=1)
    max_duration_ms: int = Field(ge=1)
    min_duration_ms: int = Field(ge=1)
    expires_in_seconds: Optional[int] = Field(default=None, ge=0)
    transcription: TranscriptionProgress = Field(default_factory=TranscriptionProgress)


def pipeline_of(state: RecordingState) -> Optional[str]:
    return _PIPELINE.get(state)


class CompleteRecordingRequest(DomainModel):
    """The browser's statement of what it sent, which the server checks against what it holds. ``sha256`` (of all the audio in order) is optional."""

    chunks: int = Field(ge=1, le=100_000)
    bytes: int = Field(ge=2)
    sha256: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{64}$")


# --- requests (the contract with the portal) -------------------------------------------------------------------------------------


class CreateVoiceSessionRequest(DomainModel):
    """Open a session for one patient. Identity (tenant, doctor) comes from the token, never from the body."""

    patient_ref: Ref
    encounter_ref: Optional[Ref] = None
    language: Language = Language.AUTO
    dialect_hint: Optional[ArabicDialect] = None


class CorrectSegmentRequest(DomainModel):
    base_revision: int = Field(ge=1)
    seq: int = Field(ge=1)
    text: str = Field(repr=False)
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)
    # true: the doctor listened and the segment is not speech (``text`` is then ignored: the recognised wording is kept, for the record).
    # Sending the recognised wording back with ``not_speech`` false undoes it.
    not_speech: bool = False

    @field_validator("text")
    @classmethod
    def _text_ok(cls, v: str) -> str:
        return clean_text(v)


class AcknowledgeSegmentsRequest(DomainModel):
    base_revision: int = Field(ge=1)
    seqs: List[int] = Field(min_length=1, max_length=MAX_SEGMENTS)

    @field_validator("seqs")
    @classmethod
    def _seqs_ok(cls, v: List[int]) -> List[int]:
        if any(n < 1 for n in v) or len(set(v)) != len(v):
            raise ValueError("segment numbers are positive and listed once")

        return v


class ConfirmSpeakersRequest(DomainModel):
    """Who the voices are (``roles``, by label) and, for single segments, who spoke them (``segments``, by segment number). Either or both."""

    base_revision: int = Field(ge=1)
    roles: Dict[str, Speaker] = Field(default_factory=dict, max_length=MAX_SPEAKERS)
    segments: Dict[int, Speaker] = Field(default_factory=dict, max_length=MAX_SEGMENTS)

    @model_validator(mode="after")
    def _something_to_confirm(self) -> "ConfirmSpeakersRequest":
        if not self.roles and not self.segments:
            raise ValueError("give the role of at least one speaker or one segment")

        if any(n < 1 for n in self.segments):
            raise ValueError("segment numbers are positive")

        return self

    @field_validator("roles")
    @classmethod
    def _labels_ok(cls, v: Dict[str, Speaker]) -> Dict[str, Speaker]:
        if not all(_LABEL.match(label) for label in v):
            raise ValueError("a speaker label has characters a label does not have")

        return v


class CreateNoteFromVoiceRequest(DomainModel):
    """Make a note DRAFT from a reviewed session. The note workflow decides everything else, and the doctor still has to approve it."""

    base_revision: int = Field(ge=1)
    output_language: Optional[OutputLanguage] = None
    clinical_context: Optional[ClinicalContext] = None


class VoiceDecisionRequest(DomainModel):
    """Close, review, reopen or cancel. ``base_revision`` is the revision of the session the doctor was looking at."""

    base_revision: int = Field(ge=1)
    reason: Optional[str] = Field(default=None, max_length=MAX_REASON_CHARS, repr=False)
