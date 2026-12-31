"""Which Backend worker runs the notes agent of a consultation: one row per session, held for a short time and renewed (a lease).

Before this, "never two agents in one room" was true inside ONE process only. Now any number of workers may run the supervisor: a worker starts an agent
only while it HOLDS the session's lease, stores transcript lines only while it still holds it (checked in the same transaction), and another worker takes
over when the lease was released or has run out (the holder died). Times are the workers' own clocks: keep the hosts in time sync (the lease is 30 s).

    acquire   free, released or run out -> ours, with the next ``run_no``. Compare-and-set on ``run_no``, read back in the same transaction.
    renew     only what is still ours. A session missing from the answer was lost: its agent must stop.
    release   ours -> released (``state`` says how the run ended). The row stays: ``run_no`` > 1 means the agent was restarted.
    request_close  the doctor ended the call while an agent holds the session: the moment is kept HERE, so the existing ``consultation_sessions`` table
              needs no new status and no new column. Its row stays ``open`` until the agent has stored the last words; everywhere in the application such a
              session reads as ``closing`` (nobody joins, nothing said later is stored).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional
from uuid import UUID

from sqlalchemy import CheckConstraint, Column, DateTime, Integer, MetaData, PrimaryKeyConstraint, Table, Unicode, Uuid, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

LEASE_TTL = timedelta(seconds=30)
STATES = ("starting", "running", "released", "failed")

lease_metadata = MetaData()                      # the foreign key to the session is in the SQL migration
consultation_agent_leases = Table(
    "consultation_agent_leases", lease_metadata,
    Column("consultation_session_id", Integer, nullable=False, autoincrement=False),        # an existing session's id, never a number of this table's own
    Column("holder_id", Uuid(as_uuid=True), nullable=False),
    Column("run_no", Integer, nullable=False),
    Column("state", Unicode(16), nullable=False),
    Column("acquired_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("released_at", DateTime(timezone=True), nullable=True),
    Column("close_requested_at", DateTime(timezone=True), nullable=True),
    PrimaryKeyConstraint("consultation_session_id", name="pk_consultation_agent_leases"),
    CheckConstraint("run_no >= 1", name="ck_consultation_agent_leases_run"),
    CheckConstraint("state IN ('starting', 'running', 'released', 'failed')", name="ck_consultation_agent_leases_state"),
    schema="clinical_notes",
    implicit_returning=False,
)
_t, _c = consultation_agent_leases, consultation_agent_leases.c


def _aware(v: datetime) -> datetime:
    return v if v.tzinfo is not None else v.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class Lease:
    holder_id: UUID
    run_no: int
    state: str
    expires_at: datetime
    released: bool
    close_requested_at: Optional[datetime] = None

    def live(self, now: datetime) -> bool:
        return not self.released and now < self.expires_at


class AgentLeaseRepository:
    """SQL access only; nothing commits here (``acquire`` may roll back a lost race: call it in a transaction of its own)."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, session_id: int) -> Optional[Lease]:
        r = self.session.execute(select(_t).where(_c.consultation_session_id == session_id)).first()
        return None if r is None else Lease(r.holder_id, r.run_no, r.state, _aware(r.expires_at), r.released_at is not None,
                                         None if r.close_requested_at is None else _aware(r.close_requested_at))

    def acquire(self, session_id: int, holder: UUID, now: datetime, ttl: timedelta = LEASE_TTL) -> Optional[Lease]:
        current = self.get(session_id)
        values = dict(holder_id=holder, state="starting", acquired_at=now, expires_at=now + ttl, released_at=None)
        if current is None:
            try:
                self.session.execute(insert(_t).values(consultation_session_id=session_id, run_no=1, close_requested_at=None, **values))
            except IntegrityError:                                     # another worker inserted it first
                self.session.rollback()
                return None
            return Lease(holder, 1, "starting", now + ttl, False)
        if current.live(now):
            return None
        run = current.run_no + 1
        self.session.execute(update(_t).where(_c.consultation_session_id == session_id, _c.run_no == current.run_no).values(run_no=run, **values))
        after = self.get(session_id)
        return after if after is not None and after.holder_id == holder and after.run_no == run else None

    def renew(self, session_ids: Iterable[int], holder: UUID, now: datetime, ttl: timedelta = LEASE_TTL) -> set[int]:
        ids = list(session_ids)
        if not ids:
            return set()
        mine = (_c.consultation_session_id.in_(ids), _c.holder_id == holder, _c.released_at.is_(None))
        self.session.execute(update(_t).where(*mine).values(expires_at=now + ttl))
        return {r[0] for r in self.session.execute(select(_c.consultation_session_id).where(*mine))}

    def set_state(self, session_id: int, holder: UUID, state: str) -> None:
        self.session.execute(update(_t).where(_c.consultation_session_id == session_id, _c.holder_id == holder, _c.released_at.is_(None)).values(state=state))

    def release(self, session_id: int, holder: UUID, now: datetime, state: str = "released") -> None:
        self.session.execute(update(_t).where(_c.consultation_session_id == session_id, _c.holder_id == holder, _c.released_at.is_(None))
                             .values(state=state, released_at=now))

    def request_close(self, session_id: int, now: datetime) -> bool:
        """The doctor's end, once: False when nobody holds the session any more or its end was already asked for."""
        self.session.execute(update(_t).where(_c.consultation_session_id == session_id, _c.released_at.is_(None), _c.close_requested_at.is_(None))
                             .values(close_requested_at=now))
        lease = self.get(session_id)
        return lease is not None and lease.close_requested_at == now

    def held_by(self, session_id: int, holder: UUID, run_no: int, now: datetime) -> bool:
        lease = self.get(session_id)
        return lease is not None and lease.holder_id == holder and lease.run_no == run_no and lease.live(now)
