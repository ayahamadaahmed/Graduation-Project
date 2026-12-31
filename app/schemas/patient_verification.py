from typing import Literal

from pydantic import BaseModel, Field

Intent = Literal["book", "manage", "cancel", "reschedule", "join"]


class ChallengeCreateRequest(BaseModel):
    """Ask for a one-time code for a PHONE. There is deliberately no national ID here: the code proves control of the phone only.

    ``book``  : the phone the caller is registering for a new booking; the code is sent to it.
    ``manage``: the phone the caller says is tied to an existing appointment (view, cancel, reschedule); a code is sent only if an
                upcoming appointment of this provider really has this phone, and the answer is the same either way.
    ``cancel`` / ``reschedule``: the same rule as ``manage``, but the credential allows viewing and that ONE operation only
    ``join``  : the same rule as ``manage``, but the credential only allows ``join_consultation`` (enter the patient's own online consultation and
                give or withdraw the recording consent)."""

    phone: str = Field(min_length=8, max_length=30)
    channel: Literal["whatsapp", "sms"] = "whatsapp"
    intent: Intent
    language: Literal["ar", "en"] = "ar"


class ChallengeCreateResponse(BaseModel):
    challenge_id: str
    expires_in_seconds: int
    resend_after_seconds: int
    # Identical in every case, so the answer never tells a caller whether a phone has appointments.
    # How codes are delivered on this server, the same for every phone: "test_console" (APP_ENV=test: printed in the server window) or "message".
    delivery: Literal["message", "test_console"] = "message"
    message: str = "If the details match, a verification code was sent to the phone."


class ChallengeVerifyRequest(BaseModel):
    # Digits as typed or spoken: spaces, dashes and Arabic-Indic digits are accepted and normalised.
    code: str = Field(min_length=4, max_length=32)


class ChallengeVerifyResponse(BaseModel):
    patient_credential: str
    expires_in_seconds: int
    operations: list[str]


class ChallengeRevokeResponse(BaseModel):
    revoked: bool