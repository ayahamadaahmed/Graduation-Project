"""ai_diagnostics.lab_reports: one laboratory report (one per attachment).

Folder 20.1: INT IDENTITY key, integer schema-qualified foreign keys and the
nullable lab_order_id column. The composite scope keys of the database
(FK_lab_reports_*_tenant, FK_p2_lab_*, FK_lab_reports_order_scope) are enforced
by SQL Server and not repeated here.
"""
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    UnicodeText,
    func,
    text,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from app.db.base import Base


class LabReport(Base):
    __tablename__ = "lab_reports"

    __table_args__ = (
        UniqueConstraint(
            "diagnostic_attachment_id",
            name=(
                "UQ_lab_reports_diagnostic_attachment"
            ),
        ),
        Index(
            "IX_lab_reports_patient_created",
            "patient_id",
            "created_at",
        ),
        Index(
            "IX_lab_reports_provider_created",
            "provider_id",
            "created_at",
        ),
        CheckConstraint(
            "encounter_id IS NULL OR patient_id IS NOT NULL",
            name="CK_p2_lab_encounter_patient",
        ),
        CheckConstraint(
            "lab_order_id IS NULL OR patient_id IS NOT NULL",
            name="CK_lab_reports_order_needs_patient",
        ),
        {
            "schema": "ai_diagnostics",
            "implicit_returning": False,
        },
    )

    # INT IDENTITY(1,1): assigned by SQL Server.
    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    # ========================================================
    # GLOBAL PATIENT
    #
    # Nullable initially because a report may be uploaded
    # before National ID resolution.
    # ========================================================

    patient_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("accounts.patients.id"),
        nullable=True,
    )

    # ========================================================
    # SOURCE PROVIDER
    #
    # Lab / hospital / clinic that owns the report.
    # ========================================================

    provider_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("booking_ai.providers.id"),
        nullable=False,
    )

    # ========================================================
    # EHR TIMELINE
    # ========================================================

    encounter_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("medical_records.ehr_encounters.id"),
        nullable=True,
    )

    # ========================================================
    # ORIGINAL FILE
    # ========================================================

    diagnostic_attachment_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("ai_diagnostics.diagnostic_attachments.id"),
        nullable=False,
    )

    # Optional link to booking_ai.lab_orders (FK_lab_reports_order_scope in
    # the database, together with provider and patient). Read only: Folder
    # 20.1 never sets it, and booking_ai.lab_orders has no ORM model here.
    lab_order_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    # ========================================================
    # EXTRACTION
    #
    # Examples:
    # cbc
    # renal
    # glycemic
    # liver
    # lipid
    #
    # Could also be unknown/combined, so do not use
    # a restrictive DB enum here.
    # ========================================================

    document_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    # Raw extractor-level unreadable field names.
    #
    # Stored as JSON text so we do not lose information
    # reported by ExtractedLabReport.unreadable_fields.
    unreadable_fields_json: Mapped[
        str | None
    ] = mapped_column(
        UnicodeText,
        nullable=True,
    )

    # ========================================================
    # PROCESSING LIFECYCLE
    #
    # pending
    # processing
    # processed
    # failed
    # ========================================================

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'pending'"),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.sysutcdatetime(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.sysutcdatetime(),
        onupdate=func.sysutcdatetime(),
    )