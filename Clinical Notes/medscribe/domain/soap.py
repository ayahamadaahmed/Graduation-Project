"""SOAP note schema.

Structural safety rules enforced by the schema itself (not only by prompts):

* Every item sits in a field that matches its category.
* Objective accepts only clinician-sourced items (patient-reported values are
  Subjective), so patient reports and doctor observations cannot be mixed up.
* Assessment and Plan accept only items the clinician stated (or the reviewing
  clinician added), so the system cannot place its own diagnosis or plan there.
* Missing information is explicit: ``not_documented`` is derived from empty
  fields and cannot be forged or forgotten.
"""
from __future__ import annotations

from typing import ClassVar, Dict, FrozenSet, List, Optional

from pydantic import Field, computed_field, model_validator

from .base import DomainModel
from .enums import OutputLanguage, SourceType, StatementCategory
from .extraction import ExtractedStatement
from .types import new_id

C = StatementCategory
S = SourceType

_CLINICIAN_SOURCES = frozenset({S.CLINICIAN_STATED, S.CLINICIAN_EDIT})


class SOAPItem(ExtractedStatement):
    """A statement placed in the note. Same contract as extraction, plus an id,
    and ``clinician_edit`` is allowed (items added/changed during review)."""

    ALLOW_CLINICIAN_EDIT: ClassVar[bool] = True

    item_id: str = Field(default_factory=lambda: new_id("itm"), min_length=1, max_length=64)


class _SectionBase(DomainModel):
    # field name -> categories allowed in that field (declaration order = display order)
    FIELD_CATEGORIES: ClassVar[Dict[str, FrozenSet[StatementCategory]]] = {}
    # source types allowed anywhere in the section (None = any)
    ALLOWED_SOURCES: ClassVar[Optional[FrozenSet[SourceType]]] = None

    def items_in(self, field: str) -> List[SOAPItem]:
        value = getattr(self, field)
        if value is None:
            return []
        return [value] if isinstance(value, SOAPItem) else list(value)

    def all_items(self) -> List[SOAPItem]:
        return [item for f in self.FIELD_CATEGORIES for item in self.items_in(f)]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def not_documented(self) -> List[str]:
        """Fields with no supported content. Absence of a statement means
        'not documented', never 'normal' or 'none'."""
        return [f for f in self.FIELD_CATEGORIES if not self.items_in(f)]

    @model_validator(mode="after")
    def _items_fit_their_field(self):
        for field, allowed_categories in self.FIELD_CATEGORIES.items():
            for item in self.items_in(field):
                if item.category not in allowed_categories:
                    raise ValueError(f"item category does not belong in field '{field}'")
                if self.ALLOWED_SOURCES is not None and item.source_type not in self.ALLOWED_SOURCES:
                    raise ValueError(
                        f"source type '{item.source_type.value}' is not allowed in "
                        f"{type(self).__name__} (field '{field}')"
                    )
        return self


class Subjective(_SectionBase):
    FIELD_CATEGORIES: ClassVar[Dict[str, FrozenSet[StatementCategory]]] = {
        "chief_complaint": frozenset({C.CHIEF_COMPLAINT}),
        "history_of_present_illness": frozenset({C.HPI}),
        "reported_symptoms": frozenset({C.SYMPTOM}),
        "relevant_history": frozenset({C.MEDICAL_HISTORY}),
        "current_medications": frozenset({C.CURRENT_MEDICATION}),
        "allergies": frozenset({C.ALLERGY}),
    }
    ALLOWED_SOURCES: ClassVar[Optional[FrozenSet[SourceType]]] = frozenset(
        {S.PATIENT_REPORTED, S.CLINICIAN_STATED, S.UNCLEAR, S.CLINICIAN_EDIT}
    )

    chief_complaint: Optional[SOAPItem] = None
    history_of_present_illness: List[SOAPItem] = Field(default_factory=list)
    reported_symptoms: List[SOAPItem] = Field(default_factory=list)
    relevant_history: List[SOAPItem] = Field(default_factory=list)
    current_medications: List[SOAPItem] = Field(default_factory=list)
    allergies: List[SOAPItem] = Field(default_factory=list)


class Objective(_SectionBase):
    FIELD_CATEGORIES: ClassVar[Dict[str, FrozenSet[StatementCategory]]] = {
        "vital_signs": frozenset({C.VITAL_SIGN}),
        "examination_findings": frozenset({C.EXAM_FINDING}),
        "other_observations": frozenset({C.OTHER_OBSERVATION}),
    }
    ALLOWED_SOURCES: ClassVar[Optional[FrozenSet[SourceType]]] = frozenset(
        {S.CLINICIAN_OBSERVED, S.CLINICIAN_STATED, S.CLINICIAN_EDIT}
    )

    vital_signs: List[SOAPItem] = Field(default_factory=list)
    examination_findings: List[SOAPItem] = Field(default_factory=list)
    other_observations: List[SOAPItem] = Field(default_factory=list)


class Assessment(_SectionBase):
    FIELD_CATEGORIES: ClassVar[Dict[str, FrozenSet[StatementCategory]]] = {
        "clinician_assessment": frozenset({C.ASSESSMENT}),
        "diagnoses": frozenset({C.DIAGNOSIS}),
        "clinical_impressions": frozenset({C.CLINICAL_IMPRESSION}),
    }
    ALLOWED_SOURCES: ClassVar[Optional[FrozenSet[SourceType]]] = _CLINICIAN_SOURCES

    clinician_assessment: List[SOAPItem] = Field(default_factory=list)
    diagnoses: List[SOAPItem] = Field(default_factory=list)
    clinical_impressions: List[SOAPItem] = Field(default_factory=list)


class Plan(_SectionBase):
    FIELD_CATEGORIES: ClassVar[Dict[str, FrozenSet[StatementCategory]]] = {
        "treatment_plan": frozenset({C.TREATMENT_PLAN}),
        "medications": frozenset({C.PLANNED_MEDICATION}),
        "investigations": frozenset({C.INVESTIGATION}),
        "follow_up": frozenset({C.FOLLOW_UP}),
    }
    ALLOWED_SOURCES: ClassVar[Optional[FrozenSet[SourceType]]] = _CLINICIAN_SOURCES

    treatment_plan: List[SOAPItem] = Field(default_factory=list)
    medications: List[SOAPItem] = Field(default_factory=list)
    investigations: List[SOAPItem] = Field(default_factory=list)
    follow_up: List[SOAPItem] = Field(default_factory=list)


class SOAPNote(DomainModel):
    language: OutputLanguage
    subjective: Subjective = Field(default_factory=Subjective)
    objective: Objective = Field(default_factory=Objective)
    assessment: Assessment = Field(default_factory=Assessment)
    plan: Plan = Field(default_factory=Plan)

    def all_items(self) -> List[SOAPItem]:
        return (
            self.subjective.all_items()
            + self.objective.all_items()
            + self.assessment.all_items()
            + self.plan.all_items()
        )

    @model_validator(mode="after")
    def _unique_item_ids(self):
        ids = [i.item_id for i in self.all_items()]
        if len(ids) != len(set(ids)):
            raise ValueError("item_id values must be unique within a note")
        return self
