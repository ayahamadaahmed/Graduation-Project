"""Join grants of an online consultation: WHO may enter the LiveKit room, and as what. (MedMind integration, 2026-12-07.)

Ported from the tested consultation_poc design (``ConsultationAccessService``): the room identity of a participant is an OPAQUE grant id, never a name,
phone or MedMind id; the Clinical Notes agent maps every audio track to a person ONLY through the grant (``SqlGrantLookup``), so an identity MedMind did
not grant is never subscribed. One LIVE grant per person (role) per session: a second join by the same person while theirs is live gets the SAME grant id.

    consultation_join_grants   one row per grant. The doctor's row names the doctor, the patient's the patient. A grant ends at ``expires_at`` or when it is
                               REVOKED (consultation closed, appointment no longer a confirmed online one, consent flow stopped); a revoked or expired
                               grant is never returned again, and the agent removes that participant from the room.

The join RULE (who is allowed to get a grant) is in ``room_access``; this module stores and reads. Nothing here logs an id, a name or a phone.
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import Column, DateTime, Integer, MetaData, Table, Unicode, and_, insert, select, update
from sqlalchemy.orm import Session

from app.clinical_notes.booking_tables import appointments as _appointments
from app.clinical_notes.booking_tables import branches as _branches

grants_metadata = MetaData()          # foreign keys (session, provider, patient) live in the SQL migration

ROLES = ("doctor", "patient")
ASSURANCES = ("staff_session", "patient_phone_session", "patient_account_session")
GRANT_ID = re.compile(r"g-[0-9a-f]{24}")
EARLY_JOIN = timedelta(minutes=15)       # the tested PoC window: from 15 minutes before the start ...
LATE_JOIN = timedelta(minutes=30)        # ... to 30 minutes after the end, in the branch's time zone
MAX_GRANT_LIFETIME = timedelta(hours=12)

consultation_join_grants = Table(                                       # an existing table; its keys and checks live in the database
    "consultation_join_grants", grants_metadata,
    Column("grant_id", Unicode(40), primary_key=True),
    Column("consultation_session_id", Integer, nullable=False),
    Column("provider_id", Integer, nullable=False),
    Column("role", Unicode(16), nullable=False),
    Column("medmind_ref", Unicode(64), nullable=False),               # doctors.id or patients.id (text), what the agent calls the participant's owner
    Column("assurance", Unicode(32), nullable=False),
    Column("issued_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
    schema="clinical_notes",
    implicit_returning=False,
)


class JoinGrantRefused(Exception):
    """A short public code only (no id, no name)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _aware(v: Optional[datetime]) -> Optional[datetime]:
    return None if v is None else (v if v.tzinfo is not None else v.replace(tzinfo=timezone.utc))


@dataclass(frozen=True)
class GrantRecord:
    grant_id: str = field(repr=False)
    consultation_session_id: int = field(repr=False)
    provider_id: int = field(repr=False)
    role: str
    medmind_ref: str = field(repr=False)
    assurance: str
    issued_at: datetime
    expires_at: datetime
    revoked_at: Optional[datetime]

    def live(self, now: datetime) -> bool:
        return self.revoked_at is None and now < self.expires_at


def new_grant_id() -> str:
    return "g-" + secrets.token_hex(12)


def _to_time(v: Any) -> time:
    if isinstance(v, time):
        return v
    return time.fromisoformat(str(v))


def _to_date(v: Any) -> date:
    return v if isinstance(v, date) and not isinstance(v, datetime) else date.fromisoformat(str(v)[:10])


def window_of(scheduled_date: Any, start: Any, end: Any, tz: str) -> tuple[datetime, datetime]:
    """[open, close) as aware instants from the branch-local schedule (the PoC's rule). Raises JoinGrantRefused('OUTSIDE_WINDOW') if unusable."""
    try:
        zone = ZoneInfo(tz)
        d = _to_date(scheduled_date)
        s = datetime.combine(d, _to_time(start), tzinfo=zone)
        e = datetime.combine(d, _to_time(end), tzinfo=zone)
    except Exception:
        raise JoinGrantRefused("OUTSIDE_WINDOW") from None
    if e <= s:
        raise JoinGrantRefused("OUTSIDE_WINDOW")
    return s - EARLY_JOIN, e + LATE_JOIN


