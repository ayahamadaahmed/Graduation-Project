"""Shapes of the Provider Admin staff routes. Only receptionist, doctor and lab_staff can be created; a doctor needs doctor_id and the
other roles must not have one; unknown fields are refused."""
from datetime import datetime
from typing import Literal
from app.core.ids import EntityId

from pydantic import BaseModel, ConfigDict, Field, model_validator

StaffRole = Literal["receptionist", "doctor", "lab_staff"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StaffCreateRequest(_Strict):
    # give an e-mail, or an English name and the server generates firstname.lastname.number@<staff domain>
    email: str | None = Field(default=None, min_length=5, max_length=254)
    full_name_en: str | None = Field(default=None, min_length=3, max_length=150)
    full_name_ar: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, max_length=30)
    role: StaffRole
    doctor_id: EntityId | None = None

    @model_validator(mode="after")
    def _doctor_rule(self):
        if self.email is None and self.full_name_en is None:
            raise ValueError("email or full_name_en is required")
        if self.role == "doctor" and self.doctor_id is None:
            raise ValueError("doctor_id is required for a doctor account")
        if self.role != "doctor" and self.doctor_id is not None:
            raise ValueError("doctor_id is only valid for a doctor account")
        return self


class StaffCreateResponse(BaseModel):
    user_id: EntityId
    membership_id: EntityId
    email: str
    role: str
    # Shown ONCE, never stored in clear, never logged. The account must change it at the first login.
    temporary_password: str
    must_change_password: Literal[True] = True


class StaffRead(BaseModel):
    membership_id: EntityId
    user_id: EntityId
    email: str
    role: str
    doctor_id: EntityId | None
    is_active: bool
    account_active: bool
    created_at: datetime | None = None


class StaffListResponse(BaseModel):
    items: list[StaffRead]
    total: int
    limit: int
    offset: int