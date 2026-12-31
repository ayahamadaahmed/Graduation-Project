from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, Numeric, String, func, text
from sqlalchemy.dialects.mssql import NVARCHAR, UNIQUEIDENTIFIER
from sqlalchemy.orm import Mapped, mapped_column

from sqlalchemy import Integer

from app.db.base import Base


class Branch(Base):
    __tablename__ = "branches"
    __table_args__ = {"schema": "booking_ai", "implicit_returning": False}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )
    provider_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name_ar: Mapped[str] = mapped_column(NVARCHAR(400), nullable=False)
    name_en: Mapped[str] = mapped_column(NVARCHAR(400), nullable=False)
    address_ar: Mapped[str | None] = mapped_column(
        NVARCHAR(1000),
        nullable=True,
    )
    address_en: Mapped[str | None] = mapped_column(
        NVARCHAR(1000),
        nullable=True,
    )
    governorate: Mapped[str | None] = mapped_column(
        NVARCHAR(200),
        nullable=True,
    )
    latitude: Mapped[float | None] = mapped_column(Numeric, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Numeric, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    whatsapp = None  # not stored: the database has no such column (deferred)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False)

    # exist in the database (the MRN code is required to issue patient file numbers; created_at and updated_at have defaults)
    mrn_code = None  # not stored: the database has no such column (deferred)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, server_default=text("GETDATE()"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, server_default=text("GETDATE()"), onupdate=func.getdate())
