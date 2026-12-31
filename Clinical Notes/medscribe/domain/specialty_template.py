"""Specialty templates: how a note is laid out and what a doctor is reminded to document, for one medical specialty. Configuration only.

A template sits ON the core SOAP model and changes none of it:

* **It adds no fields.** Every field a template names must be one of the SOAP fields that already exist (``subjective.chief_complaint``,
  ``objective.vital_signs`` ...); a template naming anything else is refused when it is loaded.
* **It holds no content.** There is no place in a template for a default text, a finding, a value, a range or a threshold: a field carries a label,
  a flag saying the specialty expects it, and up to three short reminders. Text with a number in it, or with a word that assumes a result
  ("normal", "unremarkable", "denies", "negative" ...) is refused.
* **It fills nothing in.** Applied to a note it only reports, for each field, whether the note holds statements there. A field with none is "not
  documented", exactly as in the note itself; it is never shown as normal, never completed, never guessed.
* **It must be reviewed by a clinician before it is relied on.** A template says whether a named clinician has reviewed it, and when. The ones
  this repository ships are NOT reviewed: they are a starting layout for a clinician to correct. A service refuses unreviewed templates unless it
  is told to allow them.

Clinical text is not PHI here (a template holds no patient data), but a template must never be built from a patient's note.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from enum import Enum
from typing import List, Optional

from pydantic import Field, computed_field, field_validator, model_validator

from .base import DomainModel
from .soap import Assessment, Objective, Plan, Subjective

SPECIALTY_PATTERN = r"^[a-z][a-z0-9_]{1,31}$"
MAX_FIELDS = 16          # the SOAP note has sixteen fields (checked by a test)
MAX_PROMPTS = 3
MAX_PROMPT_CHARS = 160
MAX_LABEL_CHARS = 60
MAX_NAME_CHARS = 80

_SPECIALTY = re.compile(SPECIALTY_PATTERN)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_NUMBER = re.compile(r"\d")
# Words that state or assume a result. A template asks; it never answers.
_ASSUMES_A_RESULT = re.compile(
    r"\b(normal|unremarkable|wnl|nad|denies|denied|negative|positive|intact|healthy|nil|unchanged|stable|no\s+abnormal\w*|within\s+\w+\s*limits?|"
    r"within\s+limits?|free\s+of)\b|طبيعي|طبيعية|سليم|سليمة|لا\s*يوجد|لا\s*شيء|مستقر",
    re.IGNORECASE,
)


class SoapSection(str, Enum):
    SUBJECTIVE = "subjective"
    OBJECTIVE = "objective"
    ASSESSMENT = "assessment"
    PLAN = "plan"


# The fields that exist: read from the SOAP schema itself, so a field added to or removed from the note is reflected here without a second list.
SOAP_FIELDS: dict[str, tuple[str, ...]] = {
    SoapSection.SUBJECTIVE.value: tuple(Subjective.FIELD_CATEGORIES),
    SoapSection.OBJECTIVE.value: tuple(Objective.FIELD_CATEGORIES),
    SoapSection.ASSESSMENT.value: tuple(Assessment.FIELD_CATEGORIES),
    SoapSection.PLAN.value: tuple(Plan.FIELD_CATEGORIES),
}


def default_label(field: str) -> str:
    return field.replace("_", " ").capitalize()


def check_plain_text(value: str, what: str) -> str:
    """The text of a label, name or reminder: no control characters, no numbers, no word that assumes a result. The message never repeats the text."""

    if _CONTROL.search(value):
        raise ValueError(f"{what} contains a control character")

    if _NUMBER.search(value):
        raise ValueError(f"{what} contains a number: a template holds no values, ranges or thresholds")

    if _ASSUMES_A_RESULT.search(value):
        raise ValueError(f"{what} uses a word that states or assumes a result: a template asks, it never answers")

    return value


class TemplateReviewStatus(str, Enum):
    UNREVIEWED = "unreviewed"
    REVIEWED = "reviewed"


class TemplatePrompt(DomainModel):
    """A short reminder to the doctor about one field, worded as a request ("Record ...") and never as a finding."""

    text_en: str = Field(min_length=3, max_length=MAX_PROMPT_CHARS)
    text_ar: Optional[str] = Field(default=None, min_length=3, max_length=MAX_PROMPT_CHARS)

    @field_validator("text_en", "text_ar")
    @classmethod
    def _plain(cls, value: Optional[str]) -> Optional[str]:
        return value if value is None else check_plain_text(value.strip(), "a reminder")


class TemplateField(DomainModel):
    section: SoapSection
    field: str = Field(min_length=1, max_length=64)
    label_en: str = Field(min_length=1, max_length=MAX_LABEL_CHARS)
    label_ar: Optional[str] = Field(default=None, min_length=1, max_length=MAX_LABEL_CHARS)
    expected: bool = False                    # the specialty expects this field to hold something; a note without it is shown as missing
    prompts: List[TemplatePrompt] = Field(default_factory=list, max_length=MAX_PROMPTS)

    @field_validator("label_en", "label_ar")
    @classmethod
    def _plain(cls, value: Optional[str]) -> Optional[str]:
        return value if value is None else check_plain_text(value.strip(), "a label")

    @model_validator(mode="after")
    def _the_field_exists(self) -> "TemplateField":
        if self.field not in SOAP_FIELDS[self.section.value]:
            raise ValueError("a template can only name a field that the SOAP note already has")

        return self

    @property
    def ref(self) -> str:
        return f"{self.section.value}.{self.field}"


class TemplateReview(DomainModel):
    """Who looked at the template's content as a clinician, and when. Without it the template is unreviewed."""

    status: TemplateReviewStatus = TemplateReviewStatus.UNREVIEWED
    reviewed_by: Optional[str] = Field(default=None, min_length=3, max_length=120)
    reviewed_on: Optional[date] = None
    scope_note: Optional[str] = Field(default=None, min_length=3, max_length=300)

    @model_validator(mode="after")
    def _reviewed_means_somebody_and_a_date(self) -> "TemplateReview":
        named = self.reviewed_by is not None and self.reviewed_on is not None

        if self.status is TemplateReviewStatus.REVIEWED and not named:
            raise ValueError("a reviewed template names the clinician and the date")

        if self.status is TemplateReviewStatus.UNREVIEWED and (self.reviewed_by is not None or self.reviewed_on is not None):
            raise ValueError("an unreviewed template names no reviewer")

        return self


