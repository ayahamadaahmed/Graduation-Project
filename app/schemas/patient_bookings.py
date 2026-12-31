"""Shapes of the phone-based booking routes (F2 redesign). The caller states a PHONE; a national ID appears only as a claim typed for a
NEW booking. No response carries a stored patient name, patient code, medical record number or national ID."""
from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.ids import EntityId


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BookingConfirmRequest(_Strict):
    national_id: str = Field(min_length=14, max_length=14)          # a CLAIM typed by the caller: never proof, never echoed
    patient_name: str = Field(min_length=2, max_length=200)
    phone: str = Field(min_length=8, max_length=30)                 # must be the phone the credential was issued for
    preferred_language: Literal["ar", "en"] = "ar"
    slot_id: EntityId
    service_id: EntityId
    channel: Literal["web", "mobile", "voice", "whatsapp"]
    notes: str | None = Field(default=None, max_length=2000)


class BookingConfirmResponse(BaseModel):
    appointment_reference: str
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


class MyBookingsRequest(_Strict):
    phone: str = Field(min_length=8, max_length=30)
    language: Literal["ar", "en"] = "ar"
    limit: int = Field(default=10, ge=1, le=20)


class MyBooking(BaseModel):
    appointment_reference: str
    # catalog ids of THIS appointment (not patient identifiers): the reschedule flow needs them to look for a new time with the same doctor
    slot_id: EntityId | None = None
    doctor_id: EntityId | None = None
    service_id: EntityId | None = None
    scheduled_date: date
    start_time: time
    end_time: time
    status: str
    doctor_name: str | None = None
    service_name: str | None = None
    branch_name: str | None = None
    # laboratory bookings: names and catalog ids only, no patient identifier
    appointment_kind: str | None = None
    lab_slot_id: EntityId | None = None
    lab_name: str | None = None
    test_names: list[str] = Field(default_factory=list)
    branch_id: EntityId | None = None


class MyBookingsResponse(BaseModel):
    count: int
    appointments: list[MyBooking]


class PhoneCancelRequest(_Strict):
    phone: str = Field(min_length=8, max_length=30)
    reason: str | None = Field(default=None, max_length=500)


class PhoneRescheduleRequest(_Strict):
    phone: str = Field(min_length=8, max_length=30)
    new_slot_id: EntityId
    reason: str | None = Field(default=None, max_length=500)


class VerifiedProfileRequest(_Strict):
    """p45: the details a phone-verified caller may reuse. Needs a BOOK credential for this phone; the national ID is typed by the caller."""
    phone: str = Field(min_length=8, max_length=30)                 # must be the phone the credential was issued for
    national_id: str = Field(min_length=14, max_length=14)          # never echoed, never logged


class VerifiedProfileResponse(BaseModel):
    """The SAME shape for every case. ``match`` is True only when the national ID's own active record has the verified phone on file and an
    active profile at this provider; then only the display name and preferred language, nothing else."""
    match: bool
    display_name: str | None = None
    preferred_language: Literal["ar", "en"] | None = None


# ---- L-1 (lab booking, your decision D-GA2 / D-L1): ONE lab time with its tests, the same phone credential and p45 rule as /confirm ----
class LabBookingConfirmRequest(_Strict):
    national_id: str = Field(min_length=14, max_length=14)          # a CLAIM typed by the caller: never proof, never echoed
    patient_name: str = Field(min_length=2, max_length=200)
    phone: str = Field(min_length=8, max_length=30)                 # must be the phone the credential was issued for
    preferred_language: Literal["ar", "en"] = "ar"
    lab_slot_id: EntityId
    service_ids: list[EntityId] = Field(min_length=1, max_length=5)     # the chosen tests (no duplicates: checked by the lab booking core)
    channel: Literal["web", "mobile", "voice", "whatsapp"]
    notes: str | None = Field(default=None, max_length=2000)


class LabTestConfirmed(BaseModel):
    name: str
    requires_preparation: bool = False
    preparation_instructions: str | None = None                      # the catalog's own text, in the booking's language, when required


class LabBookingConfirmResponse(BaseModel):
    """The booked lab time, by name only: no patient code, record number, national ID, name, phone or internal patient id."""
    appointment_reference: str
    lab_name: str | None = None
    branch_name: str | None = None
    tests: list[LabTestConfirmed]
    scheduled_date: date
    start_time: time
    end_time: time
    channel: str
    status: str
