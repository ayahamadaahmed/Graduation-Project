from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, Field, model_serializer

from app.core.ids import EntityId

class AppointmentCreateRequest(BaseModel):
    national_id: str = Field(
        min_length=14,
        max_length=14,
    )

    slot_id: EntityId
    service_id: EntityId

    channel: Literal[
        "web",
        "mobile",
        "voice",
        "whatsapp",
    ] 

    notes: str | None = Field(
        default=None,
        max_length=2000,
    )

    created_by_type: Literal[
        "patient",
        "ai_agent",
        "staff",
        "system",
    ] = "ai_agent"

    created_by_reference: str | None = Field(
        default=None,
        max_length=100,
    )

class AppointmentCreateResponse(BaseModel):
    appointment_reference: str

    patient_code: str
    patient_name: str

    branch_medical_record_number: str

    doctor_name: str | None = None
    service_name: str | None = None
    specialty_name: str | None = None
    branch_name: str | None = None

    scheduled_date: date
    start_time: time
    end_time: time

    channel: str
    status: str

    notes: str | None = None

    confirmed_at: datetime | None = None

    reschedule_count: int

class AppointmentSearchByNationalIdRequest(
    BaseModel
):
    national_id: str = Field(
        min_length=14,
        max_length=14,
    )

    include_cancelled: bool = False

    future_only: bool = False

    limit: int = Field(
        default=20,
        ge=1,
        le=100,
    )

class AppointmentSearchItem(BaseModel):
    appointment_reference: str

    patient_name: str

    branch_medical_record_number: (
        str | None
    ) = None

    doctor_name: str | None = None
    service_name: str | None = None
    specialty_name: str | None = None
    branch_name: str | None = None

    scheduled_date: date
    start_time: time
    end_time: time

    status: str
    channel: str

    notes: str | None = None

    reschedule_count: int

    cancellation_reason: str | None = None

    confirmed_at: datetime | None = None
    cancelled_at: datetime | None = None

class AppointmentsByNationalIdResponse(BaseModel):
    patient_code: str
    patient_name: str

    count: int

    appointments: list[
        AppointmentSearchItem
    ]        

class AppointmentRead(BaseModel):
    id: EntityId
    provider_id: EntityId
    appointment_reference: str

    patient_id: EntityId
    patient_name: str
    phone: str
    preferred_language: str | None = None

    slot_id: EntityId | None = None
    doctor_id: EntityId | None = None
    appointment_kind: str | None = None
    consultation_mode: str | None = None
    lab_slot_id: EntityId | None = None
    branch_id: EntityId
    branch_medical_record_number: str | None = None
    doctor_name: str | None = None
    service_name: str | None = None
    specialty_name: str | None = None
    branch_name: str | None = None
    service_id: EntityId | None

    scheduled_date: date
    start_time: time
    end_time: time

    channel: str
    status: str
    notes: str | None

    confirmed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    created_by_type: str
    created_by_reference: str | None

    reschedule_count: int

class AppointmentCancelRequest(BaseModel):
    national_id: str = Field(
        min_length=14,
        max_length=14,
    )

    reason: str | None = Field(
        default=None,
        max_length=500,
    )

    changed_by: Literal[
        "patient",
        "ai_agent",
        "staff",
        "system",
    ] = "ai_agent"

    actor_reference: str | None = Field(
        default=None,
        max_length=100,
    )

class AppointmentCancelResponse(BaseModel):
    appointment_reference: str
    previous_status: str
    status: str

    slot_id: EntityId
    slot_status: str

    cancelled_at: datetime
    cancellation_reason: str | None   

class AppointmentRescheduleRequest(BaseModel):
    national_id: str = Field(
        min_length=14,
        max_length=14,
    )

    new_slot_id: EntityId

    reason: str | None = Field(
        default=None,
        max_length=500,
    )

    changed_by: Literal[
        "patient",
        "ai_agent",
        "staff",
        "system",
    ] = "ai_agent"

    actor_reference: str | None = Field(
        default=None,
        max_length=100,
    )

class AppointmentLookupRequest(BaseModel):
    national_id: str = Field(
        min_length=14,
        max_length=14,
    )

    appointment_reference: str = Field(
        min_length=5,
        max_length=40,
    )    


class AppointmentLookupResponse(BaseModel):
    appointment_reference: str

    patient_code: str
    patient_name: str

    branch_medical_record_number: (
        str
        | None
    ) = None

    # --------------------------------------------------------
    # Trusted internal IDs
    # --------------------------------------------------------

    doctor_id: EntityId | None = None
    branch_id: EntityId

    service_id: (
        EntityId
        | None
    ) = None

    slot_id: EntityId | None = None

    # --------------------------------------------------------
    # Display values
    # --------------------------------------------------------

    doctor_name: (
        str
        | None
    ) = None

    specialty_name: (
        str
        | None
    ) = None

    service_name: (
        str
        | None
    ) = None

    branch_name: (
        str
        | None
    ) = None

    # --------------------------------------------------------
    # Schedule
    # --------------------------------------------------------

    scheduled_date: date

    start_time: time

    end_time: time

    # --------------------------------------------------------
    # Appointment status
    # --------------------------------------------------------

    status: str
    channel: str

    notes: (
        str
        | None
    ) = None

    reschedule_count: int

    confirmed_at: (
        datetime
        | None
    ) = None

    cancellation_reason: (
        str
        | None
    ) = None

    cancelled_at: (
        datetime
        | None
    ) = None

class AppointmentRescheduleResponse(BaseModel):
    appointment_reference: str

    previous_status: str
    status: str

    old_slot_id: EntityId                       # a laboratory appointment: its lab slots
    new_slot_id: EntityId

    doctor_id: EntityId | None                  # None only for a laboratory appointment
    branch_id: EntityId
    service_id: EntityId | None

    scheduled_date: date
    start_time: time
    end_time: time

    old_slot_status: str
    new_slot_status: str

    reschedule_count: int
    updated_at: datetime

    # A laboratory appointment is cancelled and booked again, so it gets a new reference; this is the old one. Doctor answers do not have it.
    previous_appointment_reference: str | None = None

    @model_serializer(mode="wrap")
    def _doctor_answers_keep_their_shape(self, handler):
        data = handler(self)
        if isinstance(data, dict) and data.get("previous_appointment_reference") is None:
            data.pop("previous_appointment_reference", None)
        return data

class AppointmentDetails(AppointmentRead):
    cancellation_reason: str | None = None
    cancelled_at: datetime | None = None


class PatientAppointmentsResponse(BaseModel):
    patient_id: EntityId
    count: int
    appointments: list[AppointmentDetails]      