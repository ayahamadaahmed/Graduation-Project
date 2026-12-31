"""Vendor-neutral speech transcription intake.

No audio processing or network calls are performed here.

Trust boundary
--------------
A diarization label such as ``speaker_0`` is NOT a medical role and NOT a
personal identity. A role is attached to a segment only through
``verified_speaker_roles``, which MUST be produced by the trusted backend after
the clinician has confirmed who spoke. This module cannot verify that
provenance, but it does refuse a confirmation that does not match the
transcript it is applied to, and it never guesses a role.
"""

from __future__ import annotations

from typing import Any, Mapping

from pydantic import (
    Field,
    field_validator,
    model_validator,
)

from medscribe.domain.base import DomainModel

from medscribe.domain.consultation import (
    ConsultationInput,
    TranscriptSegmentIn,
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
    MAX_TRANSCRIPT_CHARS,
    Ref,
)


class STTUtterance(DomainModel):
    """One finalized STT utterance."""

    text: str = Field(
        max_length=MAX_SEGMENT_CHARS,
        repr=False,
    )

    speaker_id: str | None = Field(
        default=None,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )

    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)

    asr_confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
    )

    @field_validator("speaker_id", mode="before")
    @classmethod
    def normalize_numeric_speaker_id(
        cls,
        value: Any,
    ) -> Any:
        """Accept integer diarization labels (0, 1, ...) as strings.

        Booleans and negative numbers are rejected. The character whitelist
        on the field still applies afterwards, so labels cannot carry
        whitespace, quotes or control characters into prompts or logs.
        """

        if isinstance(value, bool):
            raise ValueError(
                "speaker_id must be a string or integer"
            )

        if isinstance(value, int):
            if value < 0:
                raise ValueError(
                    "speaker_id must not be negative"
                )

            return str(value)

        return value

    @field_validator("text")
    @classmethod
    def reject_empty(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError(
                "STT segment contains NUL characters"
            )

        if not value.strip():
            raise ValueError(
                "STT segment is empty"
            )
        return value

    @model_validator(mode="after")
    def validate_timing(self):
        if self.end_ms < self.start_ms:
            raise ValueError(
                "STT segment has invalid timestamps"
            )
        return self


class FinalSTTTranscript(DomainModel):
    """Final transcript ready for clinical processing."""

    utterances: list[STTUtterance] = Field(
        min_length=1,
        max_length=MAX_SEGMENTS,
    )

    language: Language = Language.AUTO

    @model_validator(mode="after")
    def validate_transcript(self):
        total_chars = sum(
            len(item.text)
            for item in self.utterances
        )

        if total_chars > MAX_TRANSCRIPT_CHARS:
            raise ValueError(
                "STT transcript exceeds maximum size"
            )

        starts = [
            item.start_ms
            for item in self.utterances
        ]

        if starts != sorted(starts):
            raise ValueError(
                "STT utterances must be ordered by start time"
            )

        return self

    def speaker_ids(self) -> frozenset[str]:
        """Diarization labels that actually occur in this transcript."""

        return frozenset(
            item.speaker_id
            for item in self.utterances
            if item.speaker_id is not None
        )


def _validated_roles(
    transcript: FinalSTTTranscript,
    verified_speaker_roles: Mapping[Any, Any] | None,
) -> dict[str, Speaker]:
    """Check a clinician-confirmed role mapping against this transcript.

    Rejects (with PHI-free typed errors):
    * a role value that is not a known ``Speaker``;
    * a mapping that names speakers not present in the transcript, which
      indicates the confirmation belongs to a different recording or is stale.

    A partial mapping is allowed: unmapped speakers stay ``unknown``.
    """

    if not verified_speaker_roles:
        return {}

    if not isinstance(verified_speaker_roles, Mapping):
        raise InvalidConsultationInput(
            ErrorCode.INVALID_INPUT,
            "Speaker role confirmation must be a mapping",
        )

    try:
        confirmed = {
            str(speaker_id): Speaker(role)
            for speaker_id, role
            in verified_speaker_roles.items()
        }

    except (ValueError, TypeError):
        raise InvalidConsultationInput(
            ErrorCode.INVALID_INPUT,
            "Speaker role confirmation contains an invalid role",
        ) from None

    unmatched = (
        set(confirmed) - transcript.speaker_ids()
    )

    if unmatched:
        raise InvalidConsultationInput(
            ErrorCode.INVALID_INPUT,
            "Speaker role confirmation refers to "
            f"{len(unmatched)} speaker(s) "
            "not present in the transcript",
        )

    return confirmed


def build_consultation_from_stt(
    transcript: FinalSTTTranscript,
    *,
    tenant_id: Ref,
    doctor_ref: Ref,
    provider_ref: Ref | None = None,
    patient_ref: Ref | None = None,
    encounter_ref: Ref | None = None,
    verified_speaker_roles: Mapping[
        str, Speaker
    ] | None = None,
) -> ConsultationInput:
    """Convert final STT output to the Clinical Notes contract.

    verified_speaker_roles MUST be supplied by a
    trusted backend after clinician confirmation.

    Never trust unchecked browser speaker-role mappings.
    """

    role_map = _validated_roles(
        transcript,
        verified_speaker_roles,
    )

    segments = [
        TranscriptSegmentIn(
            text=utterance.text,
            speaker=(
                role_map.get(
                    utterance.speaker_id,
                    Speaker.UNKNOWN,
                )
                if utterance.speaker_id
                else Speaker.UNKNOWN
            ),
            start_ms=utterance.start_ms,
            end_ms=utterance.end_ms,
            asr_confidence=utterance.asr_confidence,
        )
        for utterance in transcript.utterances
    ]

    return ConsultationInput(
        tenant_id=tenant_id,
        doctor_ref=doctor_ref,
        provider_ref=provider_ref,
        patient_ref=patient_ref,
        encounter_ref=encounter_ref,
        language=transcript.language,
        segments=segments,
    )