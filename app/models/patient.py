from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    LargeBinary,
    String,
    Unicode,
    func,
    text,
)
from sqlalchemy.dialects.mssql import UNIQUEIDENTIFIER
from sqlalchemy.orm import Mapped, mapped_column

from sqlalchemy import Integer, event, inspect

from app.db.base import Base


class Patient(Base):
    __tablename__ = "patients"
    __table_args__ = {"schema": "accounts", "implicit_returning": False}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    patient_code: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    # Deterministic value used for patient lookup.
    national_id_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    # Encrypted national ID. Never expose it in responses.
    national_id_encrypted: Mapped[bytes] = mapped_column(
        LargeBinary,
        nullable=False,
    )

    national_id_last4: Mapped[str] = mapped_column(
        String(4),
        nullable=False,
    )

    full_name_ar: Mapped[str] = mapped_column(
        Unicode(200),
        nullable=False,
    )

    full_name_en: Mapped[str | None] = mapped_column(
        Unicode(200),
        nullable=True,
    )

    date_of_birth: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
    )

    gender: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
    )

    phone: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    email: Mapped[str | None] = mapped_column(
        String(254),
        nullable=True,
    )

    # Set when the patient activates an account: the e-mail is then the login e-mail and can no longer change.
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)

    preferred_language: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
    )

    location: Mapped[str | None] = mapped_column(
        Unicode(150),
        nullable=True,
    )

    digital_literacy_flag: Mapped[str | None] = mapped_column(
        String(20),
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

    @property
    def masked_national_id(self) -> str:
        return f"{'*' * 10}{self.national_id_last4}"


@event.listens_for(Patient, "before_update")
def _fixed_login_email(mapper, connection, patient) -> None:
    if patient.email_verified_at is not None and inspect(patient).attrs.email.history.has_changes():
        raise ValueError("The login email of a patient account cannot be changed.")
