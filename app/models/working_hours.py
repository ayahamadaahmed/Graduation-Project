from datetime import datetime, time

from sqlalchemy import Boolean, DateTime, Integer, Time
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String
from app.db.base import Base


class DoctorWorkingHour(Base):
    __tablename__ = "doctor_working_hours"
    __table_args__ = {"schema": "booking_ai", "implicit_returning": False}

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

    # 0 = Monday, 6 = Sunday
    day_of_week: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    start_time: Mapped[time] = mapped_column(
        Time,
        nullable=False,
    )

    end_time: Mapped[time] = mapped_column(
        Time,
        nullable=False,
    )

    slot_duration_minutes: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=30,
    )

    consultation_mode: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="in_person",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )