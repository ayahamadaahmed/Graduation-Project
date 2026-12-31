from typing import Literal
from app.core.ids import EntityId

from pydantic import (
    BaseModel,
    Field,
)

class StaffCurrentResponse(BaseModel):

    user_id: EntityId
    membership_id: EntityId
    provider_id: EntityId
    role: str
    doctor_id: EntityId | None = None
    
class StaffLoginRequest(BaseModel):

    email: str = Field(
        ...,
        min_length=1,
        max_length=254,
    )

    password: str = Field(
        ...,
        min_length=1,
        max_length=256,
    )

    # P2-06: selects which provider membership to activate. It authorizes nothing by itself: a valid password AND an
    # active membership for that provider are still required.
    tenant_key: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    # Step 3: "web" = refresh token in an HttpOnly cookie (browser); "mobile" = refresh token in the response body, for the
    # operating system's secure storage. Ignored while staff sessions are off.
    client_type: Literal["web", "mobile"] = "web"


class StaffLoginResponse(BaseModel):

    access_token: str

    token_type: Literal[
        "bearer"
    ] = "bearer"

    expires_in: int

    user_id: EntityId

    membership_id: EntityId

    provider_id: EntityId

    role: str

    # true while the account still uses a temporary password: only /auth/me and /auth/change-password work until it is changed
    password_change_required: bool = False

    # Step 3 (only while staff sessions are on). The browser's refresh token is NEVER here: it is the HttpOnly cookie.
    session_expires_in: int | None = None
    csrf_token: str | None = None          # web: copy into the X-CSRF-Token header of POST /auth/refresh
    refresh_token: str | None = None       # mobile only: keep in the OS secure store, never in plain storage
    refresh_expires_in: int | None = None  # mobile only


class ChangePasswordRequest(BaseModel):

    current_password: str = Field(
        ...,
        min_length=1,
        max_length=256,
    )

    new_password: str = Field(
        ...,
        min_length=1,
        max_length=256,
    )


class ChangePasswordResponse(BaseModel):

    changed: Literal[True] = True

    # Step 3: true when the change ended every session of the account (the current one included): sign in again
    reauthentication_required: bool | None = None