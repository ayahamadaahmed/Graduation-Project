"""Request and response bodies of the staff session routes (feature adoption Step 3). No token is ever part of a listing."""
from datetime import datetime
from typing import Literal
from app.core.ids import EntityId

from pydantic import BaseModel, Field


class StaffRefreshRequest(BaseModel):
    # mobile app only: the refresh token from the login (or the previous refresh). A browser sends no body: its token is the cookie.
    refresh_token: str | None = Field(default=None, min_length=32, max_length=128)


class StaffRefreshResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    session_expires_in: int
    # mobile app only (the browser receives its new refresh token as a cookie)
    refresh_token: str | None = None
    refresh_expires_in: int | None = None


class StaffSessionRead(BaseModel):
    session_id: EntityId
    client_type: Literal["web", "mobile"]
    created_at: datetime
    last_activity_at: datetime
    expires_at: datetime
    current: bool


class StaffSessionListResponse(BaseModel):
    items: list[StaffSessionRead]


class StaffLogoutResponse(BaseModel):
    signed_out: Literal[True] = True


class StaffSessionsEndedResponse(BaseModel):
    sessions_ended: int
