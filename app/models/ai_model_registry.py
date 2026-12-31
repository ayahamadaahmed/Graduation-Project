"""ai_diagnostics.ai_models and ai_diagnostics.ai_model_versions: the model registry (Folder 20.2b).

The Backend only READS the registry, to find the registered version of the frozen artifact that produced a result.
Registration itself is an administrator step (Folder 20.2 database package); medmind_api_role may SELECT only the
columns the resolver reads. Both tables have guard triggers, so identities come back through SCOPE_IDENTITY().
"""
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Unicode,
    UnicodeText,
    func,
    text,
)
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# datetime2(0) on SQL Server, a plain DateTime elsewhere (SQLite tests)
DateTime2 = DateTime().with_variant(mssql.DATETIME2(precision=0), "mssql")


class AIModel(Base):
    __tablename__ = "ai_models"
    __table_args__ = (
        UniqueConstraint("model_code", name="UQ_ai_models_code"),
        CheckConstraint(
            "modality IN ('LAB', 'XRAY', 'MRI', 'CT')",
            name="CK_ai_models_modality",
        ),
        {"schema": "ai_diagnostics", "implicit_returning": False},
    )

    model_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_code: Mapped[str] = mapped_column(String(50), nullable=False)
    model_name: Mapped[str] = mapped_column(Unicode(200), nullable=False)
    modality: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str | None] = mapped_column(Unicode(1000), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(DateTime2, nullable=False, server_default=func.sysutcdatetime())


class AIModelVersion(Base):
    __tablename__ = "ai_model_versions"
    __table_args__ = (
        UniqueConstraint("model_id", "version_label", name="UQ_amv_model_version"),
        CheckConstraint("status IN ('retired', 'active', 'draft')", name="CK_amv_status"),
        CheckConstraint("metrics_json IS NULL OR isjson(metrics_json) = 1", name="CK_amv_metrics"),
        {"schema": "ai_diagnostics", "implicit_returning": False},
    )

    model_version_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(Integer, ForeignKey("ai_diagnostics.ai_models.model_id"), nullable=False)
    version_label: Mapped[str] = mapped_column(String(50), nullable=False)
    artifact_uri: Mapped[str | None] = mapped_column(Unicode(500), nullable=True)
    metrics_json: Mapped[str | None] = mapped_column(UnicodeText, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'draft'"))
    released_at: Mapped[datetime | None] = mapped_column(DateTime2, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime2, nullable=False, server_default=func.sysutcdatetime())
