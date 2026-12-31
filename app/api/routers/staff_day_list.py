"""Front-desk day list (feature adoption Step 5, 2026-11-24): every appointment of one provider-local day, for the front desk.

    GET /api/v1/staff/appointments/day?date=YYYY-MM-DD[&branch_id=..][&doctor_id=..][&include_cancelled=true][&limit=..][&cursor=..]

Your Step 5 decisions:
  * who: a Provider Admin (every branch of the own provider), or a receptionist with the existing ``booking.view`` grant, and then
    only the branches granted to them (no branch granted = nothing). Doctor and lab staff are refused (decision F1, deferred). The
    role and the permission are checked by the trust layer from the route registry, like every other appointment read;
  * which day: ONE calendar day of the provider; without ?date= it is today in the provider's time zone;
  * filters: optional branch_id and doctor_id. A branch or doctor of another provider, and a branch the receptionist was not granted,
    all answer the same 404 (never "forbidden", nothing about which ids exist) BEFORE any appointment is read, and the refusal is
    audited;
  * rows: the patient's name and FULL phone (the front desk calls patients); never national ID, medical record numbers or notes;
  * statuses: the existing ones; cancelled rows only with include_cancelled=true;
  * size: pages of at most 200 rows (default 100) with an opaque cursor; ``total`` always gives the full count, so nothing is ever
    cut off silently;
  * audit: one ``staff_audit_logs`` row for each successful call (the verified staff identity and provider; the date, the filters,
    the rows returned and the total in resource_id). No patient data is written to the audit;
  * read only otherwise: no booking route, status, table, MCP tool or AI contract is changed.
"""
from __future__ import annotations

import base64
import binascii
import re
from datetime import date, datetime, time
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, HTTPException, Query

from app.core.ids import EntityId
from app.api.booking_scope import allowed_branches
from app.api.dependencies import DatabaseSession
from app.api.trust import ProtectedContext
from app.models.staff_audit_log import StaffAuditLog
from app.repositories.staff_day_list_repository import StaffDayListRepository
from app.schemas.staff_day_list import DayListAppointment, DayListResponse

_PATH = "/api/v1/staff/appointments/day"
_C_DAY = ProtectedContext("GET", _PATH)

ACTION = "booking.day_list"
RESOURCE_TYPE = "appointment_day"
DEFAULT_LIMIT = 100
MAX_LIMIT = 200
_CURSOR_VERSION = "d1"
_REFERENCE = re.compile(r"[A-Za-z0-9_-]{1,40}")

router = APIRouter(prefix="/staff/appointments", tags=["staff-appointments"])


def _now(zone: ZoneInfo) -> datetime:  # one place for "now" (the tests set the clock here)
    return datetime.now(zone)


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=500, detail={"code": "PROVIDER_TIMEZONE_INVALID",
                                                     "message": "The provider's time zone is not valid."}) from exc


def _cursor_error() -> HTTPException:
    return HTTPException(status_code=422, detail={"code": "INVALID_CURSOR",
                                                  "message": "The cursor is not valid for this list. Start again without a cursor."})


def encode_cursor(day: date, start: time, reference: str) -> str:
    raw = f"{_CURSOR_VERSION}|{day.isoformat()}|{start.strftime('%H:%M:%S')}|{reference}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[date, time, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        version, day, start, reference = raw.split("|")
        if version != _CURSOR_VERSION or not _REFERENCE.fullmatch(reference):
            raise ValueError
        return date.fromisoformat(day), time.fromisoformat(start), reference
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise _cursor_error() from exc


def _resource(day: date, branch_id: EntityId | None, doctor_id: EntityId | None, include_cancelled: bool, rows: int, total: int) -> str:
    """The date and the filters in at most 100 characters (ids without dashes); never patient data."""
    value = (f"{day.isoformat()}|b:{branch_id or '-'}|d:{doctor_id or '-'}"
             f"|c:{int(include_cancelled)}|n:{rows}|t:{total}")
    return value[:100]


