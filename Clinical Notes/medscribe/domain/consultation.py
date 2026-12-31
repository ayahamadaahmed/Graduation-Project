"""Input contracts: what the agent accepts, and the processed transcript form.

Everything in a consultation (transcript text, clinical context) is UNTRUSTED
input. It is data to be analysed, never instructions to be followed.
"""
from __future__ import annotations

import hashlib
from typing import Annotated, List, Optional

from pydantic import Field, StringConstraints, field_validator, model_validator

from .base import DomainModel
from .enums import ArabicDialect, Language, OutputLanguage, Speaker
from .types import (
    MAX_CONTEXT_CHARS,
    MAX_SEGMENT_CHARS,
    MAX_SEGMENTS,
    MAX_TRANSCRIPT_CHARS,
    Ref,
)

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def _clean(value: str) -> str:
    """Strip, and reject NUL bytes. Never echoes the value in the error."""
    if "\x00" in value:
        raise ValueError("text contains NUL characters")
    return value.strip()


class ClinicalContext(DomainModel):
    """Optional background supplied by the backend (e.g. from the chart).

    Policy: context may help *interpret* the transcript (for example to
    disambiguate a drug name) but must never be the sole source of a note
    statement. Every statement needs evidence from the transcript itself.
    """

    free_text: Optional[str] = Field(default=None, max_length=MAX_CONTEXT_CHARS, repr=False)
    known_medications: List[ShortText] = Field(default_factory=list, max_length=100, repr=False)
    known_allergies: List[ShortText] = Field(default_factory=list, max_length=100, repr=False)

    @field_validator("free_text")
    @classmethod
    def _clean_free_text(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = _clean(v)
        return v or None


class TranscriptSegmentIn(DomainModel):
    """One utterance of a pre-segmented transcript (e.g. diarized STT output)."""

    text: str = Field(max_length=MAX_SEGMENT_CHARS, repr=False)
    speaker: Speaker = Speaker.UNKNOWN
    start_ms: Optional[int] = Field(default=None, ge=0)
    end_ms: Optional[int] = Field(default=None, ge=0)
    asr_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    # The speaker was identified automatically (medscribe.core.speaker_resolution), not confirmed by a clinician, with this confidence. It can only
    # make a role WEAKER than a supplied one: grounding lets an inferred doctor support clinician-only content only at high confidence.
    speaker_inferred: bool = False
    speaker_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, v: str) -> str:
        v = _clean(v)
        if not v:
            raise ValueError("segment text is empty")
        return v

    @model_validator(mode="after")
    def _times_ordered(self) -> "TranscriptSegmentIn":
        if self.start_ms is not None and self.end_ms is not None and self.end_ms < self.start_ms:
            raise ValueError("end_ms is before start_ms")
        if (self.speaker_confidence is not None) != self.speaker_inferred:
            raise ValueError("a speaker confidence goes with an automatically identified speaker, and only with it")
        return self


class ConsultationInput(DomainModel):
    """Request to generate a SOAP note draft.

    Provide exactly one of ``transcript`` (plain text) or ``segments``
    (speaker-labelled utterances). Only ``tenant_id`` is mandatory; the other
    references are carried through unchanged and are required later, at
    persistence time, by the EHR integration contract.
    """

    tenant_id: Ref
    provider_ref: Optional[Ref] = None
    patient_ref: Optional[Ref] = None
    doctor_ref: Optional[Ref] = None
    encounter_ref: Optional[Ref] = None

    language: Language = Language.AUTO
    dialect_hint: Optional[ArabicDialect] = None
    # None = follow the dominant consultation language (resolved by the processor).
    output_language: Optional[OutputLanguage] = None

    transcript: Optional[str] = Field(default=None, repr=False)
    segments: Optional[List[TranscriptSegmentIn]] = Field(
        default=None, max_length=MAX_SEGMENTS, repr=False
    )
    clinical_context: Optional[ClinicalContext] = None

    @field_validator("transcript")
    @classmethod
    def _transcript_clean(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = _clean(v)
        if not v:
            raise ValueError("transcript is empty")
        if len(v) > MAX_TRANSCRIPT_CHARS:
            raise ValueError("transcript exceeds the maximum allowed length")
        return v

    @model_validator(mode="after")
    def _exactly_one_source(self) -> "ConsultationInput":
        has_text = self.transcript is not None
        has_segments = self.segments is not None
        if has_text == has_segments:
            raise ValueError("provide exactly one of 'transcript' or 'segments'")
        if has_segments:
            if len(self.segments or []) == 0:
                raise ValueError("segments is empty")
            total = sum(len(s.text) for s in self.segments or [])
            if total > MAX_TRANSCRIPT_CHARS:
                raise ValueError("transcript exceeds the maximum allowed length")
        return self


class TranscriptSegment(DomainModel):
    """A numbered utterance. ``id`` is what evidence references point to."""

    id: int = Field(ge=1)
    text: str = Field(min_length=1, max_length=MAX_SEGMENT_CHARS, repr=False)
    speaker: Speaker = Speaker.UNKNOWN
    speaker_inferred: bool = False  # True when the label was guessed, not supplied
    speaker_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)  # how sure the automatic resolution was (inferred only)
    start_ms: Optional[int] = Field(default=None, ge=0)
    end_ms: Optional[int] = Field(default=None, ge=0)
    asr_confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class ProcessedTranscript(DomainModel):
    """Transcript after input processing: numbered segments, resolved language.

    ``text`` is stored as originally written. Normalization (Arabic diacritics,
    digit forms, ...) is applied only when *matching* evidence, so the doctor
    always reviews the real transcript.
    """

    segments: List[TranscriptSegment] = Field(min_length=1, max_length=MAX_SEGMENTS)
    detected_language: Language
    dialect_hint: Optional[ArabicDialect] = None

    @field_validator("detected_language")
    @classmethod
    def _resolved(cls, v: Language) -> Language:
        if v is Language.AUTO:
            raise ValueError("detected_language must be resolved (not 'auto')")
        return v

    @model_validator(mode="after")
    def _ids_consecutive(self) -> "ProcessedTranscript":
        for expected, seg in enumerate(self.segments, start=1):
            if seg.id != expected:
                raise ValueError("segment ids must be consecutive starting at 1")
        return self

    def segment_ids(self) -> set[int]:
        return {s.id for s in self.segments}

    def canonical_text(self) -> str:
        # an automatically identified speaker is marked, so the hash says the role was inferred (a supplied role reads exactly as before)
        return "\n".join(f"{s.id}|{s.speaker.value}{'~' if s.speaker_inferred else ''}|{s.text}" for s in self.segments)

    def sha256(self) -> str:
        """Integrity hash tying a note to the exact transcript it came from."""
        return hashlib.sha256(self.canonical_text().encode("utf-8")).hexdigest()
