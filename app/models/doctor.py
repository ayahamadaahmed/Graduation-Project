from decimal import Decimal

from sqlalchemy import Boolean, Integer, Numeric, String, Text
from sqlalchemy.dialects.mssql import NVARCHAR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Doctor(Base):
    __tablename__ = "doctors"
    __table_args__ = {"schema": "booking_ai", "implicit_returning": False}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )
    provider_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    specialty_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    full_name_ar: Mapped[str] = mapped_column(NVARCHAR(400), nullable=False)
    full_name_en: Mapped[str] = mapped_column(NVARCHAR(400), nullable=False)
    license_number: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )
    bio_ar: Mapped[str | None] = mapped_column(Text, nullable=True)
    bio_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    consultation_fee: Mapped[Decimal | None] = mapped_column(
        Numeric,
        nullable=True,
    )
    teleconsultation_fee: Mapped[Decimal | None] = mapped_column(
        Numeric,
        nullable=True,
    )
    experience_years: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    gender: Mapped[str | None] = mapped_column(String(10), nullable=True)
    photo_url = None  # not stored: the database has no such column (deferred)
    rating_avg: Mapped[Decimal | None] = mapped_column(
        Numeric,
        nullable=True,
    )
    review_count: Mapped[int] = mapped_column(Integer, nullable=False)
    accepting_new_patients: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )
    verification_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False)


class DoctorBranch(Base):
    __tablename__ = "doctor_branches"
    __table_args__ = {"schema": "booking_ai"}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )
    provider_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    doctor_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    branch_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    is_primary = False  # not stored: the database has no such column (deferred)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False)


class DoctorService(Base):
    __tablename__ = "doctor_services"
    __table_args__ = {"schema": "booking_ai"}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )
    provider_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    doctor_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    service_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    fee_override = None  # not stored: the database has no such column (deferred)
    duration_override_minutes = None  # not stored: the database has no such column (deferred)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False)
