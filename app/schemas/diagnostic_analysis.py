"""Request and response contracts of the diagnostic analysis routes (Folder 20.3). Ids are integers (decision D1),
except attachment_id, the public 32-character hex key of an upload."""
from typing import Any, Literal

from pydantic import BaseModel, Field

AttachmentStatus = Literal["stored", "processing", "processed", "failed"]
Kind = Literal["radiology", "pathology"]
Modality = Literal["brain_mri", "kidney_ct", "chest_xray"]


class DiagnosticReportReference(BaseModel):
    report_type: Kind
    report_id: int = Field(gt=0)
    encounter_id: int | None = None
    status: str
    # The staff EHR route of the report; only given to a caller who may read it (a doctor with a care relationship).
    href: str | None = None


class DiagnosticAnalysisResponse(BaseModel):
    attachment_id: str
    attachment_status: AttachmentStatus
    kind: Kind
    report: DiagnosticReportReference
    diagnostic_request_id: int | None = None
    result: dict[str, Any]
    clinical_use: str


class ChatDiagnosticAnalysisRequest(BaseModel):
    kind: Kind
    modality: Modality | None = None


class DiagnosticAttachmentStatusResponse(BaseModel):
    attachment_id: str
    attachment_status: AttachmentStatus
    patient_bound: bool
    encounter_id: int | None = None
    report: DiagnosticReportReference | None = None
