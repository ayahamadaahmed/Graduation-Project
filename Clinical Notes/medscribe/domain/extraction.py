"""Extraction contract: the structured output the LLM must produce.

The LLM never writes the SOAP note. It emits *statements*, each tagged with who
said it and grounded in transcript evidence. The SOAP note is then assembled
deterministically from these statements.
"""
from __future__ import annotations

from typing import ClassVar, List, Optional

from pydantic import Field, field_validator, model_validator

from .base import DomainModel
from .enums import MedicationContext, SourceType, StatementCategory
from .types import MAX_QUOTE_CHARS, MAX_STATEMENT_CHARS

MEDICATION_CATEGORIES = frozenset(
    {StatementCategory.CURRENT_MEDICATION, StatementCategory.PLANNED_MEDICATION}
)


class EvidenceRef(DomainModel):
    """Pointer to the transcript text supporting a statement."""

    segment_ids: List[int] = Field(min_length=1, max_length=20)
    quote: str = Field(min_length=1, max_length=MAX_QUOTE_CHARS, repr=False)

    @field_validator("segment_ids")
    @classmethod
    def _positive_ids(cls, v: List[int]) -> List[int]:
        if any(i < 1 for i in v):
            raise ValueError("segment ids start at 1")
        return v

    @field_validator("quote")
    @classmethod
    def _quote_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("quote is blank")
        return v


class MedicationMention(DomainModel):
    """Medication details exactly as spoken. Never completed or "corrected".

    Fields are strings on purpose: ``"500 mg"`` or ``"٥٠٠ مجم"`` are preserved
    verbatim so the validator can compare them against the transcript.
    """

    name: str = Field(min_length=1, max_length=200, repr=False)
    dose: Optional[str] = Field(default=None, max_length=100, repr=False)
    route: Optional[str] = Field(default=None, max_length=100, repr=False)
    frequency: Optional[str] = Field(default=None, max_length=100, repr=False)
    duration: Optional[str] = Field(default=None, max_length=100, repr=False)
    context: MedicationContext = MedicationContext.DISCUSSED


class VitalSignReading(DomainModel):
    """A vital sign exactly as stated, e.g. name='BP', value='140/90', unit='mmHg'."""

    name: str = Field(min_length=1, max_length=100, repr=False)
    value: str = Field(min_length=1, max_length=50, repr=False)
    unit: Optional[str] = Field(default=None, max_length=30, repr=False)


class ExtractedStatement(DomainModel):
    """One clinical statement supported by the consultation."""

    # Extraction output may not claim clinician edits; SOAPItem relaxes this.
    ALLOW_CLINICIAN_EDIT: ClassVar[bool] = False

    text: str = Field(min_length=1, max_length=MAX_STATEMENT_CHARS, repr=False)
    category: StatementCategory
    source_type: SourceType
    evidence: List[EvidenceRef] = Field(default_factory=list, max_length=10)
    medication: Optional[MedicationMention] = None
    vital: Optional[VitalSignReading] = None
    uncertain: bool = False
    uncertainty_note: Optional[str] = Field(default=None, max_length=300, repr=False)

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("statement text is blank")
        return v

    @model_validator(mode="after")
    def _consistency(self) -> "ExtractedStatement":
        is_edit = self.source_type is SourceType.CLINICIAN_EDIT
        if is_edit and not self.ALLOW_CLINICIAN_EDIT:
            raise ValueError("source_type 'clinician_edit' is not allowed in extraction output")
        if not is_edit and not self.evidence:
            raise ValueError("a statement needs at least one evidence reference")
        if self.medication is not None and self.category not in MEDICATION_CATEGORIES:
            raise ValueError("'medication' is only valid for medication categories")
        if self.vital is not None and self.category is not StatementCategory.VITAL_SIGN:
            raise ValueError("'vital' is only valid for the vital_sign category")
        if self.uncertainty_note and not self.uncertain:
            raise ValueError("uncertainty_note requires uncertain=true")
        return self


class ClinicalExtraction(DomainModel):
    """Full LLM output for one consultation.

    An empty ``statements`` list is valid (a consultation with no clinical
    content); the assembler then reports every SOAP field as not documented.
    """

    statements: List[ExtractedStatement] = Field(default_factory=list, max_length=300)
    # Transcript quality problems the model noticed (garbled drug names, cut-off audio...).
    transcript_concerns: List[str] = Field(default_factory=list, max_length=20)

    @field_validator("transcript_concerns")
    @classmethod
    def _concerns_bounded(cls, v: List[str]) -> List[str]:
        cleaned = [c.strip() for c in v if c.strip()]
        if any(len(c) > 300 for c in cleaned):
            raise ValueError("a transcript concern is too long")
        return cleaned
