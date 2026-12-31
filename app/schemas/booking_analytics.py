"""Response contract of the read-only booking analytics (feature adoption Step 4, 2026-11-23).

GET /api/v1/analytics/appointments?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD[&date_basis=appointment|created]

Counts only: no appointment id or reference, no patient, phone, doctor or staff identity. Values are reported exactly as stored in
dbo.appointments; a value that occurs in no appointment of the range is simply absent (no zero entries). A NULL channel or creator
type is reported as "unknown".
"""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.core.ids import EntityId


class AppointmentCountRow(BaseModel):
    status: str
    channel: str
    created_by_type: str
    count: int = Field(ge=0)


class AppointmentAnalyticsResponse(BaseModel):
    provider_id: EntityId                                  # always the caller's own provider (from the verified token)
    date_basis: Literal["appointment", "created"]      # appointment = scheduled_date; created = the moment the booking was made
    date_from: date                                    # inclusive
    date_to: date                                      # inclusive
    timezone: str                                      # the provider's time zone: the calendar days are the provider's local days
    total: int = Field(ge=0)
    by_status: dict[str, int]
    by_channel: dict[str, int]
    by_created_by_type: dict[str, int]
    rows: list[AppointmentCountRow]                    # one row per (status, channel, created_by_type), ordered by those three
