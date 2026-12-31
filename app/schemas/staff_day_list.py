"""Response contract of the front-desk day list (feature adoption Step 5, 2026-11-24).

GET /api/v1/staff/appointments/day?date=YYYY-MM-DD[&branch_id=..][&doctor_id=..][&include_cancelled=true][&limit=..][&cursor=..]

One provider-local calendar day of the caller's own provider, ordered by start time, then appointment reference. Paginated with an
opaque cursor: ``total`` is always the full number of appointments that match, so a client always knows when there is more than one
page (``has_more`` / ``next_cursor``); nothing is ever cut off silently.

Each row holds what a front desk needs to receive and call a patient: the reference, the times, the status and channel, the doctor,
branch, service and specialty names, the patient's name and full phone (as stored on the booking). Never included: national ID,
medical record numbers, clinical or booking notes, internal ids, who created the booking.
"""
from datetime import date, time

from pydantic import BaseModel, Field

from app.core.ids import EntityId


class DayListAppointment(BaseModel):
    appointment_reference: str
    start_time: time
    end_time: time
    status: str
    channel: str | None
    doctor_name: str | None
    branch_name: str | None
    service_name: str | None
    specialty_name: str | None
    patient_name: str
    phone: str


class DayListResponse(BaseModel):
    provider_id: EntityId                  # always the caller's own provider (from the verified token)
    date: date                         # the provider-local calendar day listed
    timezone: str                      # the provider's time zone (the day without ?date= is "today" there)
    branch_id: EntityId | None             # the filters as applied
    doctor_id: EntityId | None
    include_cancelled: bool
    total: int = Field(ge=0)           # every appointment that matches, over all pages
    count: int = Field(ge=0)           # the rows on this page
    limit: int
    has_more: bool
    next_cursor: str | None            # pass as ?cursor= for the next page; None on the last page
    items: list[DayListAppointment]