class SpecialtyTemplate(DomainModel):
    specialty: str = Field(min_length=2, max_length=32)
    name_en: str = Field(min_length=2, max_length=MAX_NAME_CHARS)
    name_ar: Optional[str] = Field(default=None, min_length=2, max_length=MAX_NAME_CHARS)
    version: int = Field(ge=1, le=9999)
    fields: List[TemplateField] = Field(min_length=1, max_length=MAX_FIELDS)    # display order
    review: TemplateReview = Field(default_factory=TemplateReview)

    @field_validator("specialty")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not _SPECIALTY.match(value):
            raise ValueError("specialty must be lower-case letters, digits and underscores, starting with a letter")

        return value

    @field_validator("name_en", "name_ar")
    @classmethod
    def _plain(cls, value: Optional[str]) -> Optional[str]:
        return value if value is None else check_plain_text(value.strip(), "a name")

    @model_validator(mode="after")
    def _each_field_once(self) -> "SpecialtyTemplate":
        refs = [f.ref for f in self.fields]

        if len(set(refs)) != len(refs):
            raise ValueError("a field can appear in a template only once")

        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def content_sha256(self) -> str:
        """A fingerprint of everything above (and the review), so a view can say exactly which template it used."""

        canonical = json.dumps(self.model_dump(mode="json", exclude={"content_sha256"}), sort_keys=True, ensure_ascii=False, separators=(",", ":"))

        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @property
    def is_reviewed(self) -> bool:
        return self.review.status is TemplateReviewStatus.REVIEWED

    @property
    def expected_refs(self) -> List[str]:
        return [f.ref for f in self.fields if f.expected]

    def summary(self) -> "TemplateSummary":
        return TemplateSummary(
            specialty=self.specialty, name_en=self.name_en, name_ar=self.name_ar, version=self.version, review_status=self.review.status,
            field_count=len(self.fields), expected_count=len(self.expected_refs), content_sha256=self.content_sha256,
        )


class TemplateSummary(DomainModel):
    specialty: str
    name_en: str
    name_ar: Optional[str] = None
    version: int
    review_status: TemplateReviewStatus
    field_count: int
    expected_count: int
    content_sha256: str


# --- a template applied to a note --------------------------------------------------------------------------------------------

class TemplateFieldView(DomainModel):
    field: str
    label_en: str
    label_ar: Optional[str] = None
    in_template: bool                   # False for a SOAP field the template does not mention (it is still part of the note)
    expected: bool
    item_count: int = Field(ge=0)
    documented: bool                    # the note holds at least one statement here; False means "not documented", never "normal"
    prompts: List[TemplatePrompt] = Field(default_factory=list)


class TemplateSectionView(DomainModel):
    section: SoapSection
    fields: List[TemplateFieldView]


class TemplateView(DomainModel):
    """The note laid out by a template: counts and flags only, no note text (the doctor already has the note)."""

    note_id: str
    note_version: int
    note_status: str
    specialty: str
    template_version: int
    template_sha256: str
    review_status: TemplateReviewStatus
    sections: List[TemplateSectionView]
    expected_total: int
    expected_documented: int
    expected_missing: List[str]         # "objective.vital_signs": the expected fields with nothing in them


class TemplateListResponse(DomainModel):
    items: List[TemplateSummary]
