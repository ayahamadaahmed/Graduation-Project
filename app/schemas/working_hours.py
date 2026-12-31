from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.ids import EntityId


class WorkingHourCreate(BaseModel):
    doctor_id: EntityId
    branch_id: EntityId

    # 0 = Monday, 6 = Sunday
    day_of_week: int = Field(
        ge=0,
        le=6,
    )

    start_time: time
    end_time: time

    slot_duration_minutes: int = Field(
        default=30,
        ge=5,
        le=240,
    )

    # in-clinic or online visits; slots made from these hours carry the same mode
    consultation_mode: Literal["in_person", "online"] = "in_person"

    @model_validator(mode="after")
    def validate_time_range(self) -> "WorkingHourCreate":
        if self.end_time <= self.start_time:
            raise ValueError(
                "end_time must be after start_time"
            )

        return self


class WorkingHourOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: EntityId
    provider_id: EntityId
    doctor_id: EntityId
    branch_id: EntityId

    day_of_week: int
    start_time: time
    end_time: time
    slot_duration_minutes: int
    consultation_mode: str = "in_person"

    is_active: bool
    created_at: datetime
    updated_at: datetime


class SlotGenerationRequest(BaseModel):
    date_from: date
    date_to: date

    doctor_id: EntityId | None = None
    branch_id: EntityId | None = None

    @model_validator(mode="after")
    def validate_date_range(self) -> "SlotGenerationRequest":
        if self.date_to < self.date_from:
            raise ValueError(
                "date_to must be on or after date_from"
            )

        days_count = (
            self.date_to - self.date_from
        ).days

        if days_count > 90:
            raise ValueError(
                "The generation range cannot exceed 90 days"
            )

        return self


class LabSlotGenerationResultOut(BaseModel):
    provider_id: EntityId
    date_from: date
    date_to: date

    branches: int
    created_slots: int
    skipped_existing_slots: int
    skipped_dates: list[str]


class SlotGenerationResult(BaseModel):
    provider_id: EntityId
    date_from: date
    date_to: date

    working_hours_used: int
    created_slots: int
    skipped_existing_slots: int    