def _audit(context, session, outcome: str, resource_id: str) -> None:
    staff = context.staff
    session.add(StaffAuditLog(provider_id=staff.provider_id, user_id=staff.user_id, membership_id=staff.membership_id,
                              patient_id=None, action=ACTION, resource_type=RESOURCE_TYPE, resource_id=resource_id, outcome=outcome))
    session.commit()


def _not_found(context, session, resource_id: str, code: str, what: str) -> HTTPException:
    _audit(context, session, "denied", resource_id)
    return HTTPException(status_code=404, detail={"code": code, "message": f"The {what} was not found for this provider."})


def _name(language: str, ar: str | None, en: str | None) -> str | None:
    return (en or ar) if language == "en" else (ar or en)


@router.get("/day", response_model=DayListResponse)
def front_desk_day_list(
    context: _C_DAY,
    session: DatabaseSession,
    date_: Annotated[date | None, Query(alias="date")] = None,
    branch_id: EntityId | None = None,
    doctor_id: EntityId | None = None,
    include_cancelled: bool = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    cursor: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
) -> DayListResponse:
    provider = context.provider
    zone = _zone(provider.timezone)
    after = None
    if cursor is not None:
        cursor_day, start, reference = decode_cursor(cursor)
        if date_ is not None and date_ != cursor_day:
            raise _cursor_error()
        date_ = cursor_day                      # a next page stays on the cursor's day, even after midnight
        after = (start, reference)
    day = date_ or _now(zone).date()

    # access first: nothing about an appointment is read before the branch and doctor are known to be the caller's to see
    repository = StaffDayListRepository(session)
    allowed = allowed_branches(context)        # None = every branch of the provider (Provider Admin)
    denied = _resource(day, branch_id, doctor_id, include_cancelled, 0, 0)
    if branch_id is not None:
        if (allowed is not None and branch_id not in allowed) or not repository.branch_of_provider(provider_id=provider.id, branch_id=branch_id):
            raise _not_found(context, session, denied, "BRANCH_NOT_FOUND", "branch")
        branches = frozenset({branch_id})
    else:
        branches = allowed
    if doctor_id is not None and not repository.doctor_of_provider(provider_id=provider.id, doctor_id=doctor_id):
        raise _not_found(context, session, denied, "DOCTOR_NOT_FOUND", "doctor")

    filters = {"provider_id": provider.id, "day": day, "branch_ids": branches, "doctor_id": doctor_id, "include_cancelled": include_cancelled}
    if branches is not None and not branches:   # a receptionist with no granted branch sees nothing
        total, rows = 0, []
    else:
        total = repository.count_day(**filters)
        rows = repository.list_day(after=after, limit=limit + 1, **filters)
    has_more = len(rows) > limit
    rows = rows[:limit]
    language = provider.default_language
    items = [
        DayListAppointment(
            appointment_reference=r["appointment_reference"], start_time=r["start_time"], end_time=r["end_time"], status=r["status"],
            channel=r["channel"], doctor_name=_name(language, r["doctor_ar"], r["doctor_en"]),
            branch_name=_name(language, r["branch_ar"], r["branch_en"]), service_name=_name(language, r["service_ar"], r["service_en"]),
            specialty_name=_name(language, r["specialty_ar"], r["specialty_en"]), patient_name=r["patient_name"], phone=r["phone"],
        )
        for r in rows
    ]
    next_cursor = encode_cursor(day, items[-1].start_time, items[-1].appointment_reference) if has_more else None
    _audit(context, session, "success", _resource(day, branch_id, doctor_id, include_cancelled, len(items), total))
    return DayListResponse(
        provider_id=provider.id, date=day, timezone=provider.timezone, branch_id=branch_id, doctor_id=doctor_id,
        include_cancelled=include_cancelled, total=total, count=len(items), limit=limit, has_more=has_more, next_cursor=next_cursor,
        items=items,
    )
