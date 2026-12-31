"""Bodies of the sign-in, password and patient account routes. Unknown fields are refused."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.ids import EntityId


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignInRequest(_Strict):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    # only for staff who work at several clinics, after the server asked for it
    provider_id: EntityId | None = None
    client_type: Literal["web", "mobile"] = "web"


class ClinicChoice(BaseModel):
    provider_id: EntityId
    name: str


class SignInResponse(BaseModel):
    status: Literal["signed_in", "clinic_selection_required"]
    account_type: Literal["staff", "platform_admin", "patient"]
    role: str | None = None
    access_token: str | None = None
    token_type: Literal["bearer"] | None = None
    expires_in: int | None = None
    user_id: EntityId | None = None
    membership_id: EntityId | None = None
    provider_id: EntityId | None = None
    patient_id: EntityId | None = None
    password_change_required: bool | None = None
    clinics: list[ClinicChoice] | None = None
    session_expires_in: int | None = None
    csrf_token: str | None = None
    refresh_token: str | None = None
    refresh_expires_in: int | None = None


class ForgotPasswordRequest(_Strict):
    email: str = Field(min_length=3, max_length=254)


class MessageResponse(BaseModel):
    message: str


class ResetPasswordRequest(_Strict):
    token: str = Field(min_length=20, max_length=128)
    new_password: str = Field(min_length=1, max_length=256)


class CompleteRegistrationRequest(_Strict):
    token: str = Field(min_length=20, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class PatientChangePasswordRequest(_Strict):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class PatientClinic(BaseModel):
    provider_id: EntityId
    name: str
    medical_record_number: str | None


class PatientMeResponse(BaseModel):
    patient_id: EntityId
    patient_code: str
    full_name_ar: str
    full_name_en: str | None
    email: str
    phone: str
    preferred_language: str
    clinics: list[PatientClinic]


class SignedOutResponse(BaseModel):
    signed_out: Literal[True] = True
    sessions_ended: int = 0


class PatientInvitationRequest(_Strict):
    national_id: str = Field(min_length=14, max_length=20)
    full_name: str = Field(min_length=2, max_length=200)
    phone: str = Field(min_length=8, max_length=30)
    email: str = Field(min_length=5, max_length=254)
    language: Literal["ar", "en"] = "ar"


class PatientInvitationResponse(BaseModel):
    patient_id: EntityId
    patient_code: str
    medical_record_number: str | None
    patient_created: bool
    invitation_sent: bool