class JoinGrantRepository:
    """SQL access only; nothing commits here."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def appointment_window(self, *, provider_id: int, appointment_id: int) -> tuple[datetime, datetime]:
        a, b = _appointments.c, _branches.c
        row = self.session.execute(
            select(a.scheduled_date, a.start_time, a.end_time, b.timezone).select_from(_appointments.outerjoin(_branches, and_(b.id == a.branch_id, b.provider_id == a.provider_id)))
            .where(a.id == appointment_id, a.provider_id == provider_id)).first()
        if row is None or row.scheduled_date is None or row.start_time is None or row.end_time is None:
            raise JoinGrantRefused("OUTSIDE_WINDOW")
        return window_of(row.scheduled_date, row.start_time, row.end_time, row.timezone or "UTC")

    def _record(self, r: Any) -> GrantRecord:
        return GrantRecord(r.grant_id, r.consultation_session_id, r.provider_id, r.role, r.medmind_ref, r.assurance, _aware(r.issued_at),
                           _aware(r.expires_at), _aware(r.revoked_at))

    def live_for(self, *, consultation_session_id: int, role: str, now: datetime) -> Optional[GrantRecord]:
        c = consultation_join_grants.c
        r = self.session.execute(select(consultation_join_grants).where(c.consultation_session_id == consultation_session_id, c.role == role,
                                                                       c.revoked_at.is_(None))).first()
        if r is None:
            return None
        rec = self._record(r)
        return rec if rec.live(now) else None

    def get(self, grant_id: str) -> Optional[GrantRecord]:
        if not isinstance(grant_id, str) or GRANT_ID.fullmatch(grant_id) is None:        # exact form first: SQL Server's = ignores trailing blanks
            return None
        r = self.session.execute(select(consultation_join_grants).where(consultation_join_grants.c.grant_id == grant_id)).first()
        if r is None or r.grant_id != grant_id:
            return None
        return self._record(r)

    def issue(self, *, consultation_session_id: int, provider_id: int, role: str, medmind_ref: str, assurance: str, now: datetime,
              expires_at: datetime) -> GrantRecord:
        if role not in ROLES or assurance not in ASSURANCES:
            raise ValueError("invalid grant")
        expires_at = min(expires_at, now + MAX_GRANT_LIFETIME)
        if expires_at <= now:
            raise JoinGrantRefused("OUTSIDE_WINDOW")
        c = consultation_join_grants.c                             # a grant that merely EXPIRED still holds the one-live-grant index: end it first
        self.session.execute(update(consultation_join_grants).where(c.consultation_session_id == consultation_session_id, c.role == role,
                                                                    c.revoked_at.is_(None), c.expires_at <= now).values(revoked_at=now))
        values = dict(grant_id=new_grant_id(), consultation_session_id=consultation_session_id, provider_id=provider_id, role=role, medmind_ref=medmind_ref,
                      assurance=assurance, issued_at=now, expires_at=expires_at, revoked_at=None)
        self.session.execute(insert(consultation_join_grants).values(**values))
        return self._record(type("R", (), values))

    def revoke_all(self, *, consultation_session_id: int, now: datetime) -> int:
        c = consultation_join_grants.c
        res = self.session.execute(update(consultation_join_grants).where(c.consultation_session_id == consultation_session_id, c.revoked_at.is_(None))
                                   .values(revoked_at=now))
        return int(res.rowcount or 0)

    def revoke_role(self, *, consultation_session_id: int, role: str, now: datetime) -> int:
        c = consultation_join_grants.c
        res = self.session.execute(update(consultation_join_grants).where(c.consultation_session_id == consultation_session_id, c.role == role,
                                                                          c.revoked_at.is_(None)).values(revoked_at=now))
        return int(res.rowcount or 0)
