"""Diagnostic analysis for the chat workflow (Folder 20.3). Route registry class D: the AI chat channel's service
credential with scope diagnostics:write; the provider is the credential's tenant.

    POST /api/v1/diagnostics/attachments                               (existing) upload a JPEG/PNG in a chat session
    POST /api/v1/diagnostics/attachments/{attachment_id}/analysis      analyse it: radiology (brain_mri | kidney_ct |
                                                                       chest_xray) or pathology (a lab report image)
    GET  /api/v1/diagnostics/attachments/{attachment_id}               its status and report reference (polling)

The result is decision support stored for clinician review. The chat channel never gets an EHR link: the report
reference carries only its id, type and status (a doctor reads it through /staff/patients/{patient_id}/reports/...).
"""
from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status

from app.api.dependencies import (
    DatabaseSession,
    DiagnosticAttachmentServiceDependency,
    PathologyPersistenceAdapterDependency,
    RadiologyPersistenceAdapterDependency,
)
from app.api.trust import ProtectedProvider
from app.repositories.diagnostic_analysis_repository import ReportRef
from app.schemas.diagnostic_analysis import (
    ChatDiagnosticAnalysisRequest,
    DiagnosticAnalysisResponse,
    DiagnosticAttachmentStatusResponse,
    DiagnosticReportReference,
)
from app.services.diagnostic_analysis_service import (
    CLINICAL_USE,
    AnalysisOutcome,
    DiagnosticAnalysisError,
    DiagnosticAnalysisService,
)

_P_ANALYZE = ProtectedProvider("POST", "/api/v1/diagnostics/attachments/{attachment_id}/analysis")
_P_STATUS = ProtectedProvider("GET", "/api/v1/diagnostics/attachments/{attachment_id}")

router = APIRouter(prefix="/diagnostics", tags=["diagnostics"])

AttachmentId = Annotated[str, Path(min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")]


# ------------------------------------------------------------------------------------------------ dependencies
def get_diagnostic_agent_client(request: Request):
    """The one Diagnostic Agent client created at startup (app.state); 503 if the application has none."""
    client = getattr(request.app.state, "medmind_diagnostic_agent_client", None)
    if client is None:
        raise HTTPException(status_code=503, detail={"code": "DIAGNOSTIC_AGENT_UNAVAILABLE",
                                                     "message": "The Diagnostic Agent is not configured."})
    return client


def _env_seconds(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if value > 0 else default


def get_diagnostic_analysis_service(
    session: DatabaseSession,
    attachments: DiagnosticAttachmentServiceDependency,
    radiology: RadiologyPersistenceAdapterDependency,
    pathology: PathologyPersistenceAdapterDependency,
    agent=Depends(get_diagnostic_agent_client),
) -> DiagnosticAnalysisService:
    return DiagnosticAnalysisService(
        session=session, attachment_service=attachments, radiology_adapter=radiology, pathology_adapter=pathology,
        agent_client=agent,
        deadline_seconds=_env_seconds("DIAGNOSTIC_ANALYSIS_DEADLINE_SECONDS", 60.0),
        stale_after_seconds=_env_seconds("DIAGNOSTIC_PROCESSING_STALE_SECONDS", 300.0),
    )


DiagnosticAnalysisServiceDependency = Annotated[DiagnosticAnalysisService, Depends(get_diagnostic_analysis_service)]


def get_diagnostic_status_service(session: DatabaseSession, attachments: DiagnosticAttachmentServiceDependency,
                                  radiology: RadiologyPersistenceAdapterDependency,
                                  pathology: PathologyPersistenceAdapterDependency) -> DiagnosticAnalysisService:
    """Status reads need no Agent: they work even while the Agent is down."""
    return DiagnosticAnalysisService(session=session, attachment_service=attachments, radiology_adapter=radiology,
                                     pathology_adapter=pathology, agent_client=None)


DiagnosticStatusServiceDependency = Annotated[DiagnosticAnalysisService, Depends(get_diagnostic_status_service)]


# ------------------------------------------------------------------------------------------------ shaping
def reference(ref: ReportRef | None, *, href_patient_id: int | None = None) -> DiagnosticReportReference | None:
    """href only when the caller may read the report: a staff caller authorized for exactly this patient."""
    if ref is None:
        return None
    href = None
    if href_patient_id is not None and ref.patient_id == href_patient_id:
        segment = "radiology" if ref.kind == "radiology" else "lab"
        href = f"/api/v1/staff/patients/{href_patient_id}/reports/{segment}/{ref.report_id}"
    return DiagnosticReportReference(report_type=ref.kind, report_id=ref.report_id, encounter_id=ref.encounter_id,
                                     status=ref.status, href=href)


def to_response(outcome: AnalysisOutcome, *, href_patient_id: int | None = None) -> DiagnosticAnalysisResponse:
    return DiagnosticAnalysisResponse(
        attachment_id=outcome.attachment_id, attachment_status=outcome.attachment_status, kind=outcome.kind,
        report=reference(outcome.report, href_patient_id=href_patient_id), diagnostic_request_id=outcome.request_id,
        result=outcome.result, clinical_use=CLINICAL_USE)


def to_http(error: DiagnosticAnalysisError, *, attachment_id: str | None = None,
            href_patient_id: int | None = None) -> HTTPException:
    detail: dict = {"code": error.code, "message": error.message}
    if attachment_id:
        detail["attachment_id"] = attachment_id
    if error.attachment_status:
        detail["attachment_status"] = error.attachment_status
    if error.agent_code:
        detail["agent_code"] = error.agent_code
    ref = reference(error.reference, href_patient_id=href_patient_id)
    if ref is not None:
        detail["existing_report"] = ref.model_dump()
    return HTTPException(status_code=error.status_code, detail=detail)


# ------------------------------------------------------------------------------------------------ routes
@router.post("/attachments/{attachment_id}/analysis", response_model=DiagnosticAnalysisResponse,
             status_code=status.HTTP_201_CREATED)
async def analyze_chat_attachment(
    attachment_id: AttachmentId,
    body: ChatDiagnosticAnalysisRequest,
    provider: _P_ANALYZE,
    service: DiagnosticAnalysisServiceDependency,
) -> DiagnosticAnalysisResponse:
    try:
        outcome = await service.analyze(provider_id=provider.id, attachment_id=attachment_id, kind=body.kind,
                                        modality=body.modality)
    except DiagnosticAnalysisError as exc:
        raise to_http(exc, attachment_id=attachment_id) from exc
    return to_response(outcome)


@router.get("/attachments/{attachment_id}", response_model=DiagnosticAttachmentStatusResponse)
def get_chat_attachment_status(
    attachment_id: AttachmentId,
    provider: _P_STATUS,
    service: DiagnosticStatusServiceDependency,
) -> DiagnosticAttachmentStatusResponse:
    try:
        attachment, current, ref = service.status(provider_id=provider.id, attachment_id=attachment_id)
    except DiagnosticAnalysisError as exc:
        raise to_http(exc) from exc
    return DiagnosticAttachmentStatusResponse(
        attachment_id=attachment.attachment_id, attachment_status=current,
        patient_bound=attachment.patient_id is not None, encounter_id=attachment.encounter_id, report=reference(ref))
