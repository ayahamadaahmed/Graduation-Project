"""Who may enter the LiveKit room of a persisted consultation, and with what. (MedMind integration, 2026-12-07.)

It adds NO authentication and NO new consent rule. It reuses, unchanged, the H4b proofs:
  * the DOCTOR is proven by ``ConsultationSessionService.resolve`` (verified staff, doctor role, the generate permission, provider, patient,
    appointment, branch grant);
  * the PATIENT is proven by ``ConsultationSessionService.patient_session`` (verified phone credential carrying ``join_consultation``, the session's
    provider, the keyed phone hash equal to the appointment's own phone), or a signed-in patient account that IS the session's patient. Nobody joins
    for someone else.
Then, on top of that proof only: the session must be OPEN, the appointment still a confirmed ONLINE one, and now inside the appointment window (15 minutes
before the start to 30 after the end, branch time zone). A live grant of that person is reused; otherwise one is issued (one live grant per person per
session). The room token carries only the opaque grant id as identity, may publish the microphone only, and expires with the grant.

JOINING THE ROOM AUTHORIZES NOTHING ELSE: audio is captured only after both consents (see the agent's gate).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from app.clinical_notes.consultation_sessions import BoundConsultation, ConsultationSessionService, SessionStateRefused
from app.clinical_notes.consultation_store import ConsultationSessionRecord, ConsultationSessionRepository
from app.clinical_notes.join_grants import MAX_GRANT_LIFETIME, GrantRecord, JoinGrantRefused, JoinGrantRepository, new_grant_id
from app.security.patient_account import PatientAccount

ROOM_PREFIX = "mm-"


@dataclass(frozen=True)
class RoomJoin:
    role: str
    room: str = field(repr=False)
    ws_url: str = field(repr=False)
    token: str = field(repr=False)
    expires_at: datetime = field(default=None)  # type: ignore[assignment]

    def __repr__(self) -> str:
        return f"RoomJoin(role={self.role!r}, <token hidden>)"


def room_name(session_ref: str) -> str:
    return ROOM_PREFIX + session_ref


class RoomAccessService:
    def __init__(self, db: Session, *, sessions: ConsultationSessionService, issue_token: Callable[[GrantRecord, str, datetime], str], ws_url: str,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._db, self._sessions, self._issue, self._ws, self._clock = db, sessions, issue_token, ws_url, clock
        self._grants = JoinGrantRepository(db)
        self._repo = ConsultationSessionRepository(db)

    def _check_open_window(self, record: ConsultationSessionRecord, now: datetime) -> datetime:
        if not record.is_open:
            raise SessionStateRefused("SESSION_NOT_OPEN")
        if not self._repo.appointment_recordable(record):
            raise SessionStateRefused("APPOINTMENT_NOT_ONLINE_CONFIRMED")
        try:
            opens, closes = self._grants.appointment_window(provider_id=record.provider_id, appointment_id=record.appointment_id)
        except JoinGrantRefused as refused:
            raise SessionStateRefused(refused.code) from None
        if not (opens <= now < closes):
            raise SessionStateRefused("OUTSIDE_WINDOW")
        return closes

    def _answer(self, record: ConsultationSessionRecord, grant: GrantRecord, *, medmind_ref: str, now: datetime) -> RoomJoin:
        if grant.medmind_ref != medmind_ref:
            raise SessionStateRefused("GRANT_HOLDER_CHANGED")          # a live grant of another person: never reused
        token = self._issue(grant, room_name(record.session_ref), now)
        return RoomJoin(grant.role, room_name(record.session_ref), self._ws, token, grant.expires_at)

    def doctor_join(self, bound: BoundConsultation) -> RoomJoin:
        """``bound`` is what ``ConsultationSessionService.resolve`` proved for THIS request's verified doctor."""
        record, now, ref = bound.session, self._clock(), str(bound.session.doctor_id)
        closes = self._check_open_window(record, now)
        try:
            grant = self._grants.live_for(consultation_session_id=record.id, role="doctor", now=now)
            if grant is None:
                grant = self._grants.issue(consultation_session_id=record.id, provider_id=record.provider_id, role="doctor", medmind_ref=ref,
                                           assurance="staff_session", now=now, expires_at=closes)
            self._db.commit()
        except JoinGrantRefused as refused:
            self._db.rollback()
            raise SessionStateRefused(refused.code) from None
        except BaseException:
            self._db.rollback()
            raise
        return self._answer(record, grant, medmind_ref=ref, now=now)

    def patient_join(self, patient: Any, *, consultation_id: Any) -> RoomJoin:
        door, record = self._sessions.patient_access(patient, consultation_id=consultation_id)
        now = self._clock()
        closes = self._check_open_window(record, now)
        row = door.grant(record.id, grant_id=new_grant_id(), assurance="patient_account_session" if isinstance(patient, PatientAccount) else "patient_phone_session",
                         now=now, expires_at=min(closes, now + MAX_GRANT_LIFETIME))
        return self._answer(record, self._grants._record(row), medmind_ref=str(record.patient_id), now=now)

    def revoke_all(self, consultation_session_id: Any) -> int:
        """The consultation ended or stopped being a confirmed online one: every grant ends now (the agent removes the participants)."""
        try:
            n = self._grants.revoke_all(consultation_session_id=consultation_session_id, now=self._clock())
            self._db.commit()
            return n
        except BaseException:
            self._db.rollback()
            raise
