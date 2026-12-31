"""NoteGenerator: one consultation in, one reviewable draft out.

Pipeline (every stage after the LLM call is deterministic):

    ConsultationInput
      -> process_consultation      numbered segments, language, no guessed speakers
      -> ClinicalExtractor         LLM proposes statements; each one is grounded
      -> assemble_soap             places statements, merges duplicates, flags
      -> validate_note             final safety pass, one ValidationReport
      -> NoteDraft                 version 1, status ``draft``, authored by the AI

The generator never approves anything and never writes to a database: the
backend receives the draft and owns authorization, approval and persistence.
Stage latencies are measured with a monotonic clock; token counts are left
empty because this layer cannot see them.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable

from medscribe.core.attribution_review import review_items
from medscribe.core.clinical_extractor import PROMPT_VERSION, ClinicalExtractor
from medscribe.core.input_processor import process_consultation
from medscribe.core.soap_assembler import assemble_soap
from medscribe.core.validator import DEFAULT_LOW_ASR_CONFIDENCE, validate_note
from medscribe.domain.consultation import (
    ClinicalContext,
    ConsultationInput,
    ProcessedTranscript,
)
from medscribe.domain.enums import (
    FlagSeverity,
    FlagType,
    NoteStatus,
    OutputLanguage,
    ReviewAction,
    Speaker,
)
from medscribe.domain.review import (
    Author,
    GenerationMetadata,
    NoteDraft,
    NoteVersion,
    ReviewEvent,
)
from medscribe.domain.validation import ValidationFlag

DEFAULT_PROMPT_VERSION = PROMPT_VERSION

_ARABIC = re.compile(
    "[\N{ARABIC LETTER HAMZA}-\N{ARABIC LETTER GHAIN}"
    "\N{ARABIC LETTER FEH}-\N{ARABIC LETTER YEH}]"
)
_LATIN = re.compile(r"[A-Za-z]")

_CONFIRMED_ROLES = frozenset({Speaker.DOCTOR, Speaker.PATIENT})


@dataclass(frozen=True)
class GenerationResult:
    """The draft plus counters useful for monitoring and real-model testing."""

    draft: NoteDraft
    statements_received: int
    statements_withheld: int
    statements_unplaced: int
    duplicates_merged: int

@dataclass(frozen=True)
class _Source:
    """References copied unchanged onto the draft. Never invented."""

    tenant_id: str
    provider_ref: str | None
    patient_ref: str | None
    doctor_ref: str | None
    encounter_ref: str | None


def resolve_output_language(
    request: ConsultationInput, transcript: ProcessedTranscript
) -> OutputLanguage:
    """Explicit choice wins; otherwise follow the dominant script."""

    if request.output_language is not None:
        return request.output_language

    text = "\n".join(segment.text for segment in transcript.segments)
    arabic = len(_ARABIC.findall(text))
    latin = len(_LATIN.findall(text))

    return OutputLanguage.AR if arabic > latin else OutputLanguage.EN


def _speaker_role_flag(transcript: ProcessedTranscript) -> ValidationFlag | None:
    unconfirmed = [
        s for s in transcript.segments if s.speaker not in _CONFIRMED_ROLES
    ]
    inferred = sum(1 for s in transcript.segments if s.speaker_inferred)

    if not unconfirmed:
        return None if not inferred else ValidationFlag(
            flag_id="flg_gen_002",
            type=FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
            severity=FlagSeverity.INFO,
            message=(
                f"The speaker of {inferred} of {len(transcript.segments)} transcript segments was identified automatically from the voices "
                "(not confirmed by a clinician)."
            ),
        )

    total = len(transcript.segments)

    return ValidationFlag(
        flag_id="flg_gen_001",
        type=FlagType.SOURCE_ATTRIBUTION_UNCERTAIN,
        severity=FlagSeverity.WARNING,
        message=(
            f"The speaker role is not confirmed for {len(unconfirmed)} of "
            f"{total} transcript segments"
            + (f" ({inferred} other(s) identified automatically from the voices)" if inferred else "")
            + ". Statements from them are marked "
            "unclear, and assessment or plan items from them are not "
            "included. Confirm the speakers and regenerate if needed."
        ),
        segment_ids=[s.id for s in unconfirmed][:20],
    )


class NoteGenerator:

    def __init__(
        self,
        extractor: ClinicalExtractor,
        *,
        prompt_version: str = DEFAULT_PROMPT_VERSION,
        provider: str | None = None,
        model_name: str | None = None,
        low_asr_confidence: float = DEFAULT_LOW_ASR_CONFIDENCE,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        self._extractor = extractor
        self._prompt_version = prompt_version
        self._provider = provider
        self._model_name = model_name
        self._low_asr_confidence = low_asr_confidence
        self._clock = clock

    @property
    def low_asr_confidence(self) -> float:
        return self._low_asr_confidence

    async def generate(self, request: ConsultationInput) -> GenerationResult:
        """Run the whole pipeline.

        Raises ``InvalidConsultationInput`` (bad input, before any LLM call)
        or ``LLMError`` (provider failure or unusable output). Both carry
        PHI-free messages. No draft exists unless every stage succeeded.
        """

        start = self._clock()

        transcript = process_consultation(request)
        after_input = self._clock()

        return await self._run(
            transcript=transcript,
            source=_Source(
                tenant_id=request.tenant_id,
                provider_ref=request.provider_ref,
                patient_ref=request.patient_ref,
                doctor_ref=request.doctor_ref,
                encounter_ref=request.encounter_ref,
            ),
            clinical_context=request.clinical_context,
            output_language=resolve_output_language(request, transcript),
            start=start,
            after_input=after_input,
        )

    async def regenerate(
        self,
        draft: NoteDraft,
        *,
        clinical_context: ClinicalContext | None = None,
        transcript: ProcessedTranscript | None = None,
    ) -> GenerationResult:
        """Generate a new draft from the transcript stored on ``draft``.

        The stored transcript, references and output language are reused
        unchanged, so the new draft carries the same transcript hash. The
        original chart context is not stored on a draft, so the caller passes
        it again. Nothing from the old note's versions or edits is reused.

        ``transcript``: the same transcript with the doctor's speaker
        corrections (``ReviewService.correct_speakers``) -- the same segments
        and words; only who spoke some of them differs, so the hash changes.
        """

        if transcript is not None and [(s.id, s.text) for s in transcript.segments] != [(s.id, s.text) for s in draft.transcript.segments]:
            raise ValueError("a corrected transcript keeps every segment and word of the draft's own")

        start = self._clock()
        after_input = self._clock()  # nothing to process: the transcript exists

        return await self._run(
            transcript=draft.transcript if transcript is None else transcript,
            source=_Source(
                tenant_id=draft.tenant_id,
                provider_ref=draft.provider_ref,
                patient_ref=draft.patient_ref,
                doctor_ref=draft.doctor_ref,
                encounter_ref=draft.encounter_ref,
            ),
            clinical_context=clinical_context,
            output_language=draft.output_language,
            start=start,
            after_input=after_input,
        )

    async def _run(
        self,
        *,
        transcript: ProcessedTranscript,
        source: _Source,
        clinical_context: ClinicalContext | None,
        output_language: OutputLanguage,
        start: float,
        after_input: float,
    ) -> GenerationResult:
        clock = self._clock

        extraction = await self._extractor.extract(
            transcript, statement_language=output_language
        )
        after_extraction = clock()
        # which provider and model gave the answer that was KEPT (medscribe.ports.llm); a scripted model reports nothing
        answered = getattr(extraction, "answered", None)
        provider, model_name = answered if answered is not None else (self._provider, self._model_name)

        assembly = assemble_soap(extraction, output_language=output_language)
        after_assembly = clock()

        carried = list(assembly.flags)
        role_flag = _speaker_role_flag(transcript)

        if role_flag is not None:
            carried.append(role_flag)

        # the clinically important statements whose speaker could not be established: blocking review items (medscribe.core.attribution_review)
        carried.extend(review_items(extraction.issues, assembly.soap, transcript))

        report = validate_note(
            assembly.soap,
            transcript,
            context=clinical_context,
            carried_flags=carried,
            low_asr_confidence=self._low_asr_confidence,
        )
        end = clock()

        ai = Author(kind="ai")
        draft = NoteDraft(
            tenant_id=source.tenant_id,
            provider_ref=source.provider_ref,
            patient_ref=source.patient_ref,
            doctor_ref=source.doctor_ref,
            encounter_ref=source.encounter_ref,
            status=NoteStatus.DRAFT,
            output_language=output_language,
            transcript=transcript,
            transcript_sha256=transcript.sha256(),
            versions=[
                NoteVersion(
                    version=1,
                    soap=assembly.soap,
                    validation=report,
                    author=ai,
                )
            ],
            review_events=[
                ReviewEvent(
                    action=ReviewAction.GENERATED,
                    actor=ai,
                    from_status=None,
                    to_status=NoteStatus.DRAFT,
                    version=1,
                )
            ],
            generation=GenerationMetadata(
                model_name=model_name,
                provider=provider,
                prompt_version=self._prompt_version,
                llm_calls=extraction.attempts,
                repair_retries=max(extraction.attempts - 1, 0),
                stage_latency_ms={
                    "input": round((after_input - start) * 1000, 2),
                    "extraction": round((after_extraction - after_input) * 1000, 2),
                    "assembly": round((after_assembly - after_extraction) * 1000, 2),
                    "validation": round((end - after_assembly) * 1000, 2),
                    "total": round((end - start) * 1000, 2),
                },
            ),
        )

        return GenerationResult(
            draft=draft,
            statements_received=extraction.statements_received,
            statements_withheld=extraction.statements_withheld,
            statements_unplaced=len(assembly.unplaced),
            duplicates_merged=assembly.duplicates_merged,
        )