"""ai_diagnostics.diagnostic_assessments: model output for one radiology report.

Folder 20.1: INT IDENTITY key and an integer, schema-qualified foreign key.
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Unicode,
    UnicodeText,
    func,
    text,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from app.db.base import Base


class DiagnosticAssessment(Base):
    __tablename__ = "diagnostic_assessments"

    __table_args__ = (
        Index(
            "IX_diagnostic_assessments_report_created",
            "radiology_report_id",
            "created_at",
        ),
        Index(
            "IX_diagnostic_assessments_model",
            "model_name",
            "model_version",
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name=(
                "CK_diagnostic_assessments_confidence"
            ),
        ),
        CheckConstraint(
            "inference_latency_ms >= 0",
            name=(
                "CK_diagnostic_assessments_latency"
            ),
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

    # One radiology report may have multiple assessments
    # over time, e.g. after a model upgrade.
    radiology_report_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("ai_diagnostics.radiology_reports.id"),
        nullable=False,
    )

    # Current type:
    # radiology_model
    #
    # Kept explicit because this table can later support
    # other diagnostic assessment types.
    assessment_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        server_default=text("'radiology_model'"),
    )

    # Model classification only.
    #
    # Examples:
    # normal
    # pneumonia
    # glioma
    # meningioma
    # notumor
    # pituitary
    # cyst
    # stone
    # tumor
    classification: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    # JSON object.
    #
    # Example:
    # {
    #   "normal": 0.78,
    #   "pneumonia": 0.22
    # }
    probabilities_json: Mapped[str] = mapped_column(
        UnicodeText,
        nullable=False,
    )

    confidence: Mapped[Decimal] = mapped_column(
        Numeric(
            precision=9,
            scale=8,
        ),
        nullable=False,
    )

    inference_latency_ms: Mapped[Decimal] = mapped_column(
        Numeric(
            precision=12,
            scale=3,
        ),
        nullable=False,
    )

    model_name: Mapped[str] = mapped_column(
        Unicode(150),
        nullable=False,
    )

    model_version: Mapped[str] = mapped_column(
        Unicode(100),
        nullable=False,
    )

    # JSON array of model limitations.
    #
    # Example:
    # [
    #   "Decision-support classification only.",
    #   "Not a substitute for radiologist review."
    # ]
    limitations_json: Mapped[str] = mapped_column(
        UnicodeText,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.sysutcdatetime(),
    )