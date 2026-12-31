
from pydantic import (
    BaseModel,
    ConfigDict,
    field_validator,
)

from app.core.ids import EntityId
from typing import Literal

from datetime import date, time


class PublicDoctorAvailableSlotOut(BaseModel):
    """
    Public appointment availability snapshot.

    Does not guarantee a successful booking.
    """

    model_config = ConfigDict(
        from_attributes=True
    )

    id: EntityId
    provider_id: EntityId
    doctor_id: EntityId
    branch_id: EntityId

    slot_date: date
    start_time: time
    end_time: time

    # GA-1: the slot's visit mode, so no consumer can mistake an online time for an in-person one (no mode stored = in person)
    consultation_mode: Literal["in_person", "online"] = "in_person"

    @field_validator("consultation_mode", mode="before")
    @classmethod
    def _no_mode_is_in_person(cls, value):
        return "in_person" if value is None else value


class PublicLabAvailableSlotOut(BaseModel):
    """
    Public laboratory availability snapshot (read-only): one time with a free place at ONE branch of a verified laboratory.

    Ids and times only: no capacity, count or patient detail. Does not reserve anything or guarantee a booking.
    """

    model_config = ConfigDict(
        from_attributes=True
    )

    id: EntityId
    provider_id: EntityId
    branch_id: EntityId

    slot_date: date
    start_time: time
    end_time: time


class PublicProviderOut(
    BaseModel
):
    model_config = ConfigDict(
        from_attributes=True
    )

    id: EntityId
    name: str
    # The provider's own Arabic name (providers.name_ar); None when the provider has not set one. Never generated.
    name_ar: str | None = None
    slug: str
    org_type: str
    default_language: str
    sector_type: str | None = None


class PublicBranchOut(
    BaseModel
):
    model_config = ConfigDict(
        from_attributes=True
    )

    id: EntityId
    provider_id: EntityId

    code: str
    name_ar: str
    name_en: str

    address_ar: str | None
    address_en: str | None
    governorate: str | None


class PublicServiceSearchOut(BaseModel):
    provider_id: EntityId
    provider_name: str

    org_type: Literal[
        "clinic",
        "hospital",
        "medical_center",
        "diagnostic_lab",
    ]

    service_id: EntityId
    service_name_ar: str
    service_name_en: str
    service_type: str    


class PublicDoctorSearchOut(BaseModel):
    """
    Public doctor-service-branch discovery result.

    Only exposes verified catalog information.
    Does not imply appointment availability.
    """

    provider_id: EntityId
    provider_name: str
    # providers.name_ar (None when not set) and branches.name_ar: official names, never generated
    provider_name_ar: str | None = None

    doctor_id: EntityId
    doctor_name_ar: str
    doctor_name_en: str

    specialty_id: EntityId
    specialty_name_ar: str
    specialty_name_en: str

    branch_id: EntityId
    branch_name_en: str
    branch_name_ar: str | None = None

    service_id: EntityId
    service_name_ar: str
    service_name_en: str   
    service_type: str
    duration_minutes: int 

    sector_type: str | None = None
    branch_governorate: str | None = None
