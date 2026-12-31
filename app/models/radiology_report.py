"""ai_diagnostics.radiology_reports: one radiology study (one per attachment).

Folder 20.1: mapped to the real table with an INT IDENTITY key and integer,
schema-qualified foreign keys. The composite scope keys of the database
(FK_radiology_reports_diagnostic_attachment_tenant, FK_p2_rad_attachment_scope,
FK_p2_rad_attachment_visit, FK_radiology_reports_encounter_tenant,
FK_p2_radiology_encounter_scope) are enforced by SQL Server and not repeated here.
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
    func,
    text,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from app.db.base import Base


class RadiologyReport(Base):
    __tablename__ = "radiology_reports"

    __table_args__ = (
        UniqueConstraint(
            "diagnostic_attachment_id",
            name=(
                "UQ_radiology_reports_diagnostic_attachment"
            ),
        ),
        CheckConstraint(
            "encounter_id IS NULL OR patient_id IS NOT NULL",
            name="CK_p2_radiology_encounter_patient",
        ),
        Index(
            "IX_radiology_reports_patient_created",
            "patient_id",
            "created_at",
        ),
        Index(
            "IX_radiology_reports_provider_created",
            "provider_id",
            "created_at",
        ),
        {
            "schema": "ai_diagnostics",
            "implicit_returning": False,
        },
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    # Nullable because an image may be uploaded before
    # patient identity has been resolved.
    patient_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("accounts.patients.id"),
        nullable=True,
    )

    provider_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("booking_ai.providers.id"),
        nullable=False,
    )

    encounter_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("medical_records.ehr_encounters.id"),
        nullable=True,
    )

    # Original uploaded image.
    diagnostic_attachment_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("ai_diagnostics.diagnostic_attachments.id"),
        nullable=False,
    )

    # chest_xray, brain_mri or kidney_ct.
    modality: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    # pending, processing, processed, failed.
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
