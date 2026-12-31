"""Staff patient-record reads (Step 1 of the feature adoption plan: staff EHR read).

Access rule (decisions of 2026-11-22):
  * the tenant is the verified provider of the staff token; every query is bound to it (strict tenant isolation);
  * the patient must have an ACTIVE profile at this provider, otherwise 404;
  * doctor: needs a verified care relationship with the patient at this provider (an encounter, or a confirmed / completed
    appointment). Once it exists the doctor may read the patient's visits and reports from every branch of this provider;
  * lab staff: lab reports ONLY, and only with the grant ``ehr.lab_report.view`` AND only reports whose visit took place in a branch
    of their ``staff_branch_access``. Never visits, never radiology;
  * Provider Admin and receptionist: no clinical access here. The admin role alone grants nothing;
  * every attempt that reaches this service is written to ``staff_audit_logs`` (success, denied, not_found, error). If the audit row
    of a successful read cannot be written, the request fails instead of returning clinical data that left no trace.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any, TypeVar

from fastapi import HTTPException, status

from app.clinical_notes.db_context import DbActor, DbContextUnavailable, bind
from app.clinical_notes.note_digests import is_verified
from app.repositories.staff_ehr_repository import StaffEHRRepository
from app.schemas.staff_ehr import (
    ApprovedClinicalNoteListResponse,
    ApprovedClinicalNoteOut,
    DiagnosticAssessmentOut,
    LabReportDetailResponse,
    LabResultOut,
    RadiologyReportDetailResponse,
    ReportListResponse,
    ReportSummaryOut,
    VisitListResponse,
    VisitOut,
)
from app.security.permissions import EHR_LAB_REPORT_VIEW
from app.security.staff_context import StaffContext

logger = logging.getLogger("uvicorn.error")

T = TypeVar("T")

DOCTOR = "doctor"
LAB_STAFF = "lab_staff"

VISIT_READERS = frozenset({DOCTOR})
REPORT_LIST_READERS = frozenset({DOCTOR, LAB_STAFF})
LAB_REPORT_READERS = frozenset({DOCTOR, LAB_STAFF})
RADIOLOGY_REPORT_READERS = frozenset({DOCTOR})


def _error(http: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def _json_or_none(value: str | None) -> Any:
    if value is None:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _approved_version(record_json: str, number: int) -> tuple[dict | None, dict]:
    """(the approved SOAP, the approval record). A stored record this version cannot read is listed as unreadable: never hidden, never a failed page."""
    try:
        draft = json.loads(record_json)["draft"]
        soap = next(v["soap"] for v in draft["versions"] if v["version"] == number)
        return (soap, draft.get("approval") or {}) if isinstance(soap, dict) else (None, {})
    except (ValueError, KeyError, TypeError, StopIteration):
        logger.warning("staff_ehr clinical_note_unreadable")
        return None, {}


class StaffEHRService:
    def __init__(self, *, repository: StaffEHRRepository, grants: Any, audit: Any, notes: StaffEHRRepository | None = None) -> None:
        self.repository = repository
        self.notes = notes            # the clinical-notes connection (row-level security); only that one route has it
        self.grants = grants          # StaffAccessRepository: active permissions and branches of a membership
        self.audit = audit            # StaffAuditService

    # ============================================================ access
    @staticmethod
    def _require_role(staff: StaffContext, allowed: frozenset[str]) -> None:
        # the route registry already refuses other roles; this is the second, independent check (fail closed)
        if staff.role not in allowed:
            raise _error(status.HTTP_403_FORBIDDEN, "STAFF_PERMISSION_DENIED", "This staff role is not allowed to read patient records.")

    def _lab_branches(self, staff: StaffContext) -> frozenset[int]:
        permissions = self.grants.active_permissions(provider_id=staff.provider_id, membership_id=staff.membership_id)
        if EHR_LAB_REPORT_VIEW not in permissions:
            raise _error(status.HTTP_403_FORBIDDEN, "PERMISSION_DENIED", "This staff member has not been granted this permission.")
        branches = frozenset(self.grants.active_branch_ids(provider_id=staff.provider_id, membership_id=staff.membership_id))
        if not branches:
            raise _error(status.HTTP_403_FORBIDDEN, "BRANCH_NOT_IN_SCOPE", "No branch has been granted to this staff member.")
        return branches

    def _require_patient(self, staff: StaffContext, patient_id: int) -> None:
        if not self.repository.has_active_profile(provider_id=staff.provider_id, patient_id=patient_id):
            raise _error(status.HTTP_404_NOT_FOUND, "PATIENT_NOT_FOUND", "The patient was not found.")

    def _require_care_relationship(self, staff: StaffContext, patient_id: int) -> None:
        if "ehr.record.view" not in self.grants.active_permissions(provider_id=staff.provider_id, membership_id=staff.membership_id):
            raise _error(status.HTTP_403_FORBIDDEN, "PERMISSION_DENIED", "This role may not read medical records.")
        if staff.doctor_id is None or not self.repository.doctor_has_care_relationship(
            provider_id=staff.provider_id, patient_id=patient_id, doctor_id=staff.doctor_id
        ):
            raise _error(status.HTTP_403_FORBIDDEN, "CARE_RELATIONSHIP_REQUIRED", "There is no care relationship with this patient.")

    def authorize_doctor_for_patient(self, *, staff: StaffContext, patient_id: int) -> None:
        """Folder 20.3 (diagnostic analysis): the same rule as a doctor's EHR read. The caller must be a doctor, the patient
        must have an active profile at this provider (else 404, never revealing other providers), and the doctor needs
        ehr.record.view and a verified care relationship with the patient."""
        if staff.role != "doctor":
            raise _error(status.HTTP_403_FORBIDDEN, "STAFF_PERMISSION_DENIED", "Only a doctor may request a diagnostic analysis.")
        self._require_patient(staff, patient_id)
        self._require_care_relationship(staff, patient_id)

    # ============================================================ audit
    def _audited(
        self,
        *,
        staff: StaffContext,
        patient_id: int,
        action: str,
        resource_type: str,
        call: Callable[[], T],
        resource_id: str | None = None,
    ) -> T:
        def record(outcome: str) -> None:
            self.audit.record(
                provider_id=staff.provider_id,
                user_id=staff.user_id,
                membership_id=staff.membership_id,
                patient_id=patient_id,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                outcome=outcome,
            )

        try:
            result = call()
        except HTTPException as exc:
            outcome = (
                "not_found" if exc.status_code == status.HTTP_404_NOT_FOUND
                else "denied" if exc.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
                else "error"
            )
            try:
                record(outcome)
            except Exception:  # never hide the real answer behind an audit failure
                logger.exception("staff_ehr audit write failed action=%s outcome=%s", action, outcome)
            raise
        except Exception:
            try:
                record("error")
            except Exception:
                logger.exception("staff_ehr audit write failed action=%s outcome=error", action)
            raise

        try:
            record("success")
        except Exception as exc:
            logger.exception("staff_ehr audit write failed action=%s outcome=success", action)
            raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "AUDIT_UNAVAILABLE",
                         "The record cannot be shown because the access could not be recorded.") from exc
        return result

    # ============================================================ visits
    def list_visits(self, *, staff: StaffContext, patient_id: int, limit: int, offset: int) -> VisitListResponse:
        def call() -> VisitListResponse:
            self._require_role(staff, VISIT_READERS)
            self._require_patient(staff, patient_id)
            self._require_care_relationship(staff, patient_id)
            rows, total = self.repository.list_visits(provider_id=staff.provider_id, patient_id=patient_id, limit=limit, offset=offset)
            return VisitListResponse(items=[VisitOut(**dict(r)) for r in rows], total=total, limit=limit, offset=offset)

        return self._audited(staff=staff, patient_id=patient_id, action="ehr.visits.list", resource_type="ehr_encounter", call=call)

    # ============================================================ approved clinical notes (online consultations)
    def list_approved_clinical_notes(self, *, staff: StaffContext, patient_id: int, limit: int, offset: int) -> ApprovedClinicalNoteListResponse:
        """Doctor only, with a verified care relationship (the same rule as visits), audited like every EHR read. Approved notes only."""
        def call() -> ApprovedClinicalNoteListResponse:
            self._require_role(staff, VISIT_READERS)
            self._require_patient(staff, patient_id)
            self._require_care_relationship(staff, patient_id)
            try:
                bind(self.notes.session, DbActor.doctor(staff))
                rows, total = self.notes.list_approved_clinical_notes(provider_id=staff.provider_id, patient_id=patient_id, limit=limit, offset=offset)
            except DbContextUnavailable:
                raise _error(status.HTTP_503_SERVICE_UNAVAILABLE, "DB_CONTEXT_NOT_CONFIGURED", "This service is not set up to read clinical records yet.") from None
            items = []
            for r in rows:
                verified = is_verified(r["record_json"], r.get("record_sha256"))                # the same rule as the note's own page (SqlNoteRepository.get)
                if not verified:
                    logger.error("staff_ehr clinical_note_integrity_failed")
                version, approval = _approved_version(r["record_json"], r["current_version"]) if verified else (None, {})
                items.append(ApprovedClinicalNoteOut(note_id=r["note_id"], appointment_id=r["appointment_id"], encounter_id=r["encounter_id"], doctor_id=r["doctor_id"],
                                                     version=r["current_version"], approved_at=approval.get("approved_at") or r["updated_at"], soap=version, readable=version is not None,
                                                     integrity="verified" if verified else "unverified"))
            return ApprovedClinicalNoteListResponse(items=items, total=total, limit=limit, offset=offset)

        return self._audited(staff=staff, patient_id=patient_id, action="ehr.clinical_notes.list", resource_type="clinical_note", call=call)

    # ============================================================ reports
    def list_reports(self, *, staff: StaffContext, patient_id: int, limit: int, offset: int) -> ReportListResponse:
        def call() -> ReportListResponse:
            self._require_role(staff, REPORT_LIST_READERS)
            lab_branches = self._lab_branches(staff) if staff.role == LAB_STAFF else None
            self._require_patient(staff, patient_id)
            if staff.role == DOCTOR:
                self._require_care_relationship(staff, patient_id)
            rows, total = self.repository.list_reports(
                provider_id=staff.provider_id,
                patient_id=patient_id,
                include_radiology=staff.role == DOCTOR,
                lab_branch_ids=lab_branches,
                limit=limit,
                offset=offset,
            )
            return ReportListResponse(items=[ReportSummaryOut(**dict(r)) for r in rows], total=total, limit=limit, offset=offset)

        return self._audited(staff=staff, patient_id=patient_id, action="ehr.reports.list", resource_type="diagnostic_report", call=call)

    def get_lab_report(self, *, staff: StaffContext, patient_id: int, report_id: int) -> LabReportDetailResponse:
        def call() -> LabReportDetailResponse:
            self._require_role(staff, LAB_REPORT_READERS)
            lab_branches = self._lab_branches(staff) if staff.role == LAB_STAFF else None
            self._require_patient(staff, patient_id)
            if staff.role == DOCTOR:
                self._require_care_relationship(staff, patient_id)
            found = self.repository.get_lab_report(provider_id=staff.provider_id, patient_id=patient_id, report_id=report_id)
            if found is None:
                raise _error(status.HTTP_404_NOT_FOUND, "REPORT_NOT_FOUND", "The report was not found.")
            report, branch_id = found
            if lab_branches is not None and branch_id not in lab_branches:
                # outside the reader's branches: indistinguishable from a report that does not exist
                raise _error(status.HTTP_404_NOT_FOUND, "REPORT_NOT_FOUND", "The report was not found.")
            results = self.repository.lab_results(report_id=report.id)
            return LabReportDetailResponse(
                id=report.id,
                document_type=report.document_type,
                status=report.status,
                encounter_id=report.encounter_id,
                branch_id=branch_id,
                unreadable_fields=_json_or_none(report.unreadable_fields_json),
                created_at=report.created_at,
                updated_at=report.updated_at,
                results=[
                    LabResultOut(
                        result_index=r.result_index, panel=r.panel, raw_name=r.raw_name, canonical_name=r.canonical_name,
                        value=r.value, unit=r.unit, reference_min=r.reference_min, reference_max=r.reference_max,
                        reference_text=r.reference_text, flag=r.flag, mapping_status=r.mapping_status,
                    )
                    for r in results
                ],
            )

        return self._audited(staff=staff, patient_id=patient_id, action="ehr.lab_report.view", resource_type="lab_report",
                             resource_id=str(report_id), call=call)

    def get_radiology_report(self, *, staff: StaffContext, patient_id: int, report_id: int) -> RadiologyReportDetailResponse:
        def call() -> RadiologyReportDetailResponse:
            self._require_role(staff, RADIOLOGY_REPORT_READERS)
            self._require_patient(staff, patient_id)
            self._require_care_relationship(staff, patient_id)
            found = self.repository.get_radiology_report(provider_id=staff.provider_id, patient_id=patient_id, report_id=report_id)
            if found is None:
                raise _error(status.HTTP_404_NOT_FOUND, "REPORT_NOT_FOUND", "The report was not found.")
            report, branch_id = found
            assessments = self.repository.assessments(report_id=report.id)
            return RadiologyReportDetailResponse(
                id=report.id,
                modality=report.modality,
                status=report.status,
                encounter_id=report.encounter_id,
                branch_id=branch_id,
                created_at=report.created_at,
                updated_at=report.updated_at,
                assessments=[
                    DiagnosticAssessmentOut(
                        id=a.id, assessment_type=a.assessment_type, classification=a.classification,
                        probabilities=_json_or_none(a.probabilities_json), confidence=a.confidence,
                        model_name=a.model_name, model_version=a.model_version,
                        limitations=_json_or_none(a.limitations_json), created_at=a.created_at,
                    )
                    for a in assessments
                ],
            )

        return self._audited(staff=staff, patient_id=patient_id, action="ehr.radiology_report.view", resource_type="radiology_report",
                             resource_id=str(report_id), call=call)
