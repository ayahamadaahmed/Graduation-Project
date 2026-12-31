"""One understood message in the form the booking, cancel and reschedule workflows take (understanding/workflow_message.py writes it)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

OperationType = Literal["book_appointment", "cancel_appointment", "reschedule_appointment", "lookup_appointment", "search_appointments"]
Intent = Literal[
    "book_appointment", "cancel_appointment", "reschedule_appointment", "lookup_appointment", "search_appointments",
    "ask_doctor", "ask_service", "ask_available_slots", "ask_working_hours", "ask_provider",
    "provide_specialty", "provide_doctor", "provide_service", "provide_date", "provide_time", "provide_patient_name", "provide_phone",
    "provide_national_id", "provide_appointment_reference",
    "confirm_action", "deny_action", "greeting", "help", "unknown",
]
Confirmation = Literal["yes", "no", "unknown"]


class NLUEntities(BaseModel):
    """Values as the patient wrote them."""

    specialty_name: str | None = None
    doctor_name: str | None = None
    service_name: str | None = None
    date_text: str | None = None
    time_text: str | None = None
    patient_name: str | None = None
    phone: str | None = None
    national_id: str | None = None
    appointment_reference: str | None = None


class NLUResult(BaseModel):
    intent: Intent
    operation_type: OperationType | None = None              # set only when the patient starts or switches to an operation
    entities: NLUEntities = Field(default_factory=NLUEntities)
    confirmation: Confirmation = "unknown"
    confidence: float = Field(ge=0.0, le=1.0)
