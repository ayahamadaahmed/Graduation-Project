"""Attachment lifecycle and duplicate lookups for diagnostic analysis (Folder 20.3).

Least privilege: only statements that medmind_api_role may already run (Folder 20.2 set A):
  - SELECT on diagnostic_attachments, radiology_reports and lab_reports;
  - UPDATE of diagnostic_attachments (status, updated_at) only, always filtered by provider_id.
No request or prediction row is read here (the API role cannot read them): a processed radiology report with an encounter
always has its request, because 20.2b writes both in one transaction.

Attachment lifecycle (application rule; the database has no CHECK on this column):
    stored -> processing -> processed
                         -> failed  -> processing (retry)
                         -> stored  (A14: another analysis of the same type won the encounter; nothing was kept)
    processing older than the stale limit -> processing (a crashed worker's claim is taken over)
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.models.diagnostic_attachment import DiagnosticAttachment
from app.models.lab_report import LabReport
from app.models.radiology_report import RadiologyReport

CLAIMABLE = ("stored", "failed")


@dataclass(frozen=True, slots=True)
class ReportRef:
    kind: str            # radiology | pathology
    report_id: int
    patient_id: int | None
    encounter_id: int | None
    status: str


def _radiology_ref(row) -> ReportRef:
    return ReportRef("radiology", int(row.id), row.patient_id, row.encounter_id, row.status)


def _lab_ref(row) -> ReportRef:
    return ReportRef("pathology", int(row.id), row.patient_id, row.encounter_id, row.status)


class DiagnosticAnalysisRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------ lifecycle
    def claim(self, *, attachment_id: int, provider_id: int, now: datetime, stale_before: datetime) -> bool:
        """Atomic: exactly one caller moves the attachment to 'processing'. The caller commits."""
        result = self.session.execute(
            update(DiagnosticAttachment)
            .where(
                DiagnosticAttachment.id == attachment_id,
                DiagnosticAttachment.provider_id == provider_id,
                or_(
                    DiagnosticAttachment.status.in_(CLAIMABLE),
                    and_(DiagnosticAttachment.status == "processing", DiagnosticAttachment.updated_at < stale_before),
                ),
            )
            .values(status="processing", updated_at=now)
            .execution_options(synchronize_session=False)
        )
        return result.rowcount == 1

    def move(self, *, attachment_id: int, provider_id: int, from_status: str, to_status: str, now: datetime) -> int:
        result = self.session.execute(
            update(DiagnosticAttachment)
            .where(
                DiagnosticAttachment.id == attachment_id,
                DiagnosticAttachment.provider_id == provider_id,
                DiagnosticAttachment.status == from_status,
            )
            .values(status=to_status, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        return int(result.rowcount)

    def current_status(self, *, attachment_id: int, provider_id: int) -> str | None:
        return self.session.scalar(
            select(DiagnosticAttachment.status).where(
                DiagnosticAttachment.id == attachment_id, DiagnosticAttachment.provider_id == provider_id)
        )

    # ------------------------------------------------------------ duplicates
    def report_for_attachment(self, *, provider_id: int, attachment_id: int) -> ReportRef | None:
        row = self.session.execute(
            select(RadiologyReport.id, RadiologyReport.patient_id, RadiologyReport.encounter_id, RadiologyReport.status)
            .where(RadiologyReport.provider_id == provider_id, RadiologyReport.diagnostic_attachment_id == attachment_id)
        ).first()
        if row is not None:
            return _radiology_ref(row)
        row = self.session.execute(
            select(LabReport.id, LabReport.patient_id, LabReport.encounter_id, LabReport.status)
            .where(LabReport.provider_id == provider_id, LabReport.diagnostic_attachment_id == attachment_id)
        ).first()
        return _lab_ref(row) if row is not None else None

    def radiology_for_encounter(self, *, provider_id: int, patient_id: int, encounter_id: int, modality: str) -> ReportRef | None:
        """A14: the processed report of this type in this encounter (mirrors UX_diag_requests_one_type_per_encounter)."""
        row = self.session.execute(
            select(RadiologyReport.id, RadiologyReport.patient_id, RadiologyReport.encounter_id, RadiologyReport.status)
            .where(
                RadiologyReport.provider_id == provider_id,
                RadiologyReport.patient_id == patient_id,
                RadiologyReport.encounter_id == encounter_id,
                RadiologyReport.modality == modality,
                RadiologyReport.status == "processed",
            )
            .order_by(RadiologyReport.id)
        ).first()
        return _radiology_ref(row) if row is not None else None

    def same_image_report(
        self, *, kind: str, provider_id: int, patient_id: int, sha256: str, modality: str | None, exclude_attachment_id: int,
    ) -> ReportRef | None:
        """The same image of the same patient, already analysed for the same purpose at this provider."""
        if kind == "radiology":
            row = self.session.execute(
                select(RadiologyReport.id, RadiologyReport.patient_id, RadiologyReport.encounter_id, RadiologyReport.status)
                .join(DiagnosticAttachment, DiagnosticAttachment.id == RadiologyReport.diagnostic_attachment_id)
                .where(
                    DiagnosticAttachment.provider_id == provider_id,
                    DiagnosticAttachment.patient_id == patient_id,
                    DiagnosticAttachment.sha256 == sha256,
                    DiagnosticAttachment.id != exclude_attachment_id,
                    RadiologyReport.provider_id == provider_id,
                    RadiologyReport.modality == modality,
                    RadiologyReport.status == "processed",
                )
                .order_by(RadiologyReport.id)
            ).first()
            return _radiology_ref(row) if row is not None else None
        row = self.session.execute(
            select(LabReport.id, LabReport.patient_id, LabReport.encounter_id, LabReport.status)
            .join(DiagnosticAttachment, DiagnosticAttachment.id == LabReport.diagnostic_attachment_id)
            .where(
                DiagnosticAttachment.provider_id == provider_id,
                DiagnosticAttachment.patient_id == patient_id,
                DiagnosticAttachment.sha256 == sha256,
                DiagnosticAttachment.id != exclude_attachment_id,
                LabReport.provider_id == provider_id,
                LabReport.status == "processed",
            )
            .order_by(LabReport.id)
        ).first()
        return _lab_ref(row) if row is not None else None
