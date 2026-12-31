"""Shapes of the Provider Admin catalog routes (specialties, services, doctors and their links). Requests forbid unknown fields; codes
are set at creation and never change; ratings, review counts and the provider are never part of a request. The allowed values come
from app.services.catalog_admin_values (compared with the real CHECK constraints by scripts/p3_catalog_admin_db_check.py)."""
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator, model_validator

from app.core.ids import EntityId
from app.services.catalog_admin_values import GENDERS, MAX_DURATION_MINUTES, MAX_FEE, MIN_DURATION_MINUTES, SERVICE_TYPES

ServiceType = Literal[SERVICE_TYPES]
Gender = Literal[GENDERS]
_CODE = r"^[A-Za-z0-9][A-Za-z0-9_-]{1,99}$"
Money = Decimal
# money is shown with exactly two decimals, whatever the database driver returns (the columns are numeric(10,2))
MoneyOut = Annotated[Decimal | None, PlainSerializer(lambda v: None if v is None else format(v.quantize(Decimal("0.01")), "f"), return_type=str | None)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _need_one(model: BaseModel, required: tuple[str, ...]) -> None:
    if not model.model_fields_set:
        raise ValueError("at least one field is required")
    for key in required:
        if key in model.model_fields_set and getattr(model, key) is None:
            raise ValueError(f"{key} cannot be set to null")


def _changes(model: BaseModel) -> dict:
    return {key: getattr(model, key) for key in model.model_fields_set}


# ----------------------------------------------------------------------------------------------------------- specialties
class SpecialtyCreate(_Strict):
    code: str = Field(pattern=_CODE, max_length=100)
    name_ar: str = Field(min_length=2, max_length=150)
    name_en: str = Field(min_length=2, max_length=150)
    description_ar: str | None = Field(default=None, max_length=1000)
    description_en: str | None = Field(default=None, max_length=1000)


class SpecialtyUpdate(_Strict):
    name_ar: str | None = Field(default=None, min_length=2, max_length=150)
    name_en: str | None = Field(default=None, min_length=2, max_length=150)
    description_ar: str | None = Field(default=None, max_length=1000)
    description_en: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _check(self):
        _need_one(self, ("name_ar", "name_en"))
        return self

    def changes(self) -> dict:
        return _changes(self)


class SpecialtyRead(BaseModel):
    id: EntityId
    provider_id: EntityId
    code: str
    name_ar: str
    name_en: str
    description_ar: str | None
    description_en: str | None
    is_active: bool


class SpecialtyList(BaseModel):
    items: list[SpecialtyRead]
    total: int
    limit: int
    offset: int


# ------------------------------------------------------------------------------------------------------------- services
class ServiceCreate(_Strict):
    code: str = Field(pattern=_CODE, max_length=50)
    name_ar: str = Field(min_length=2, max_length=150)
    name_en: str = Field(min_length=2, max_length=150)
    service_type: ServiceType
    duration_minutes: int = Field(ge=MIN_DURATION_MINUTES, le=MAX_DURATION_MINUTES)
    price: Money | None = Field(default=None, ge=0, le=MAX_FEE, max_digits=10, decimal_places=2)
    description_ar: str | None = Field(default=None, max_length=4000)
    description_en: str | None = Field(default=None, max_length=4000)
    voice_label_ar: str | None = Field(default=None, max_length=160)
    voice_label_en: str | None = Field(default=None, max_length=160)
    voice_featured_rank: int | None = Field(default=None, ge=1, le=1000)
    requires_preparation: bool = False
    preparation_instructions_ar: str | None = Field(default=None, max_length=4000)
    preparation_instructions_en: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _prep(self):
        if self.requires_preparation and not (self.preparation_instructions_ar or self.preparation_instructions_en):
            raise ValueError("a service that requires preparation needs instructions")
        return self


class ServiceUpdate(_Strict):
    name_ar: str | None = Field(default=None, min_length=2, max_length=150)
    name_en: str | None = Field(default=None, min_length=2, max_length=150)
    duration_minutes: int | None = Field(default=None, ge=MIN_DURATION_MINUTES, le=MAX_DURATION_MINUTES)
    price: Money | None = Field(default=None, ge=0, le=MAX_FEE, max_digits=10, decimal_places=2)
    description_ar: str | None = Field(default=None, max_length=4000)
    description_en: str | None = Field(default=None, max_length=4000)
    voice_label_ar: str | None = Field(default=None, max_length=160)
    voice_label_en: str | None = Field(default=None, max_length=160)
    voice_featured_rank: int | None = Field(default=None, ge=1, le=1000)
    requires_preparation: bool | None = None
    preparation_instructions_ar: str | None = Field(default=None, max_length=4000)
    preparation_instructions_en: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def _check(self):
        _need_one(self, ("name_ar", "name_en", "duration_minutes", "requires_preparation"))
        return self

    def changes(self) -> dict:
        return _changes(self)


class ServiceRead(BaseModel):
    id: EntityId
    provider_id: EntityId
    code: str
    name_ar: str
    name_en: str
    service_type: str
    duration_minutes: int
    price: MoneyOut
    description_ar: str | None
    description_en: str | None
    voice_label_ar: str | None
    voice_label_en: str | None
    voice_featured_rank: int | None
    requires_preparation: bool
    preparation_instructions_ar: str | None
    preparation_instructions_en: str | None
    is_active: bool


class ServiceList(BaseModel):
    items: list[ServiceRead]
    total: int
    limit: int
    offset: int


class SpecialtyIds(_Strict):
    specialty_ids: list[EntityId] = Field(max_length=50)


class SpecialtyIdsRead(BaseModel):
    specialty_ids: list[EntityId]


# -------------------------------------------------------------------------------------------------------------- doctors
def _blank_to_none(value):
    return None if isinstance(value, str) and not value.strip() else value


class DoctorCreate(_Strict):
    specialty_id: EntityId
    full_name_ar: str = Field(min_length=2, max_length=200)
    full_name_en: str = Field(min_length=2, max_length=200)
    license_number: str | None = Field(default=None, max_length=100)
    bio_ar: str | None = Field(default=None, max_length=4000)
    bio_en: str | None = Field(default=None, max_length=4000)
    consultation_fee: Money | None = Field(default=None, ge=0, le=MAX_FEE, max_digits=10, decimal_places=2)
    teleconsultation_fee: Money | None = Field(default=None, ge=0, le=MAX_FEE, max_digits=10, decimal_places=2)
    experience_years: int | None = Field(default=None, ge=0, le=70)
    gender: Gender | None = None
    photo_url: str | None = Field(default=None, max_length=500, pattern=r"^https://")
    accepting_new_patients: bool = True

    @field_validator("license_number", mode="before")
    @classmethod
    def _license(cls, value):
        return _blank_to_none(value)


class DoctorUpdate(_Strict):
    specialty_id: EntityId | None = None
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    full_name_en: str | None = Field(default=None, min_length=2, max_length=200)
    license_number: str | None = Field(default=None, max_length=100)
    bio_ar: str | None = Field(default=None, max_length=4000)
    bio_en: str | None = Field(default=None, max_length=4000)
    consultation_fee: Money | None = Field(default=None, ge=0, le=MAX_FEE, max_digits=10, decimal_places=2)
    teleconsultation_fee: Money | None = Field(default=None, ge=0, le=MAX_FEE, max_digits=10, decimal_places=2)
    experience_years: int | None = Field(default=None, ge=0, le=70)
    gender: Gender | None = None
    photo_url: str | None = Field(default=None, max_length=500, pattern=r"^https://")
    accepting_new_patients: bool | None = None

    @field_validator("license_number", mode="before")
    @classmethod
    def _license(cls, value):
        return _blank_to_none(value)

    @model_validator(mode="after")
    def _check(self):
        _need_one(self, ("specialty_id", "full_name_ar", "full_name_en", "accepting_new_patients"))
        return self

    def changes(self) -> dict:
        return _changes(self)


class DoctorBranchItem(_Strict):
    branch_id: EntityId
    is_primary: bool = False


class DoctorBranchesRequest(_Strict):
    items: list[DoctorBranchItem] = Field(max_length=50)


class DoctorServiceItem(_Strict):
    service_id: EntityId
    fee_override: Money | None = Field(default=None, ge=0, le=MAX_FEE, max_digits=10, decimal_places=2)
    duration_override_minutes: int | None = Field(default=None, ge=MIN_DURATION_MINUTES, le=MAX_DURATION_MINUTES)


class DoctorServiceRead(BaseModel):
    service_id: EntityId
    fee_override: MoneyOut
    duration_override_minutes: int | None


class DoctorServicesRequest(_Strict):
    items: list[DoctorServiceItem] = Field(max_length=200)


class DoctorRead(BaseModel):
    id: EntityId
    provider_id: EntityId
    specialty_id: EntityId
    full_name_ar: str
    full_name_en: str
    license_number: str | None
    bio_ar: str | None
    bio_en: str | None
    consultation_fee: MoneyOut
    teleconsultation_fee: MoneyOut
    experience_years: int | None
    gender: str | None
    photo_url: str | None
    accepting_new_patients: bool
    verification_status: str
    is_active: bool


class DoctorDetail(DoctorRead):
    branches: list[DoctorBranchItem]
    services: list[DoctorServiceRead]


class DoctorList(BaseModel):
    items: list[DoctorRead]
    total: int
    limit: int
    offset: int