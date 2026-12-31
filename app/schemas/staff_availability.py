"""Shapes of the staff-side availability routes (Receptionist Booking). No patient data appears in any of them."""
from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.ids import EntityId

MAX_SLOT_IDS = 200
MAX_RANGE_DAYS = 31


class SlotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: EntityId
    doctor_id: EntityId
    branch_id: EntityId
    slot_date: date
    start_time: time
    end_time: time
    status: str
    consultation_mode: str | None = None


class SlotsResponse(BaseModel):
    date_from: date
    date_to: date
    count: int
    slots: list[SlotOut]


class SlotIdsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot_ids: list[EntityId] = Field(min_length=1, max_length=MAX_SLOT_IDS)


class SkippedSlot(BaseModel):
    slot_id: EntityId
    reason: str          # not_found | booked | held | already_blocked | not_blocked | past | unavailable


class SlotChangeResult(BaseModel):
    changed: list[EntityId]
    skipped: list[SkippedSlot]


class DoctorUnavailabilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doctor_id: EntityId
    branch_id: EntityId
    date_from: date
    date_to: date
    start_time: time | None = None
    end_time: time | None = None

    @model_validator(mode="after")
    def check(self) -> "DoctorUnavailabilityRequest":
        if self.date_to < self.date_from:
            raise ValueError("date_to must not be before date_from")
        if (self.date_to - self.date_from).days >= MAX_RANGE_DAYS:
            raise ValueError(f"the range may not exceed {MAX_RANGE_DAYS} days")
        if (self.start_time is None) != (self.end_time is None):
            raise ValueError("start_time and end_time must be given together")
        if self.start_time is not None and self.end_time <= self.start_time:
            raise ValueError("end_time must be after start_time")
        return self


class KeptAppointment(BaseModel):
    appointment_reference: str
    slot_id: EntityId
    scheduled_date: date
    start_time: time
    end_time: time


class DoctorUnavailabilityResult(BaseModel):
    blocked_count: int
    blocked_slot_ids: list[EntityId]
    # existing appointments are NEVER cancelled, moved or deleted by this operation: they are listed so a person decides what to do
    appointments_kept: list[KeptAppointment]
    held_slots_left_alone: int


class WorkingHoursImpact(BaseModel):
    working_hours_id: EntityId
    from_date: date
    slots_by_status: dict[str, int]
    note: str = "Changing or switching off working hours never changes existing slots or appointments."