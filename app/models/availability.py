from datetime import date, time

from sqlalchemy import Integer
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import Date, Time

from app.db.base import Base


class DoctorAvailabilitySlot(Base):
    __tablename__ = "doctor_availability_slots"
    __table_args__ = {"schema": "booking_ai", "implicit_returning": False}

    # This is a partial mapping of the existing table. SQLAlchemy only
    # selects the mapped columns, so the table can safely have extra fields.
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
    slot_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    consultation_mode: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )
