
"""Process consultation transcripts into numbered segments.

Preserves original medical content and does not guess speakers.
"""

from __future__ import annotations

import re

from medscribe.domain.consultation import (
    ConsultationInput,
    ProcessedTranscript,
    TranscriptSegment,
)

from medscribe.domain.enums import (
    ErrorCode,
    Language,
    Speaker,
)

from medscribe.domain.errors import (
    InvalidConsultationInput,
)

from medscribe.domain.types import (
    MAX_SEGMENT_CHARS,
    MAX_SEGMENTS,
)


# Recognized speaker prefixes
_SPEAKER_LINE = re.compile(
    r"^\s*(Doctor|Dr\.?|Physician|Patient|"
    r"دكتور|الدكتور|طبيب|الطبيب|"
    r"مريض|المريض)\s*[:：]\s*(.*)$",
    re.IGNORECASE,
)

_DOCTOR_LABELS = {
    "doctor",
    "dr",
    "dr.",
    "physician",
    "دكتور",
    "الدكتور",
    "طبيب",
    "الطبيب",
}

_ARABIC_LETTER = re.compile(
    r"[\u0621-\u063A\u0641-\u064A]"
)

_LATIN_LETTER = re.compile(
    r"[A-Za-z]"
)


def _language_of(text: str) -> Language:
    """Detect Arabic, English or mixed-script text."""

    arabic = len(
        _ARABIC_LETTER.findall(text)
    )

    latin = len(
        _LATIN_LETTER.findall(text)
    )

    if arabic and latin:
        return Language.MIXED

    if arabic:
        return Language.AR

    return Language.EN


def _speaker_and_text(
    line: str,
) -> tuple[Speaker, str]:
    """Extract explicit speaker labels."""

    match = _SPEAKER_LINE.match(line)

    if not match:
        return (
            Speaker.UNKNOWN,
            line.strip(),
        )

    label, text = match.groups()

    label = label.lower()

    if label in _DOCTOR_LABELS:
        speaker = Speaker.DOCTOR
    else:
        speaker = Speaker.PATIENT

    return speaker, text.strip()


def _bounded_chunks(text: str):
    """Split long text without silently truncating content."""

    while text:

        if len(text) <= MAX_SEGMENT_CHARS:
            yield text
            return

        boundary = text.rfind(
            " ",
            0,
            MAX_SEGMENT_CHARS + 1,
        )

        if boundary < MAX_SEGMENT_CHARS // 2:
            boundary = MAX_SEGMENT_CHARS

        chunk = text[:boundary]
        text = text[boundary:]

        if chunk.strip():
            yield chunk.strip()

        text = text.strip()


def process_consultation(
    request: ConsultationInput,
) -> ProcessedTranscript:
    """Convert consultation input into structured segments."""

    segments: list[TranscriptSegment] = []

    # Case 1: Already segmented input from STT
    if request.segments is not None:

        for part in request.segments:

            segments.append(
                TranscriptSegment(
                    id=len(segments) + 1,
                    text=part.text,
                    speaker=part.speaker,
                    speaker_inferred=part.speaker_inferred,
                    speaker_confidence=part.speaker_confidence,
                    start_ms=part.start_ms,
                    end_ms=part.end_ms,
                    asr_confidence=part.asr_confidence,
                )
            )

    # Case 2: Plain text transcript
    else:

        for line in (
            request.transcript or ""
        ).splitlines():

            if not line.strip():
                continue

            speaker, utterance = (
                _speaker_and_text(line)
            )

            if not utterance:
                raise InvalidConsultationInput(
                    ErrorCode.INVALID_INPUT,
                    "A transcript segment has no content",
                )

            for chunk in _bounded_chunks(
                utterance
            ):

                segments.append(
                    TranscriptSegment(
                        id=len(segments) + 1,
                        text=chunk,
                        speaker=speaker,
                        speaker_inferred=False,
                    )
                )

                if len(segments) > MAX_SEGMENTS:
                    raise InvalidConsultationInput(
                        ErrorCode.INVALID_INPUT,
                        "Too many transcript segments",
                    )

    # Check empty input
    if not segments:
        raise InvalidConsultationInput(
            ErrorCode.EMPTY_TRANSCRIPT,
            "Transcript is empty",
        )

    # Resolve language
    language = request.language

    if language is Language.AUTO:

        language = _language_of(
            "\n".join(
                s.text for s in segments
            )
        )

    return ProcessedTranscript(
        segments=segments,
        detected_language=language,
        dialect_hint=request.dialect_hint,
    )
