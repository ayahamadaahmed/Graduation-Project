"""Shapes of the Provider Admin branch routes. The branch code and the MRN code are set at creation and never change (they appear in
patient file numbers), so they are not part of the update shape; unknown fields are refused."""
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.ids import EntityId

_CODE = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,49}$"
_MRN = r"^[A-Za-z]{3}$"
_PHONE = r"^\+?[0-9][0-9 \-]{5,28}$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class BranchCreateRequest(_Strict):
    code: str = Field(pattern=_CODE)
    mrn_code: str | None = Field(default=None, pattern=_MRN)   # not stored: record numbers are per provider
    name_ar: str = Field(min_length=2, max_length=200)
    name_en: str = Field(min_length=2, max_length=200)
    address_ar: str | None = Field(default=None, max_length=500)
    address_en: str | None = Field(default=None, max_length=500)
    governorate: str | None = Field(default=None, max_length=100)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90, max_digits=9, decimal_places=6)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180, max_digits=9, decimal_places=6)
    phone: str | None = Field(default=None, pattern=_PHONE)
    whatsapp: str | None = Field(default=None, pattern=_PHONE)
    timezone: str = Field(default="Africa/Cairo", min_length=3, max_length=64)

    @model_validator(mode="after")
    def _pair(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude and longitude must be given together")
        return self


class BranchUpdateRequest(_Strict):
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    name_en: str | None = Field(default=None, min_length=2, max_length=200)
    address_ar: str | None = Field(default=None, max_length=500)
    address_en: str | None = Field(default=None, max_length=500)
    governorate: str | None = Field(default=None, max_length=100)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90, max_digits=9, decimal_places=6)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180, max_digits=9, decimal_places=6)
    phone: str | None = Field(default=None, pattern=_PHONE)
    whatsapp: str | None = Field(default=None, pattern=_PHONE)
    timezone: str | None = Field(default=None, min_length=3, max_length=64)

    @model_validator(mode="after")
    def _check(self):
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        for key in ("name_ar", "name_en", "timezone"):
            if key in self.model_fields_set and getattr(self, key) is None:
                raise ValueError(f"{key} cannot be set to null")
        return self

    def changes(self) -> dict:
        return {key: getattr(self, key) for key in self.model_fields_set}


class BranchRead(BaseModel):
    id: EntityId
    provider_id: EntityId
    code: str
    mrn_code: str | None
    name_ar: str
    name_en: str
    address_ar: str | None
    address_en: str | None
    governorate: str | None
    latitude: float | None
    longitude: float | None
    phone: str | None
    whatsapp: str | None
    timezone: str
    is_active: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class BranchListResponse(BaseModel):
    items: list[BranchRead]
    total: int
    limit: int
    offset: int