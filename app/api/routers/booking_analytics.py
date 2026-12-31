"""Read-only booking analytics for the Provider Admin (feature adoption Step 4, 2026-11-23).

    GET /api/v1/analytics/appointments?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD[&date_basis=appointment|created]

  * Who: a Provider Admin only (route registry class B, role provider_admin). The provider is the one in the verified token: no
    parameter or header can choose another provider (a conflicting X-Tenant-ID header is refused by the trust layer).
  * What: counts of the provider's appointments by status, by channel and by creator type, plus one row per combination. Counts
    only: no appointment, patient, doctor or staff identity.
  * Which appointments (date_basis):
      appointment (default)  the appointment's scheduled date is in [date_from, date_to] (the provider's local calendar dates, as
                             stored in scheduled_date)
      created                the booking was made during the provider's local calendar days date_from .. date_to (created_at is UTC:
                             the local day boundaries are converted with the provider's time zone)
  * Range: date_to on or after date_from, at most 366 calendar days (both inclusive); otherwise 422 INVALID_DATE_RANGE.
  * Read only: one grouped SELECT; nothing is written (no audit row either: auditing staff reads is a later, separately reviewed step).
  * No booking route, booking status, MCP tool or database object changes.
"""
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException

from app.api.dependencies import DatabaseSession
from app.api.trust import ProtectedProvider, ProtectedStaff
from app.repositories.booking_analytics_repository import BookingAnalyticsRepository
from app.schemas.booking_analytics import AppointmentAnalyticsResponse, AppointmentCountRow

MAX_RANGE_DAYS = 366
_PATH = "/api/v1/analytics/appointments"
_P_ANALYTICS = ProtectedProvider("GET", _PATH)
_S_ANALYTICS = ProtectedStaff("GET", _PATH)

router = APIRouter(tags=["booking analytics"])


def _range_error() -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={"code": "INVALID_DATE_RANGE",
                "message": f"date_to must be on or after date_from, and the range at most {MAX_RANGE_DAYS} days."},
    )


def _utc_bounds(date_from: date, date_to: date, zone_name: str) -> tuple[datetime, datetime]:
    """[local date_from 00:00, local date_to + 1 day 00:00) as naive UTC datetimes (created_at is stored in UTC without an offset)."""
    try:
        zone = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=500, detail={"code": "PROVIDER_TIMEZONE_INVALID",
                                                     "message": "The provider's time zone is not valid."}) from exc

    def to_utc(day: date) -> datetime:
        return datetime.combine(day, time.min, tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)

    return to_utc(date_from), to_utc(date_to + timedelta(days=1))


@router.get("/analytics/appointments", response_model=AppointmentAnalyticsResponse)
def appointment_analytics(
    provider: _P_ANALYTICS,
    staff: _S_ANALYTICS,
    session: DatabaseSession,
    date_from: date,
    date_to: date,
    date_basis: Literal["appointment", "created"] = "appointment",
) -> AppointmentAnalyticsResponse:
    if date_to < date_from or (date_to - date_from).days >= MAX_RANGE_DAYS:
        raise _range_error()
    repository = BookingAnalyticsRepository(session)
    if date_basis == "appointment":
        found = repository.counts_by_appointment_date(provider_id=provider.id, date_from=date_from, date_to=date_to)
    else:
        start_utc, end_utc = _utc_bounds(date_from, date_to, provider.timezone)
        found = repository.counts_by_creation_time(provider_id=provider.id, start_utc=start_utc, end_utc=end_utc)
    rows = [AppointmentCountRow(**row) for row in found]
    by_status: dict[str, int] = {}
    by_channel: dict[str, int] = {}
    by_creator: dict[str, int] = {}
    for row in rows:
        by_status[row.status] = by_status.get(row.status, 0) + row.count
        by_channel[row.channel] = by_channel.get(row.channel, 0) + row.count
        by_creator[row.created_by_type] = by_creator.get(row.created_by_type, 0) + row.count
    return AppointmentAnalyticsResponse(
        provider_id=provider.id, date_basis=date_basis, date_from=date_from, date_to=date_to, timezone=provider.timezone,
        total=sum(row.count for row in rows), by_status=by_status, by_channel=by_channel, by_created_by_type=by_creator, rows=rows,
    )
