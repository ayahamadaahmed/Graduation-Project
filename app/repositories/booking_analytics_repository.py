"""Read-only appointment counts for the booking analytics (feature adoption Step 4, 2026-11-23).

One grouped SELECT, bound to ONE provider (the verified tenant). Nothing here writes or commits. The ``appointments`` table has no
ORM model in this Backend, so the query uses a lightweight table construct with only the columns it reads (parameterized; no SQL
text is built from input), the same way as the Step 1 care-relationship check.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, String, column, func, select, table
from sqlalchemy.orm import Session

_appointments = table(
    "appointments",
    column("provider_id", Integer()),
    column("scheduled_date", Date()),
    column("created_at", DateTime()),
    column("status", String(20)),
    column("channel", String(20)),
    column("created_by_type", String(20)),
    schema="booking_ai",
)


class BookingAnalyticsRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _grouped(self, *conditions) -> list[dict]:
        # GROUP BY the plain columns: SQL Server cannot match a parameterized expression (COALESCE(channel, @p)) in the select list
        # with the same expression in GROUP BY. A NULL channel or creator type becomes "unknown" here, and equal keys are merged.
        a = _appointments.c
        statement = (
            select(a.status, a.channel, a.created_by_type, func.count().label("n"))
            .where(*conditions)
            .group_by(a.status, a.channel, a.created_by_type)
        )
        merged: dict[tuple[str, str, str], int] = {}
        for row in self.session.execute(statement):
            key = (row.status, row.channel or "unknown", row.created_by_type or "unknown")
            merged[key] = merged.get(key, 0) + int(row.n)
        return [{"status": s, "channel": c, "created_by_type": b, "count": n} for (s, c, b), n in sorted(merged.items())]

    def counts_by_appointment_date(self, *, provider_id: int, date_from: date, date_to: date) -> list[dict]:
        """Appointments whose scheduled (provider-local) date is in [date_from, date_to]."""
        a = _appointments.c
        return self._grouped(a.provider_id == provider_id, a.scheduled_date >= date_from, a.scheduled_date <= date_to)

    def counts_by_creation_time(self, *, provider_id: int, start_utc: datetime, end_utc: datetime) -> list[dict]:
        """Appointments created in [start_utc, end_utc) (created_at is stored in UTC, without an offset)."""
        a = _appointments.c
        return self._grouped(a.provider_id == provider_id, a.created_at >= start_utc, a.created_at < end_utc)
