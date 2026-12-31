"""Read-only queries behind the staff patient-record routes (Step 1: staff EHR read).

Every query is bound to ONE provider (the verified tenant) and ONE patient, so a row of another provider or another patient is never
returned, whatever ids the caller sends. Nothing here writes or commits.

The ``appointments`` table has no ORM model in this Backend, so the care-relationship check uses a lightweight table construct with
only the columns it needs (parameterized; no SQL text is built from input).
"""
from __future__ import annotations


from sqlalchemy import (
    String,
    column,
    func,
    literal_column,
    select,
    table,
    union_all,
)
from sqlalchemy.orm import Session

from app.models.branch import Branch
from app.models.diagnostic_assessment import DiagnosticAssessment
from app.models.doctor import Doctor
from app.models.ehr_encounter import EHREncounter
from app.models.lab_report import LabReport
from app.models.lab_result import LabResult
from app.models.patient_provider_profile import PatientProviderProfile
from app.models.radiology_report import RadiologyReport

# appointment statuses that prove a doctor actually took the patient on (pending, cancelled and no_show do not)
CARE_RELATIONSHIP_APPOINTMENT_STATUSES = ("confirmed", "completed")

_appointments = table(
    "appointments",
    column("provider_id"),
    column("patient_id"),
    column("doctor_id"),
    column("status"),
    schema="booking_ai",
)


class StaffEHRRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------ access
    def _any(self, statement) -> bool:
        # SELECT TOP 1 1 ... on SQL Server (portable; no EXISTS in the select list, which T-SQL does not accept)
        return self.session.scalar(statement.limit(1)) is not None

    def has_active_profile(self, *, provider_id: int, patient_id: int) -> bool:
        return self._any(select(literal_column("1")).select_from(PatientProviderProfile).where(
            PatientProviderProfile.provider_id == provider_id,
            PatientProviderProfile.patient_id == patient_id,
            PatientProviderProfile.is_active == True,  # noqa: E712
        ))

    def doctor_has_care_relationship(self, *, provider_id: int, patient_id: int, doctor_id: int) -> bool:
        """True when, at this provider, the doctor has an encounter with the patient or a confirmed / completed appointment."""
        if self._any(select(literal_column("1")).select_from(EHREncounter).where(
            EHREncounter.provider_id == provider_id,
            EHREncounter.patient_id == patient_id,
            EHREncounter.doctor_id == doctor_id,
        )):
            return True
        return self._any(select(literal_column("1")).select_from(_appointments).where(
            _appointments.c.provider_id == provider_id,
            _appointments.c.patient_id == patient_id,
            _appointments.c.doctor_id == doctor_id,
            _appointments.c.status.in_(CARE_RELATIONSHIP_APPOINTMENT_STATUSES),
        ))

    # ------------------------------------------------------------ visits
    def list_approved_clinical_notes(self, *, provider_id: int, patient_id: int, limit: int, offset: int) -> tuple[list, int]:
        """Clinical notes the DOCTOR APPROVED (status 'approved'; a draft, a rejected or a regeneration-requested note never appears here), newest first.
        Bound to ONE provider (the verified tenant) and ONE patient. ``record_json`` is returned with its digest so the service can check it and show the approved SOAP."""
        from app.clinical_notes.note_store import clinical_notes as notes

        c = notes.c
        filters = (c.provider_id == provider_id, c.patient_id == patient_id, c.status == "approved")
        statement = (select(c.note_id, c.appointment_id, c.encounter_id, c.doctor_id, c.current_version, c.updated_at, c.record_json, c.record_sha256)
                     .where(*filters).order_by(c.updated_at.desc(), c.note_id).offset(offset).limit(limit))
        rows = list(self.session.execute(statement).mappings())
        total = int(self.session.scalar(select(func.count()).select_from(notes).where(*filters)) or 0)
        return rows, total

    def list_visits(self, *, provider_id: int, patient_id: int, limit: int, offset: int) -> tuple[list, int]:
        filters = (EHREncounter.provider_id == provider_id, EHREncounter.patient_id == patient_id)
        statement = (
            select(
                EHREncounter.id,
                EHREncounter.encounter_type,
                EHREncounter.status,
                EHREncounter.started_at,
                EHREncounter.ended_at,
                EHREncounter.branch_id,
                Branch.name_en.label("branch_name_en"),
                Branch.name_ar.label("branch_name_ar"),
                EHREncounter.doctor_id,
                Doctor.full_name_en.label("doctor_name_en"),
                Doctor.full_name_ar.label("doctor_name_ar"),
            )
            .outerjoin(Branch, (Branch.id == EHREncounter.branch_id) & (Branch.provider_id == provider_id))
            .outerjoin(Doctor, (Doctor.id == EHREncounter.doctor_id) & (Doctor.provider_id == provider_id))
            .where(*filters)
            .order_by(EHREncounter.started_at.desc(), EHREncounter.id)
            .offset(offset)
            .limit(limit)
        )
        rows = list(self.session.execute(statement).mappings())
        total = int(self.session.scalar(select(func.count()).select_from(EHREncounter).where(*filters)) or 0)
        return rows, total

    # ------------------------------------------------------------ reports
    def _lab_summaries(self, *, provider_id: int, patient_id: int, branch_ids: frozenset[int] | None):
        statement = (
            select(
                LabReport.id.label("id"),
                literal_column("'lab'", String(10)).label("kind"),
                LabReport.document_type.label("subtype"),
                LabReport.status.label("status"),
                LabReport.encounter_id.label("encounter_id"),
                EHREncounter.branch_id.label("branch_id"),
                LabReport.created_at.label("created_at"),
            )
            .outerjoin(EHREncounter, (EHREncounter.id == LabReport.encounter_id) & (EHREncounter.provider_id == provider_id))
            .where(LabReport.provider_id == provider_id, LabReport.patient_id == patient_id)
        )
        if branch_ids is not None:
            # branch-bound reader: only reports whose visit took place in a granted branch (no visit or no branch = not visible)
            statement = statement.where(EHREncounter.branch_id.in_(sorted(branch_ids)))
        return statement

    def _radiology_summaries(self, *, provider_id: int, patient_id: int):
        return (
            select(
                RadiologyReport.id.label("id"),
                literal_column("'radiology'", String(10)).label("kind"),
                RadiologyReport.modality.label("subtype"),
                RadiologyReport.status.label("status"),
                RadiologyReport.encounter_id.label("encounter_id"),
                EHREncounter.branch_id.label("branch_id"),
                RadiologyReport.created_at.label("created_at"),
            )
            .outerjoin(EHREncounter, (EHREncounter.id == RadiologyReport.encounter_id) & (EHREncounter.provider_id == provider_id))
            .where(RadiologyReport.provider_id == provider_id, RadiologyReport.patient_id == patient_id)
        )

    def list_reports(
        self,
        *,
        provider_id: int,
        patient_id: int,
        include_radiology: bool,
        lab_branch_ids: frozenset[int] | None,
        limit: int,
        offset: int,
    ) -> tuple[list, int]:
        parts = [self._lab_summaries(provider_id=provider_id, patient_id=patient_id, branch_ids=lab_branch_ids)]
        if include_radiology:
            parts.append(self._radiology_summaries(provider_id=provider_id, patient_id=patient_id))
        combined = (union_all(*parts) if len(parts) > 1 else parts[0]).subquery("reports")
        rows = list(self.session.execute(
            select(combined).order_by(combined.c.created_at.desc(), combined.c.id).offset(offset).limit(limit)
        ).mappings())
        total = int(self.session.scalar(select(func.count()).select_from(combined)) or 0)
        return rows, total

    def get_lab_report(self, *, provider_id: int, patient_id: int, report_id: int) -> tuple[LabReport, int | None] | None:
        row = self.session.execute(
            select(LabReport, EHREncounter.branch_id)
            .outerjoin(EHREncounter, (EHREncounter.id == LabReport.encounter_id) & (EHREncounter.provider_id == provider_id))
            .where(LabReport.id == report_id, LabReport.provider_id == provider_id, LabReport.patient_id == patient_id)
        ).first()
        return (row[0], row[1]) if row is not None else None

    def lab_results(self, *, report_id: int) -> list[LabResult]:
        return list(self.session.scalars(
            select(LabResult).where(LabResult.lab_report_id == report_id).order_by(LabResult.result_index)))

    def get_radiology_report(self, *, provider_id: int, patient_id: int, report_id: int) -> tuple[RadiologyReport, int | None] | None:
        row = self.session.execute(
            select(RadiologyReport, EHREncounter.branch_id)
            .outerjoin(EHREncounter, (EHREncounter.id == RadiologyReport.encounter_id) & (EHREncounter.provider_id == provider_id))
            .where(RadiologyReport.id == report_id, RadiologyReport.provider_id == provider_id, RadiologyReport.patient_id == patient_id)
        ).first()
        return (row[0], row[1]) if row is not None else None

    def assessments(self, *, report_id: int) -> list[DiagnosticAssessment]:
        return list(self.session.scalars(
            select(DiagnosticAssessment)
            .where(DiagnosticAssessment.radiology_report_id == report_id)
            .order_by(DiagnosticAssessment.created_at, DiagnosticAssessment.id)))
