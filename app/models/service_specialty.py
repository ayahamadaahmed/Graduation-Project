"""Mapped class for the existing table dbo.service_specialties (it had no ORM class): which specialties a service belongs to."""
from datetime import datetime

from sqlalchemy import Integer
from sqlalchemy import DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ServiceSpecialty(Base):
    __tablename__ = "service_specialties"
    __table_args__ = {"schema": "booking_ai"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_id: Mapped[int] = mapped_column(Integer, nullable=False)
    service_id: Mapped[int] = mapped_column(Integer, nullable=False)
    specialty_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # NOT NULL with a database default (SQL Server check 2026-11-03): never sent as NULL, the database fills it
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.sysutcdatetime())