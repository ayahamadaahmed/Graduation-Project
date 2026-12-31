"""ai_diagnostics.diagnostic_requests: one AI diagnostic request, linked to its canonical report (Folder 20.2b).

The report tables (radiology_reports + diagnostic_assessments) stay the canonical clinical record. A request row and
its ai_predictions row are written in the SAME transaction for every radiology result, so each result points to the
registered model version that produced it. The Backend only inserts here (medmind_api_role: INSERT, no SELECT,
UPDATE or DELETE). The table has a guard trigger, so request_id comes back through SCOPE_IDENTITY() in the same
batch as the INSERT.

The database also enforces composite tenant keys that are not repeated here: FK_diagnostic_requests_radiology_type_scope
(the request type must be the report's modality, for the same provider and patient), FK_p2_request_rad_visit,
FK_p2_request_encounter_scope, FK_p38_request_branch_scope and FK_p38_request_appointment_scope.
"""
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

DateTime2 = DateTime().with_variant(mssql.DATETIME2(precision=0), "mssql")


class DiagnosticRequest(Base):
    __tablename__ = "diagnostic_requests"
    __table_args__ = (
        CheckConstraint(
            "diagnostic_type IN ('CBC', 'CHEST_XRAY', 'BRAIN_MRI', 'KIDNEY_CT')",
            name="CK_dr_type",
        ),
        CheckConstraint("priority IN ('stat', 'urgent', 'routine')", name="CK_dr_priority"),
        CheckConstraint(
            "status IN ('cancelled', 'failed', 'reviewed', 'under_review', 'ai_completed', 'processing', 'pending')",
            name="CK_dr_status",
        ),
        CheckConstraint(
            "(radiology_report_id IS NULL OR lab_report_id IS NULL) AND (lab_report_id IS NULL OR diagnostic_type = 'CBC')",
            name="CK_p38_request_report_kind",
        ),
        {"schema": "ai_diagnostics", "implicit_returning": False},
    )

    request_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    diagnostic_type: Mapped[str] = mapped_column(String(30), nullable=False)
    patient_id: Mapped[int] = mapped_column(Integer, ForeignKey("accounts.patients.id"), nullable=False)
    provider_id: Mapped[int] = mapped_column(Integer, ForeignKey("booking_ai.providers.id"), nullable=False)
    branch_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("booking_ai.branches.id"), nullable=True)
    encounter_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("medical_records.ehr_encounters.id"), nullable=True)
    # FK_diagnostic_requests_appointment targets booking_ai.appointments.appointment_id (no ORM model here).
    appointment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    radiology_report_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("ai_diagnostics.radiology_reports.id"), nullable=True)
    lab_report_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("ai_diagnostics.lab_reports.id"), nullable=True)
    requested_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    priority: Mapped[str] = mapped_column(String(10), nullable=False, server_default=text("'routine'"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'pending'"))
    requested_at: Mapped[datetime] = mapped_column(DateTime2, nullable=False, server_default=func.sysutcdatetime())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime2, nullable=True)
