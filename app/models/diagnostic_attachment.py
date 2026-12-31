"""ai_diagnostics.diagnostic_attachments: one uploaded diagnostic image or report.

Folder 20.1: mapped to the real table. ``id`` is an INT IDENTITY that SQL Server
assigns on insert; ``attachment_id`` is the separate public 32-character
reference that the API returns and never changes.

The database also holds composite scope keys that tie provider, patient and
encounter together (FK_diagnostic_attachments_encounter_tenant,
FK_p2_attachment_encounter_scope) and CK_p2_attachment_encounter_patient. They
are enforced by SQL Server and are not repeated here.
"""
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Unicode,
    func,
    text,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from app.db.base import Base


class DiagnosticAttachment(Base):
    __tablename__ = "diagnostic_attachments"

    __table_args__ = (
        UniqueConstraint(
            "attachment_id",
            name=(
                "UQ_diagnostic_attachments_attachment_id"
            ),
        ),
        CheckConstraint(
            "encounter_id IS NULL OR patient_id IS NOT NULL",
            name="CK_p2_attachment_encounter_patient",
        ),
        Index(
            "IX_diagnostic_attachments_patient_created",
            "patient_id",
            "created_at",
        ),
        Index(
            "IX_diagnostic_attachments_provider_session",
            "provider_id",
            "session_id",
        ),
        {
            "schema": "ai_diagnostics",
            # The key comes back through SCOPE_IDENTITY(), not OUTPUT,
            # the same way as every other mapped table with triggers.
            "implicit_returning": False,
        },
    )

    # INT IDENTITY(1,1): assigned by SQL Server, never by the Backend.
    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    # Public-safe reference returned by the upload API
    # (uuid4().hex from DiagnosticAttachmentService).
    attachment_id: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    # Provider that owns the upload operation.
    provider_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("booking_ai.providers.id"),
        nullable=False,
    )

    # Nullable at upload time because the attachment
    # may be uploaded before patient identity is resolved.
    patient_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("accounts.patients.id"),
        nullable=True,
    )

    # Optional link into the longitudinal EHR timeline.
    encounter_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("medical_records.ehr_encounters.id"),
        nullable=True,
    )

    session_id: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    original_filename: Mapped[str] = mapped_column(
        Unicode(255),
        nullable=False,
    )

    content_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    size_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    sha256: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    # Internal storage reference only, e.g. <provider id>/<attachment_id>.jpg.
    # Never expose this value to clients.
    storage_key: Mapped[str] = mapped_column(
        Unicode(500),
        nullable=False,
    )

    # Lifecycle: stored, processing, processed, failed.
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'stored'"),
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
