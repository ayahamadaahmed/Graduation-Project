from datetime import date, time
from typing import Literal

from pydantic import BaseModel, Field

from app.core.ids import EntityId


class LabBookingRequest(BaseModel):
    national_id: str = Field(
        min_length=14,
        max_length=14,
    )
    lab_slot_id: EntityId
    service_ids: list[EntityId] = Field(
        min_length=1,
        max_length=20,
    )
    channel: Literal[
        "web", "mobile", "voice", "whatsapp"
    ]
    notes: str | None = Field(
        default=None,
        max_length=2000,
    )
    created_by_type: Literal[
        "patient", "ai_agent", "staff", "system"
    ] = "ai_agent"
    created_by_reference: str | None = Field(
        default=None,
        max_length=100,
    )


class LabBookingResponse(BaseModel):
    appointment_id: EntityId
    appointment_reference: str
    lab_order_id: EntityId
    lab_slot_id: EntityId
    service_ids: list[EntityId]
    patient_code: str
    branch_medical_record_number: str
    scheduled_date: date
    start_time: time
    end_time: time
    status: Literal["confirmed"] = "confirmed"
    consultation_mode: Literal["in_person"] = "in_person"

class LabAvailableSlot(BaseModel):
    id: EntityId
    branch_id: EntityId
    slot_date: date
    start_time: time
    end_time: time
    remaining_capacity: int = Field(ge=1)


class LabSlotsResponse(BaseModel):
    provider_id: EntityId
    slot_date: date
    slots: list[LabAvailableSlot]    