from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    String,
    func,
    text,
)
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER
from sqlalchemy.orm import Mapped, mapped_column

from sqlalchemy import Integer

from app.db.base import Base


class PatientProviderProfile(Base):
    __tablename__ = "patient_provider_profiles"
    __table_args__ = {"schema": "booking_ai"}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    patient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("accounts.patients.id"),
        nullable=False,
    )

    provider_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("booking_ai.providers.id"),
        nullable=False,
    )

    medical_record_number: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    preferred_channel: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    consent_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    consent_timestamp: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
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