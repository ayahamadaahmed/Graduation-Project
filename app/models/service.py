from decimal import Decimal

from sqlalchemy import Boolean, Integer, Numeric, String, Text
from sqlalchemy.dialects.mssql import NVARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Service(Base):
    __tablename__ = "services"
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
    name_ar: Mapped[str] = mapped_column(NVARCHAR(300), nullable=False)
    name_en: Mapped[str] = mapped_column(NVARCHAR(300), nullable=False)
    voice_label_ar = None  # not stored: the database has no such column (deferred)

    voice_label_en = None  # not stored: the database has no such column (deferred)

    voice_featured_rank = None  # not stored: the database has no such column (deferred)
    description_ar: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    price: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    service_type: Mapped[str] = mapped_column(String(30), nullable=False)
    requires_preparation: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )
    preparation_instructions_ar: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    preparation_instructions_en: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False)
