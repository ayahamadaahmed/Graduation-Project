"""ai_diagnostics.ai_predictions: the model output of one diagnostic request (Folder 20.2b).

Written with its request in the radiology persistence transaction. predicted_label, confidence_score and
probabilities_json repeat the canonical assessment (diagnostic_assessments) with a reference to the registered model
version. Insert only for medmind_api_role. The table has a guard trigger (SCOPE_IDENTITY() in the INSERT batch).
"""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    DECIMAL,
    Unicode,
    UnicodeText,
    func,
)
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

DateTime2 = DateTime().with_variant(mssql.DATETIME2(precision=0), "mssql")


class AIPrediction(Base):
    __tablename__ = "ai_predictions"
    __table_args__ = (
        CheckConstraint("confidence_score >= 0 AND confidence_score <= 1", name="CK_ap_confidence"),
        CheckConstraint("probabilities_json IS NULL OR isjson(probabilities_json) = 1", name="CK_ap_prob"),
        {"schema": "ai_diagnostics", "implicit_returning": False},
    )

    prediction_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    request_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ai_diagnostics.diagnostic_requests.request_id"), nullable=False)
    model_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ai_diagnostics.ai_model_versions.model_version_id"), nullable=False)
    # FK_ap_file targets ai_diagnostics.diagnostic_files (no ORM model: the Backend never writes it).
    file_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    predicted_label: Mapped[str] = mapped_column(Unicode(200), nullable=False)
    confidence_score: Mapped[Decimal] = mapped_column(DECIMAL(5, 4), nullable=False)
    probabilities_json: Mapped[str | None] = mapped_column(UnicodeText, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime2, nullable=False, server_default=func.sysutcdatetime())
