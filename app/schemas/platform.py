"""Request and response shapes of the Platform Admin routes. Requests forbid unknown fields; a provider's tenant key and slug cannot be
changed after creation (they are not part of the update shape)."""
import re
from datetime import datetime
from typing import Literal
from app.core.ids import EntityId

from pydantic import BaseModel, ConfigDict, Field, model_validator

OrgType = Literal["hospital", "clinic", "diagnostic_lab", "medical_center", "pharmacy"]
SectorType = Literal["public", "private"]
Language = Literal["ar", "en"]

_KEY = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
_PHONE = re.compile(r"^\+?[0-9][0-9 \-]{5,28}$")
_EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _check_contacts(phone: str | None, email: str | None) -> None:
    if phone is not None and not _PHONE.match(phone):
        raise ValueError("phone is not valid")
    if email is not None and not _EMAIL.match(email):
        raise ValueError("email is not valid")


class PlatformLoginRequest(_Strict):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class PlatformLoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class PlatformMeResponse(BaseModel):
    platform_admin_id: EntityId
    user_id: EntityId


class ProviderCreateRequest(_Strict):
    tenant_key: str = Field(min_length=3, max_length=100, pattern=_KEY)
    slug: str = Field(min_length=3, max_length=150, pattern=_KEY)
    name: str = Field(min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    org_type: OrgType
    sector_type: SectorType
    default_language: Language = "ar"
    timezone: str = Field(default="Africa/Cairo", min_length=3, max_length=64)
    currency_code: str = Field(default="EGP", pattern=r"^[A-Z]{3}$")
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=254)
    address: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _contacts(self):
        _check_contacts(self.phone, self.email)
        return self


class ProviderUpdateRequest(_Strict):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    name_ar: str | None = Field(default=None, min_length=2, max_length=200)
    org_type: OrgType | None = None
    sector_type: SectorType | None = None
    default_language: Language | None = None
    timezone: str | None = Field(default=None, min_length=3, max_length=64)
    currency_code: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    phone: str | None = Field(default=None, max_length=30)
    email: str | None = Field(default=None, max_length=254)
    address: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _at_least_one(self):
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        for key in self.model_fields_set:
            if getattr(self, key) is None and key in ("name", "org_type", "sector_type", "default_language", "timezone", "currency_code"):
                raise ValueError(f"{key} cannot be set to null")
        _check_contacts(self.phone, self.email)
        return self

    def changes(self) -> dict:
        return {key: getattr(self, key) for key in self.model_fields_set}


class ProviderRead(BaseModel):
    id: EntityId
    tenant_key: str
    slug: str
    name: str
    name_ar: str | None
    org_type: str
    sector_type: str | None
    verification_status: str
    default_language: str
    timezone: str
    currency_code: str
    phone: str | None
    email: str | None
    address: str | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    active_branches: int
    active_provider_admins: int


class ProviderListResponse(BaseModel):
    items: list[ProviderRead]
    total: int
    limit: int
    offset: int


class ProviderAdminCreateRequest(_Strict):
    # give an e-mail, or an English name and the server generates firstname.lastname.number@<staff domain>
    email: str | None = Field(default=None, min_length=5, max_length=254)
    full_name_en: str | None = Field(default=None, min_length=3, max_length=150)
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=150)

    @model_validator(mode="after")
    def _email_or_name(self):
        if self.email is None and self.full_name_en is None:
            raise ValueError("email or full_name_en is required")
        return self


class ProviderAdminCreateResponse(BaseModel):
    provider_id: EntityId
    user_id: EntityId
    membership_id: EntityId
    email: str
    # Shown ONCE, never stored in clear, never logged. The account must change it at the first login.
    temporary_password: str
    must_change_password: Literal[True] = True


class ProviderAdminRead(BaseModel):
    membership_id: EntityId
    user_id: EntityId
    email: str
    is_active: bool
    account_active: bool
    created_at: datetime


class PlatformAuditRead(BaseModel):
    id: EntityId
    created_at: datetime
    actor_user_id: EntityId | None
    provider_id: EntityId | None
    action: str
    resource_type: str
    resource_id: str | None
    outcome: str
    details: str | None


class PlatformAuditListResponse(BaseModel):
    items: list[PlatformAuditRead]
    total: int
    limit: int
    offset: int