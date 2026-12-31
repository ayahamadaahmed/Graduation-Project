from datetime import date, time
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.core.ids import EntityId


class ORMResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProviderOut(ORMResponse):
    id: EntityId
    tenant_key: str
    name: str
    slug: str
    org_type: str
    verification_status: str
    default_language: str
    timezone: str
    currency_code: str
    phone: str | None
    email: str | None
    address: str | None
    is_active: bool


class BranchOut(ORMResponse):
    id: EntityId
    provider_id: EntityId
    code: str
    name_ar: str
    name_en: str
    voice_label_ar: str | None = None
    voice_label_en: str | None = None
    voice_featured_rank: int | None = None
    address_ar: str | None
    address_en: str | None
    governorate: str | None
    phone: str | None
    whatsapp: str | None
    timezone: str
    is_active: bool


class SpecialtyOut(ORMResponse):
    id: EntityId
    provider_id: EntityId
    code: str
    name_ar: str
    name_en: str
    description_ar: str | None
    description_en: str | None
    is_active: bool

class ServiceOut(ORMResponse):
    id: EntityId
    provider_id: EntityId
    code: str
    name_ar: str
    name_en: str

    voice_label_ar: str | None = None
    voice_label_en: str | None = None
    voice_featured_rank: int | None = None

    description_ar: str | None = None
    description_en: str | None = None
    duration_minutes: int
    price: Decimal | None
    service_type: str
    requires_preparation: bool
    preparation_instructions_ar: str | None
    preparation_instructions_en: str | None
    is_active: bool

class DoctorOut(ORMResponse):
    id: EntityId
    provider_id: EntityId
    specialty_id: EntityId

    full_name_ar: str
    full_name_en: str

    specialty_name_ar: str | None = None
    specialty_name_en: str | None = None

    bio_ar: str | None = None
    bio_en: str | None = None
    consultation_fee: Decimal | None
    teleconsultation_fee: Decimal | None = None
    experience_years: int | None
    gender: str | None

    rating_avg: Decimal | None
    review_count: int

    accepting_new_patients: bool
    verification_status: str
    is_active: bool


class SlotOut(ORMResponse):
    id: EntityId
    provider_id: EntityId
    doctor_id: EntityId
    branch_id: EntityId
    slot_date: date
    start_time: time
    end_time: time
    status: str
    consultation_mode: str | None = None          # "in_person" or "online"; a slot without one is in person
