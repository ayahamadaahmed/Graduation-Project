"""Staff diagnostic analysis (Folder 20.3, decision D2). Route registry class B: a verified staff token.

    POST /api/v1/staff/patients/{patient_id}/diagnostics/radiology   multipart: file (JPEG/PNG), modality, [encounter_id]
    POST /api/v1/staff/patients/{patient_id}/diagnostics/pathology   multipart: file (lab report JPEG/PNG), [encounter_id]

Who: a doctor of THIS provider with ehr.record.view and a verified care relationship with the patient (the staff EHR
rule, app/services/staff_ehr_service.py). Provider Admins, receptionists, lab staff, services and AI agents are refused.
A patient or encounter of another provider is "not found". Every attempt is audited (no image, value or text in the
audit row). The answer carries the stored report's EHR link, readable by the same doctor.
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Path, UploadFile, status

from app.api.dependencies import (
    DiagnosticAttachmentBindingServiceDependency,
    DiagnosticAttachmentServiceDependency,
    StaffAuditServiceDependency,
)
from app.api.routers.diagnostic_analysis import (
    DiagnosticAnalysisServiceDependency,
    to_http,
    to_response,
)
from app.api.routers.staff_ehr import StaffEHRServiceDependency
from app.api.trust import ProtectedStaff
from app.schemas.diagnostic_analysis import DiagnosticAnalysisResponse, Modality
from app.security.staff_context import StaffContext
from app.services.diagnostic_analysis_service import DiagnosticAnalysisError
from app.services.diagnostic_attachment_binding_service import (
    DiagnosticEncounterNotFoundError,
    DiagnosticEncounterRequiresPatientError,
    DiagnosticPatientNotFoundError,
    DiagnosticPatientProviderMismatchError,
)
from app.services.diagnostic_attachment_service import (
    DiagnosticAttachmentError,
    DiagnosticFileTooLargeError,
    InvalidDiagnosticAttachmentError,
    UnsupportedDiagnosticFileTypeError,
)

logger = logging.getLogger(__name__)

_BASE = "/api/v1/staff/patients/{patient_id}/diagnostics"
_S_RADIOLOGY = ProtectedStaff("POST", _BASE + "/radiology")
_S_PATHOLOGY = ProtectedStaff("POST", _BASE + "/pathology")

router = APIRouter(prefix="/staff/patients/{patient_id}/diagnostics", tags=["staff diagnostics"])

PositiveId = Annotated[int, Path(gt=0, le=2_147_483_647)]
EncounterForm = Annotated[int | None, Form(gt=0, le=2_147_483_647)]


def _fail(http: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


async def _analyse(*, kind: str, modality: str | None, patient_id: int, encounter_id: int | None, file: UploadFile,
                   staff: StaffContext, service, ehr, attachments, binding, audit) -> DiagnosticAnalysisResponse:
    action = f"diagnostics.{kind}.analyze"
    resource_type = "radiology_report" if kind == "radiology" else "lab_report"
    outcome_name, resource_id = "error", None
    try:
        # 1. who may ask (403/404 before any byte is stored)
        ehr.authorize_doctor_for_patient(staff=staff, patient_id=patient_id)
        # 2. the encounter must be this patient's at this provider
        try:
            binding.resolve(provider_id=staff.provider_id, patient_id=patient_id, encounter_id=encounter_id)
        except DiagnosticEncounterRequiresPatientError as exc:
            raise _fail(400, "DIAGNOSTIC_PATIENT_REQUIRED", "A patient is required when an encounter is provided.") from exc
        except (DiagnosticPatientNotFoundError, DiagnosticPatientProviderMismatchError) as exc:
            raise _fail(404, "DIAGNOSTIC_PATIENT_NOT_FOUND", "The patient was not found for this provider.") from exc
        except DiagnosticEncounterNotFoundError as exc:
            raise _fail(404, "DIAGNOSTIC_ENCOUNTER_NOT_FOUND", "The encounter was not found for this patient.") from exc
        # 3. A14 before anything is stored or sent to the Agent
        if kind == "radiology":
            try:
                service.check_encounter_free(provider_id=staff.provider_id, patient_id=patient_id,
                                             encounter_id=encounter_id, modality=modality)
            except DiagnosticAnalysisError as exc:
                raise to_http(exc, href_patient_id=patient_id) from exc
        # 4. store the upload (JPEG/PNG only, size limit, real signature checked)
        try:
            data = await file.read(attachments.max_upload_bytes + 1)
        finally:
            await file.close()
        try:
            attachment = attachments.store(
                provider_id=staff.provider_id, session_id=f"staff-{staff.membership_id}",
                original_filename=file.filename or "upload", content_type=file.content_type or "",
                data=data, patient_id=patient_id, encounter_id=encounter_id)
        except DiagnosticFileTooLargeError as exc:
            raise _fail(413, "DIAGNOSTIC_FILE_TOO_LARGE", "The file exceeds the configured size limit.") from exc
        except UnsupportedDiagnosticFileTypeError as exc:
            raise _fail(415, "UNSUPPORTED_DIAGNOSTIC_FILE_TYPE", "Only JPEG and PNG images are supported.") from exc
        except InvalidDiagnosticAttachmentError as exc:
            raise _fail(400, "INVALID_DIAGNOSTIC_ATTACHMENT", str(exc) or "The file is not valid.") from exc
        except DiagnosticAttachmentError as exc:
            raise _fail(503, "DIAGNOSTIC_STORAGE_UNAVAILABLE", "The file could not be stored.") from exc
        # 5. analyse and persist
        try:
            outcome = await service.analyze(provider_id=staff.provider_id, attachment_id=attachment.attachment_id,
                                            kind=kind, modality=modality, requested_by=staff.user_id)
        except DiagnosticAnalysisError as exc:
            raise to_http(exc, attachment_id=attachment.attachment_id, href_patient_id=patient_id) from exc
        outcome_name, resource_id = "success", str(outcome.report.report_id)
        return to_response(outcome, href_patient_id=patient_id)
    except HTTPException as exc:
        outcome_name = ("not_found" if exc.status_code == 404 else
                        "denied" if exc.status_code in (401, 403, 409) else "error")
        raise
    finally:
        try:
            audit.record(provider_id=staff.provider_id, user_id=staff.user_id, membership_id=staff.membership_id,
                         patient_id=patient_id, action=action, resource_type=resource_type, resource_id=resource_id,
                         outcome=outcome_name)
        except Exception:  # the stored result is not undone; the failure is logged for the operators
            logger.exception("staff_diagnostics audit write failed action=%s outcome=%s", action, outcome_name)


@router.post("/radiology", response_model=DiagnosticAnalysisResponse, status_code=status.HTTP_201_CREATED)
async def analyze_patient_radiology(
    patient_id: PositiveId,
    staff: _S_RADIOLOGY,
    service: DiagnosticAnalysisServiceDependency,
    ehr: StaffEHRServiceDependency,
    attachments: DiagnosticAttachmentServiceDependency,
    binding: DiagnosticAttachmentBindingServiceDependency,
    audit: StaffAuditServiceDependency,
    file: Annotated[UploadFile, File()],
    modality: Annotated[Modality, Form()],
    encounter_id: EncounterForm = None,
) -> DiagnosticAnalysisResponse:
    return await _analyse(kind="radiology", modality=modality, patient_id=patient_id, encounter_id=encounter_id,
                          file=file, staff=staff, service=service, ehr=ehr, attachments=attachments, binding=binding,
                          audit=audit)


@router.post("/pathology", response_model=DiagnosticAnalysisResponse, status_code=status.HTTP_201_CREATED)
async def analyze_patient_pathology(
    patient_id: PositiveId,
    staff: _S_PATHOLOGY,
    service: DiagnosticAnalysisServiceDependency,
    ehr: StaffEHRServiceDependency,
    attachments: DiagnosticAttachmentServiceDependency,
    binding: DiagnosticAttachmentBindingServiceDependency,
    audit: StaffAuditServiceDependency,
    file: Annotated[UploadFile, File()],
    encounter_id: EncounterForm = None,
) -> DiagnosticAnalysisResponse:
    return await _analyse(kind="pathology", modality=None, patient_id=patient_id, encounter_id=encounter_id,
                          file=file, staff=staff, service=service, ehr=ehr, attachments=attachments, binding=binding,
                          audit=audit)
