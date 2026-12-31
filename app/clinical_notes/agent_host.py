"""Runs the Clinical Notes LiveKit agent INSIDE the Backend process. (MedMind integration, 2026-12-07.)  OFF unless CONSULTATION_AGENT_ENABLED.

The Backend decides everything; the agent (``medscribe_livekit``, in the Clinical Notes folder) only reads what this module hands it:
  * which consultations are open right now (SQL),
  * the consent state of each (``ConsentConnection``: the stored history, a new transaction for every read),
  * the join grants of each (SQL), and
  * where committed transcript lines go (SQL, append-only).
For every OPEN session of a confirmed online appointment one agent is started (``AgentSupervisor``), and stopped when the session closes. The agent joins the
room as a visible AI participant; joining authorizes nothing: it captures audio only while both consents are active.

ONE AGENT PER ROOM, WITH ANY NUMBER OF WORKERS: an agent runs only while its worker holds the session's lease (``agent_leases``); the transcript sink checks
the lease again in the transaction of every write. A worker that dies is replaced when its lease runs out (30 s) and the transcript is marked potentially
incomplete (``agent_restarted``).

THE END OF A CALL: the doctor's end makes the session ``closing``. The agent finishes the speech it already holds (consent still evaluated), lines that START
after the end are thrown away, and only then the session becomes ``closed``, the grants end and the room is deleted. A session whose appointment window is
over is ended the same way, so a forgotten call never keeps an agent in a room.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.clinical_notes import encounter_link
from app.clinical_notes.booking_tables import providers as _providers
from app.clinical_notes.db_context import DbActor, DbContextUnavailable, acting_as
from app.clinical_notes.agent_leases import AgentLeaseRepository, Lease
from app.clinical_notes.consent_connection import ConsentConnection
from app.clinical_notes.consultation_store import ConsultationSessionRepository, SessionConflict, consultation_sessions
from app.clinical_notes.join_grants import GrantRecord, JoinGrantRefused, JoinGrantRepository, consultation_join_grants
from app.clinical_notes.transcript_store import TranscriptRepository
from app.core.config import Settings

logger = logging.getLogger("uvicorn.error")
SCAN_INTERVAL_S = 2.0
HEARTBEAT_S = 8.0                  # the lease lasts 30 s: three missed renewals lose it
RETRY_AFTER_FAILURE_S = 15.0       # an agent that could not start (no speech provider, no LiveKit) is tried again after this long, not every scan
FINISH_S = 20.0                    # how long a normal end waits for speech already heard
SHUTDOWN_FINISH_S = 6.0            # the Backend's own shutdown gives this module 10 s in all


class LeaseLost(RuntimeError):
    """This worker no longer holds the session's lease: nothing more is stored for it."""


def _engine_modules():
    """Imported late: the agent package lives in the Clinical Notes folder (see runtime_paths)."""
    from app.clinical_notes.runtime_paths import ensure_clinical_notes_on_path

    ensure_clinical_notes_on_path()
    from medscribe_livekit.engine.consent_gate import ConsentCheck, ConsentUnavailable
    from medscribe_livekit.engine.contracts import JoinGrant
    from medscribe_livekit.engine.room_control import RoomControl
    from medscribe_livekit.engine.room_tokens import LiveKitTokenIssuer
    from medscribe_livekit.runtime.agent import ConsultationAgent
    from medscribe_livekit.runtime.ports import SessionBinding

    return ConsentCheck, ConsentUnavailable, JoinGrant, RoomControl, LiveKitTokenIssuer, ConsultationAgent, SessionBinding


