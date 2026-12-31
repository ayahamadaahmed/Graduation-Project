from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, String
from sqlalchemy.dialects.mssql import NVARCHAR, UNIQUEIDENTIFIER
from sqlalchemy.orm import Mapped, mapped_column

from sqlalchemy import Integer

from app.db.base import Base


class Provider(Base):
    __tablename__ = "providers"
    __table_args__ = {"schema": "booking_ai"}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )
    tenant_key: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(NVARCHAR(400), nullable=False)
    slug: Mapped[str] = mapped_column(String(150), nullable=False)
    org_type: Mapped[str] = mapped_column(String(30), nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    default_language: Mapped[str] = mapped_column(String(5), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    address = None  # not stored: the database has no such column (deferred)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    # exist in the database (Phase 1 migration V1_001 and the later name_ar column); needed by the Platform Admin routes
    sector_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    name_ar: Mapped[str | None] = mapped_column(NVARCHAR(200), nullable=True)
