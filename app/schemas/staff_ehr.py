"""Response shapes of the staff patient-record routes (Step 1 of the feature adoption plan: staff EHR read).

Clinical data only: no national ID, no phone number, no patient name, no file name or storage key of the original upload.

Folder 20.1: every visit, report, assessment, encounter, branch and doctor id is the integer key of the database.
Clinical notes use the same integer keys; a note id is text (note_...).
"""
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel


class VisitOut(BaseModel):
    id: int
    encounter_type: str
    status: str
    started_at: datetime
    ended_at: datetime | None = None
    branch_id: int | None = None
    branch_name_en: str | None = None
    branch_name_ar: str | None = None
    doctor_id: int | None = None
    doctor_name_en: str | None = None
    doctor_name_ar: str | None = None


class VisitListResponse(BaseModel):
    items: list[VisitOut]
    total: int
    limit: int
    offset: int


class ReportSummaryOut(BaseModel):
    id: int
    kind: Literal["lab", "radiology"]
    # lab: the document type (cbc, renal, ...); radiology: the modality (chest_xray, ...)
    subtype: str | None = None
    status: str
    encounter_id: int | None = None
    branch_id: int | None = None
    created_at: datetime


class ReportListResponse(BaseModel):
    items: list[ReportSummaryOut]
    total: int
    limit: int
    offset: int


class LabResultOut(BaseModel):
    result_index: int
    panel: str | None = None
    raw_name: str
    canonical_name: str | None = None
    value: Decimal | None = None
    unit: str | None = None
    reference_min: Decimal | None = None
    reference_max: Decimal | None = None
    reference_text: str | None = None
    flag: str
    mapping_status: str


class LabReportDetailResponse(BaseModel):
    id: int
    document_type: str | None = None
    status: str
    encounter_id: int | None = None
    branch_id: int | None = None
    unreadable_fields: Any = None
    created_at: datetime
    updated_at: datetime
    results: list[LabResultOut]


class DiagnosticAssessmentOut(BaseModel):
    id: int
    assessment_type: str
    classification: str
    probabilities: Any = None
    confidence: Decimal
    model_name: str
    model_version: str
    limitations: Any = None
    created_at: datetime


class RadiologyReportDetailResponse(BaseModel):
    id: int
    modality: str
    status: str
    encounter_id: int | None = None
    branch_id: int | None = None
    created_at: datetime
    updated_at: datetime
    assessments: list[DiagnosticAssessmentOut]


class ApprovedClinicalNoteOut(BaseModel):
    """A SOAP note the doctor approved. ``soap`` is the approved version exactly as stored (no model output is added here)."""

    note_id: str | None
    appointment_id: int | None
    encounter_id: int | None
    doctor_id: int
    version: int
    approved_at: datetime | None
    soap: dict | None
    readable: bool = True          # false: an older record in a form this version cannot show, or one that is not verified
    integrity: Literal["verified", "unverified"] = "verified"      # unverified: the stored record does not match its digest, so its content is not shown


class ApprovedClinicalNoteListResponse(BaseModel):
    items: list[ApprovedClinicalNoteOut]
    total: int
    limit: int
    offset: int
