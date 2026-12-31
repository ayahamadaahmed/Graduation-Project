from datetime import datetime

from sqlalchemy import (
    DateTime,
    Integer,
    ForeignKey,
    Index,
    String,
    func,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)

from app.db.base import Base


class EHREncounter(Base):
    __tablename__ = "ehr_encounters"

    __table_args__ = (
        Index(
            "IX_ehr_encounters_patient_started",
            "patient_id",
            "started_at",
        ),
        Index(
            "IX_ehr_encounters_provider_started",
            "provider_id",
            "started_at",
        ),
        {"schema": "medical_records"},
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    # Global patient identity.
    patient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("accounts.patients.id"),
        nullable=False,
    )

    # Provider where this encounter occurred.
    provider_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("booking_ai.providers.id"),
        nullable=False,
    )

    # Optional because some encounters,
    # such as lab visits, may not have a doctor.
    doctor_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("booking_ai.doctors.id"),
        nullable=True,
    )

    # Optional because not every encounter
    # necessarily happens at a physical branch.
    branch_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("booking_ai.branches.id"),
        nullable=True,
    )

    # Existing appointments table currently does not
    # have an ORM model in app/models.
    #
    # Keep a plain reference here for now.
    # Database FK will be reviewed with the migration.
    appointment_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    # Examples:
    # clinic_visit
    # hospital_visit
    # lab
    # radiology
    # telehealth
    encounter_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    # Examples:
    # planned
    # in_progress
    # completed
    # cancelled
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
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