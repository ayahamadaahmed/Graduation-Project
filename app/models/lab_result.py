"""ai_diagnostics.lab_results: one extracted value of a laboratory report.

Folder 20.1: INT IDENTITY key, integer schema-qualified foreign key and the
nullable lab_order_item_id column.
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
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


class LabResult(Base):
    __tablename__ = "lab_results"

    __table_args__ = (
        UniqueConstraint(
            "lab_report_id",
            "result_index",
            name="UQ_lab_results_report_index",
        ),
        Index(
            "IX_lab_results_report",
            "lab_report_id",
        ),
        Index(
            "IX_lab_results_canonical_name",
            "canonical_name",
        ),
        {
            "schema": "ai_diagnostics",
            # trg_lab_results_item_matches_report is an AFTER trigger: an
            # OUTPUT clause without INTO is not allowed on this table.
            "implicit_returning": False,
        },
    )

    # INT IDENTITY(1,1): assigned by SQL Server.
    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    # Parent laboratory report.
    lab_report_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("ai_diagnostics.lab_reports.id"),
        nullable=False,
    )

    # Optional link to booking_ai.lab_order_items (FK_lab_results_order_item).
    # Read only: Folder 20.1 never sets it.
    lab_order_item_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    # Preserve original order from the uploaded report.
    result_index: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    # Examples:
    # cbc
    # renal
    # glycemic
    # liver
    # lipid
    #
    # Nullable for an unmapped test.
    panel: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    # Original text extracted from the report.
    # Example: HGB
    raw_name: Mapped[str] = mapped_column(
        Unicode(200),
        nullable=False,
    )

    # Normalized MedMind name.
    # Example: hemoglobin
    #
    # Nullable if the test could not be mapped.
    canonical_name: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    # Nullable because an extracted field can be unreadable.
    value: Mapped[Decimal | None] = mapped_column(
        Numeric(
            precision=18,
            scale=6,
        ),
        nullable=True,
    )

    unit: Mapped[str | None] = mapped_column(
        Unicode(50),
        nullable=True,
    )

    reference_min: Mapped[Decimal | None] = mapped_column(
        Numeric(
            precision=18,
            scale=6,
        ),
        nullable=True,
    )

    reference_max: Mapped[Decimal | None] = mapped_column(
        Numeric(
            precision=18,
            scale=6,
        ),
        nullable=True,
    )

    # Preserve report-provided range text exactly.
    # Example:
    # "12 - 16"
    # "< 5.7"
    reference_text: Mapped[str | None] = mapped_column(
        Unicode(200),
        nullable=True,
    )

    # low / normal / high / unknown
    flag: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        server_default=text("'unknown'"),
    )

    # mapped
    # unmapped
    # unreadable
    mapping_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.sysutcdatetime(),
    )