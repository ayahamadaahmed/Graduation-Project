"""Staff patient-record routes (Step 1 of the feature adoption plan: staff EHR read). Read-only.

    GET /staff/patients/{patient_id}/visits                         doctor (care relationship)
    GET /staff/patients/{patient_id}/clinical-notes                 doctor (care relationship): APPROVED SOAP notes of online consultations
    GET /staff/patients/{patient_id}/reports                        doctor (lab + radiology), lab staff (granted lab reports, own branches)
    GET /staff/patients/{patient_id}/reports/lab/{report_id}        doctor, lab staff (same rules)
    GET /staff/patients/{patient_id}/reports/radiology/{report_id}  doctor

The caller and the tenant come from a verified staff token (route registry class B); the access rule and the audit live in
``app/services/staff_ehr_service.py``. Provider Admins, receptionists, services and AI agents have no access here.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from app.api.dependencies import DatabaseSession, StaffAuditServiceDependency
from app.api.trust import ProtectedStaff
from app.clinical_notes.db_context import get_clinical_db
from app.core.config import Settings, get_settings
from app.repositories.staff_access_repository import StaffAccessRepository
from app.repositories.staff_ehr_repository import StaffEHRRepository
from app.schemas.staff_ehr import (
    ApprovedClinicalNoteListResponse,
    LabReportDetailResponse,
    RadiologyReportDetailResponse,
    ReportListResponse,
    VisitListResponse,
)
from app.services.staff_ehr_service import StaffEHRService

_BASE = "/api/v1/staff/patients/{patient_id}"
_S_VISITS = ProtectedStaff("GET", _BASE + "/visits")
_S_REPORTS = ProtectedStaff("GET", _BASE + "/reports")
_S_NOTES = ProtectedStaff("GET", _BASE + "/clinical-notes")
_S_LAB = ProtectedStaff("GET", _BASE + "/reports/lab/{report_id}")
_S_RADIOLOGY = ProtectedStaff("GET", _BASE + "/reports/radiology/{report_id}")

router = APIRouter(prefix="/staff/patients/{patient_id}", tags=["staff patient records"])

Limit = Annotated[int, Query(ge=1, le=200)]
# Folder 20.1: patient and report ids are the positive integer keys of the database.
PositiveId = Annotated[int, Path(gt=0, le=2_147_483_647)]
Offset = Annotated[int, Query(ge=0, le=100_000)]


def get_staff_ehr_service(session: DatabaseSession, audit: StaffAuditServiceDependency) -> StaffEHRService:
    return StaffEHRService(repository=StaffEHRRepository(session), grants=StaffAccessRepository(session), audit=audit)


def get_staff_ehr_notes_service(session: Annotated[Session, Depends(get_clinical_db)], shared: DatabaseSession, audit: StaffAuditServiceDependency) -> StaffEHRService:
    """Clinical notes are under row-level security: they are read on a connection of their own, which acts for the verified doctor."""
    return StaffEHRService(repository=StaffEHRRepository(shared), grants=StaffAccessRepository(shared), audit=audit, notes=StaffEHRRepository(session))


StaffEHRNotesServiceDependency = Annotated[StaffEHRService, Depends(get_staff_ehr_notes_service)]
StaffEHRServiceDependency = Annotated[StaffEHRService, Depends(get_staff_ehr_service)]


@router.get("/visits", response_model=VisitListResponse)
def list_patient_visits(
    patient_id: PositiveId,
    staff: _S_VISITS,
    service: StaffEHRServiceDependency,
    limit: Limit = 50,
    offset: Offset = 0,
) -> VisitListResponse:
    return service.list_visits(staff=staff, patient_id=patient_id, limit=limit, offset=offset)


def approved_notes_gate(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """There are no approved notes to read until this deployment approves notes (and its tables exist)."""
    if not settings.clinical_notes_approval_enabled:
        raise HTTPException(status_code=404, detail={"code": "CLINICAL_NOTES_DISABLED", "message": "Not found."})


@router.get("/clinical-notes", response_model=ApprovedClinicalNoteListResponse, dependencies=[Depends(approved_notes_gate)])
def list_patient_clinical_notes(
    patient_id: PositiveId,
    staff: _S_NOTES,
    service: StaffEHRNotesServiceDependency,
    limit: Limit = 50,
    offset: Offset = 0,
) -> ApprovedClinicalNoteListResponse:
    """Approved SOAP notes of online consultations (the doctor's own approval; drafts never appear)."""
    return service.list_approved_clinical_notes(staff=staff, patient_id=patient_id, limit=limit, offset=offset)


@router.get("/reports", response_model=ReportListResponse)
def list_patient_reports(
    patient_id: PositiveId,
    staff: _S_REPORTS,
    service: StaffEHRServiceDependency,
    limit: Limit = 50,
    offset: Offset = 0,
) -> ReportListResponse:
    return service.list_reports(staff=staff, patient_id=patient_id, limit=limit, offset=offset)


@router.get("/reports/lab/{report_id}", response_model=LabReportDetailResponse)
def get_patient_lab_report(
    patient_id: PositiveId,
    report_id: PositiveId,
    staff: _S_LAB,
    service: StaffEHRServiceDependency,
) -> LabReportDetailResponse:
    return service.get_lab_report(staff=staff, patient_id=patient_id, report_id=report_id)


@router.get("/reports/radiology/{report_id}", response_model=RadiologyReportDetailResponse)
def get_patient_radiology_report(
    patient_id: PositiveId,
    report_id: PositiveId,
    staff: _S_RADIOLOGY,
    service: StaffEHRServiceDependency,
) -> RadiologyReportDetailResponse:
    return service.get_radiology_report(staff=staff, patient_id=patient_id, report_id=report_id)