class SqlTranscriptSink:
    """``TranscriptSink`` of ONE agent run: each call is its own short transaction, run on the agent's worker thread (never inside the consent gate's lock).
    ``seq_base`` is the last line number stored by earlier runs: the engine numbers every run from 1, the transcript never reuses a number."""

    def __init__(self, session_factory: Callable[[], Session], session_id: int, *, holder: UUID, run_no: int, seq_base: int,
                 extra_reasons: Callable[[], tuple] = lambda: (), clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._factory, self._id, self._holder, self._run, self._base = session_factory, session_id, holder, run_no, seq_base
        self._extra, self._clock = extra_reasons, clock
        self.after_end_dropped = 0

    def _in_transaction(self, work: Callable[[Session], None]) -> None:
        db = self._factory()
        try:
            if not AgentLeaseRepository(db).held_by(self._id, self._holder, self._run, self._clock()):
                raise LeaseLost()
            work(db)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def append(self, binding: Any, lines: Any) -> None:
        def work(db: Session) -> None:
            ended = AgentLeaseRepository(db).get(self._id).close_requested_at
            keep = list(lines)
            if ended is not None:
                origin = db.execute(select(consultation_sessions.c.timeline_origin).where(consultation_sessions.c.id == self._id)).scalar_one()
                end_ms = int((ended - (origin if origin.tzinfo is not None else origin.replace(tzinfo=timezone.utc))).total_seconds() * 1000)
                keep = [l for l in keep if l.start_ms < end_ms]          # said after the doctor ended the consultation: never stored
                self.after_end_dropped += len(lines) - len(keep)
            TranscriptRepository(db).append_lines(self._id, keep, seq_base=self._base)
        self._in_transaction(work)

    def completeness(self, binding: Any, report: Any) -> None:
        self._in_transaction(lambda db: TranscriptRepository(db).append_status(
            self._id, potentially_incomplete=report.potentially_incomplete, reasons=tuple(report.reasons) + tuple(self._extra()), stops=report.stops))


@dataclass(frozen=True)
class SessionWork:
    """One unfinished consultation as the last scan read it."""

    binding: Any
    session_id: int
    status: str                    # open | closing
    wanted: bool                   # an agent belongs in the room: open, still a confirmed online appointment, inside its window
    overdue: bool                  # still open after the appointment window ended
    lease: Optional[Lease]
    provider_id: int = 0           # whose consultation it is: the agent acts at the database for this one provider only


def unfinished_sessions(session_factory: Callable[[], Session], SessionBinding: Any, now: datetime) -> List[SessionWork]:
    """The unfinished consultations of every active provider, read one provider at a time: the agent's database identity never spans two tenants."""
    db = session_factory()
    try:
        ids = db.execute(select(_providers.c.id).where(_providers.c.is_active == True).order_by(_providers.c.id)).scalars().all()  # noqa: E712
    finally:
        db.rollback()
        db.close()
    return [w for p in ids for w in _unfinished_of(acting_as(session_factory, DbActor("service", provider_id=p)), p, SessionBinding, now)]


def _unfinished_of(session_factory: Callable[[], Session], provider_id: int, SessionBinding: Any, now: datetime) -> List[SessionWork]:
    from app.clinical_notes.room_access import room_name

    db = session_factory()
    try:
        repo, grants, leases, out = ConsultationSessionRepository(db), JoinGrantRepository(db), AgentLeaseRepository(db), []
        for (ref,) in db.execute(select(consultation_sessions.c.session_ref).where(
                consultation_sessions.c.status == "open", consultation_sessions.c.provider_id == provider_id)).all():
            record = repo.get_by_session_ref(ref)
            if record is None or not record.is_unfinished or record.appointment_id is None:
                continue
            try:
                over = now >= grants.appointment_window(provider_id=record.provider_id, appointment_id=record.appointment_id)[1]
            except JoinGrantRefused:
                over = False                                             # no usable schedule: nobody can join, but the session is the doctor's to end
            binding = SessionBinding(record.session_ref, room_name(record.session_ref), record.poc.tenant_id, record.poc.patient_ref,
                                     record.poc.appointment_ref, record.timeline_origin)
            out.append(SessionWork(binding, record.id, record.status, record.is_open and not over and repo.appointment_recordable(record),
                                   record.is_open and over, leases.get(record.id), record.provider_id))
        return out
    finally:
        db.rollback()
        db.close()


class AgentSupervisor:
    def __init__(self, settings: Settings, session_factory: Callable[[], Session], *, stt_choice: Any = None,
                 bridge_options: Optional[dict] = None, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 worker_id: Optional[UUID] = None) -> None:
        (self._ConsentCheck, self._Unavailable, self._JoinGrant, self._RoomControl, self._Issuer, self._Agent, self._Binding) = _engine_modules()
        self._settings, self._factory, self._clock = settings, session_factory, clock
        self._stt = stt_choice
        from medscribe.domain.enums import Language
        self._bridge_options = bridge_options if bridge_options is not None else dict(language=Language.MIXED,
            rotate_after_ms=settings.consultation_stt_rotate_after_s * 1000, rotate_max_ms=settings.consultation_stt_rotate_max_s * 1000)
        self.worker_id = worker_id or uuid4()
        self._agents: Dict[str, Any] = {}
        self._provider: Dict[str, int] = {}                              # session_ref -> whose consultation it is
        self._held: Dict[str, int] = {}                                 # leases this worker holds: session_ref -> consultation id
        self._busy: Dict[str, asyncio.Task] = {}                         # one start or stop per session at a time; one slow session never delays another
        self._retry_at: Dict[str, float] = {}
        self._control: Any = None
        self._issuer: Any = None
        self._loops: List[asyncio.Task] = []
        self._stopping = False
        self.errors = 0
        self.last_error_type = ""                                     # the exception CLASS only: never a message (it could name a value)

    # ------------------------------------------------------------------ the ports handed to every agent
    def _to_engine_grant(self, rec: GrantRecord, appointment_ref: str) -> Any:
        return self._JoinGrant(rec.grant_id, appointment_ref, rec.role, rec.medmind_ref, rec.assurance, rec.expires_at)

    def _grants_for(self, factory: Callable[[], Session], session_id: int, appointment_ref: str) -> Callable[[], Dict[str, Any]]:
        def load() -> Dict[str, Any]:
            db = factory()
            try:
                now, c = self._clock(), consultation_join_grants.c
                rows = db.execute(select(c.grant_id).where(c.consultation_session_id == session_id, c.revoked_at.is_(None))).all()
                repo, out = JoinGrantRepository(db), {}
                for (gid,) in rows:
                    rec = repo.get(gid)
                    if rec is not None and rec.live(now):
                        out[gid] = self._to_engine_grant(rec, appointment_ref)
                return out
            finally:
                db.rollback()
                db.close()
        return load

    def _grant_one(self, factory: Callable[[], Session], session_id: int, appointment_ref: str) -> Callable[[str], Any]:
        def one(gid: str) -> Any:
            db = factory()
            try:
                rec = JoinGrantRepository(db).get(gid)
                if rec is None or rec.consultation_session_id != session_id or not rec.live(self._clock()):
                    return None
                return self._to_engine_grant(rec, appointment_ref)
            finally:
                db.rollback()
                db.close()
        return one

    # ------------------------------------------------------------------ database steps (each its own transaction, off the event loop)
    def _as(self, provider_id: int) -> Callable[[], Session]:
        return acting_as(self._factory, DbActor("service", provider_id=provider_id))

    async def _db(self, provider_id: int, work: Callable[[Session], Any]) -> Any:
        def run() -> Any:
            db = self._as(provider_id)()
            try:
                result = work(db)
                db.commit()
                return result
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()
        return await asyncio.get_running_loop().run_in_executor(None, run)

    def _failed(self, event: str, error: BaseException) -> None:
        self.errors += 1
        self.last_error_type = type(error).__name__
        logger.warning("%s type=%s", event, self.last_error_type)

    def _acquire(self, db: Session, session_id: int) -> Optional[tuple]:
        """(run_no, seq_base), or None when another worker holds it. A second run is reported at once: the time between the runs was not transcribed."""
        lease = AgentLeaseRepository(db).acquire(session_id, self.worker_id, self._clock())
        if lease is None:
            return None
        repo = TranscriptRepository(db, clock=self._clock)
        base = repo.last_seq(session_id)
        if lease.run_no > 1:
            repo.append_status(session_id, potentially_incomplete=True, reasons=("agent_restarted",), stops=())
        return lease.run_no, base

    def _finalize(self, db: Session, session_id: int, session_ref: str, *, also_open: bool = False) -> None:
        """closing (``also_open``: or a forgotten open one) -> closed, every grant ends, the visit is completed. Safe to repeat."""
        now, repo = self._clock(), ConsultationSessionRepository(db)
        record = repo.get_by_session_ref(session_ref)
        JoinGrantRepository(db).revoke_all(consultation_session_id=session_id, now=now)
        if record is not None and (record.status == "closing" or also_open and record.is_open):
            repo.finish(record, expected_revision=record.revision, status="closed", now=now)
            encounter_link.complete(db, encounter_id=record.encounter_id, provider_id=record.provider_id, appointment_id=record.appointment_id, now=now)

    def _finalize_orphan(self, db: Session, work: SessionWork) -> None:
        """A consultation that ended (or whose window is over) while no worker held its agent. When the last worker did not give its lease back it died:
        the transcript says so."""
        if work.lease is not None and not work.lease.released:
            TranscriptRepository(db, clock=self._clock).append_status(work.session_id, potentially_incomplete=True, reasons=("agent_lost_at_end",), stops=())
        self._finalize(db, work.session_id, work.binding.session_ref, also_open=work.overdue)

    def _close_overdue(self, db: Session, session_ref: str) -> None:
        repo = ConsultationSessionRepository(db)
        record = repo.get_by_session_ref(session_ref)
        if record is not None and record.is_open:
            repo.begin_close(record, expected_revision=record.revision, now=self._clock())
            logger.info("consultation_window_over_closing")

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        s = self._settings
        key, secret = s.livekit_api_key.get_secret_value(), s.livekit_api_secret.get_secret_value()
        self._issuer = self._Issuer(key, secret)
        self._control = await self._RoomControl(s.livekit_http_url, key, secret, allow_remote=s.livekit_allow_remote).__aenter__()
        self._loops = [asyncio.ensure_future(self._every(SCAN_INTERVAL_S, self.scan)), asyncio.ensure_future(self._every(HEARTBEAT_S, self.heartbeat))]

    async def stop(self) -> None:
        """The Backend is stopping: every agent stores what it can, side by side, and gives its lease back. Rooms stay: the next worker comes back to them."""
        self._stopping = True
        for task in self._loops:
            task.cancel()
        await asyncio.gather(*self._loops, return_exceptions=True)
        for ref in list(self._held):
            self._spawn(ref, self._end(ref, finish_s=SHUTDOWN_FINISH_S))
        await asyncio.gather(*list(self._busy.values()), return_exceptions=True)
        if self._control is not None:
            await self._control.__aexit__(None, None, None)

    async def _every(self, seconds: float, step: Callable[[], Any]) -> None:
        while not self._stopping:
            try:
                await step()
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - one failed round never ends the supervisor; the next one retries
                self._failed("agent_supervisor_round_failed", error)
            await asyncio.sleep(seconds)

    def _spawn(self, ref: str, work: Any) -> None:
        """Run a start or stop for one session, after the one already running for it (if any)."""
        before = self._busy.get(ref)

        async def run() -> None:
            if before is not None:
                await asyncio.gather(before, return_exceptions=True)
            await work

        task = asyncio.ensure_future(run())
        self._busy[ref] = task

        def done(t: asyncio.Task) -> None:
            if self._busy.get(ref) is t:
                self._busy.pop(ref, None)
            if not t.cancelled() and t.exception() is not None:
                self._failed("consultation_agent_step_failed", t.exception())
        task.add_done_callback(done)

    async def settle(self) -> None:
        """Wait for the starts and stops in progress (the tests; never needed in the running Backend)."""
        while self._busy:
            await asyncio.gather(*list(self._busy.values()), return_exceptions=True)
            await asyncio.sleep(0)

    async def scan(self) -> None:
        now, loop = self._clock(), asyncio.get_running_loop()
        try:
            found = await loop.run_in_executor(None, unfinished_sessions, self._factory, self._Binding, now)
        except (SQLAlchemyError, DbContextUnavailable) as error:
            self._failed("agent_supervisor_database_unavailable", error)
            return                                                       # running agents' own consent reads stop the capture
        seen = {w.binding.session_ref: w for w in found}
        self._provider.update({ref: w.provider_id for ref, w in seen.items()})
        for ref in [r for r in self._held if r not in self._busy]:
            w = seen.get(ref)
            if w is None or not w.wanted:                                # ended, closing, overdue, or no longer a confirmed online appointment
                if w is not None and w.overdue:
                    await self._db(w.provider_id, lambda db, r=ref: self._close_overdue(db, r))
                self._spawn(ref, self._end(ref, over=True))
        for ref, w in seen.items():
            if ref in self._busy or ref in self._held:
                continue
            free = w.lease is None or not w.lease.live(now)
            # a session no agent of this version ever ran (no lease row: records from before) is never closed for its doctor
            if free and w.lease is not None and (w.status == "closing" or w.overdue):
                try:
                    await self._db(w.provider_id, lambda db, x=w: self._finalize_orphan(db, x))
                    await self._delete_room(w.binding.room)
                except SessionConflict:
                    pass                                                 # another worker finished it first
            elif w.wanted and free and loop.time() >= self._retry_at.get(ref, 0.0):
                self._spawn(ref, self._begin(w))

    async def heartbeat(self) -> None:
        held = dict(self._held)
        if not held:
            return
        kept: set = set()
        for provider in {self._provider[ref] for ref in held}:
            mine = [i for ref, i in held.items() if self._provider[ref] == provider]
            kept |= await self._db(provider, lambda db, ids=mine: AgentLeaseRepository(db).renew(ids, self.worker_id, self._clock()))
        for ref, session_id in held.items():
            if session_id not in kept and self._held.get(ref) == session_id and ref not in self._busy:
                logger.warning("consultation_agent_lease_lost")
                self._spawn(ref, self._end(ref, finish_s=0.5))

    async def _delete_room(self, room: str) -> None:
        try:
            await self._control.delete_room(room)
        except Exception as error:  # noqa: BLE001 - the room also ends by itself when it is empty (empty_timeout)
            self._failed("consultation_room_close_failed", error)

    async def _begin(self, work: SessionWork) -> None:
        binding, ref = work.binding, work.binding.session_ref
        if self._stopping or ref in self._held:
            return
        mine = self._as(work.provider_id)
        got = await self._db(work.provider_id, lambda db: self._acquire(db, work.session_id))
        if got is None:
            return                                                       # another worker runs it
        self._provider[ref] = work.provider_id
        self._held[ref] = work.session_id
        try:
            await self._control.create_room(binding.room)
            for identity in await self._control.identities(binding.room):
                if identity.startswith("in-"):                           # we hold the lease, so this is what a dead worker left behind (the room has 3 places)
                    await self._control.remove_participant(binding.room, identity)
            stt = self._stt
            if stt is None:
                from medscribe_livekit.runtime.stt_factory import build_stt

                stt = build_stt()                                        # one per agent: what it reports is about this consultation
            sink = SqlTranscriptSink(mine, work.session_id, holder=self.worker_id, run_no=got[0], seq_base=got[1],
                                     extra_reasons=getattr(stt, "report_reasons", lambda: ()), clock=self._clock)
            consent = ConsentConnection(self._factory, provider_id=work.provider_id, session_ref=ref, result=self._ConsentCheck, unavailable=self._Unavailable)
            agent = self._Agent(binding, consent_load=consent, grants_all=self._grants_for(mine, work.session_id, binding.appointment_ref),
                                grant_one=self._grant_one(mine, work.session_id, binding.appointment_ref), sink=sink, stt_port=stt.port, control=self._control,
                                issuer=self._issuer, ws_url=("ws://127.0.0.1:7880" if self._settings.livekit_http_url == "http://127.0.0.1:7880" else self._settings.livekit_ws_url), attribution_mode=self._settings.consultation_attribution_mode,
                                allow_external_stt=stt.external, bridge_options=self._bridge_options)
            self._agents[ref] = agent
            await agent.start()
            await self._db(work.provider_id, lambda db: AgentLeaseRepository(db).set_state(work.session_id, self.worker_id, "running"))
            logger.info("consultation_agent_started")
        except Exception as error:  # noqa: BLE001
            self._failed("consultation_agent_start_failed", error)
            self._retry_at[ref] = asyncio.get_running_loop().time() + RETRY_AFTER_FAILURE_S
            await self._end(ref, finish_s=0.5, state="failed")

    async def _end(self, session_ref: str, *, over: bool = False, finish_s: float = FINISH_S, state: str = "released") -> None:
        """Stop one agent and give its lease back. ``over``: the consultation ended, so the session is closed, its grants end and its room goes. A Backend
        shutdown or restart does none of that: the next agent finds the participants still there."""
        session_id = self._held.get(session_ref)
        agent = self._agents.pop(session_ref, None)
        if agent is not None:
            try:
                await agent.stop(finish_s)
            except Exception as error:  # noqa: BLE001
                self._failed("consultation_agent_stop_failed", error)
        try:
            if session_id is not None:
                def give_back(db: Session) -> None:
                    if over:
                        self._finalize(db, session_id, session_ref)
                    AgentLeaseRepository(db).release(session_id, self.worker_id, self._clock(), state)
                try:
                    await self._db(self._provider[session_ref], give_back)
                except SessionConflict:
                    pass                                                 # changed at the same moment: the next scan reads it again
                except SQLAlchemyError as error:
                    self._failed("consultation_agent_release_failed", error)       # the lease runs out by itself
        finally:
            self._held.pop(session_ref, None)
        if over and agent is not None:
            await self._delete_room(agent.binding.room)
        logger.info("consultation_agent_stopped")

    # ------------------------------------------------------------------ events and health
    def notify_withdrawal(self, session_ref: str) -> None:
        agent = self._agents.get(session_ref)
        if agent is not None:
            agent.notify_withdrawal()

    def notify_grants_revoked(self, session_ref: str, grant_ids: List[str]) -> None:
        agent = self._agents.get(session_ref)
        if agent is not None:
            for gid in grant_ids:
                agent.notify_grant_revoked(gid)

    def health(self) -> dict:
        return {"agents": len(self._agents), "leases": len(self._held), "errors": self.errors, "last_error_type": self.last_error_type,
                "sessions": {ref[:6] + "…": a.health() for ref, a in self._agents.items()}}
