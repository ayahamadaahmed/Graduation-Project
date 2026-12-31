"""The two narrow ways into the clinical tables for callers the row-level security has no identity for. Each is a set of stored procedures (cn2_2) that run as a
user nobody can log in as, and that obey only the read-only session context of the connection:

  PatientDoor   ONE verified patient at ONE provider: his own consultations, their consent history, his own consent or withdrawal, his own room grant. No transcript,
                no note, nobody else. The Backend's login sees no clinical row on such a connection; the procedures filter by the context's ``patient_id``.
  CareDoor      the care relationship between a doctor and a patient. ``open``: for the doctor's own CONFIRMED ONLINE appointment, and only when it would not show him
                records that exist already; otherwise the answer is ``approval_required`` and a Provider Admin decides (``approve``). ``end``: the doctor himself or a
                Provider Admin. Every decision is one row in accounts.account_audit_logs, written in the same transaction."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Callable, Optional

from sqlalchemy.orm import Session

from app.clinical_notes.db_context import DbActor, beside

EMULATED: dict[str, Callable] = {}            # tests on SQLite only: SQLite has no stored procedures. Empty in the application
CARE_DAYS = 30                                # how long a doctor keeps access after the appointment, unless it is renewed or ended (the procedure allows 90 at most)


def call(session: Session, procedure: str, **params: Any) -> list[Any]:
    """Run one procedure of schema clinical_notes and return its rows. The names are fixed in this module; the values are parameters."""
    connection = session.connection()
    if connection.dialect.name != "mssql":
        return EMULATED[procedure](connection, **params)
    values = tuple(v.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f +00:00") if isinstance(v, datetime) else v for v in params.values())      # pyodbc drops an offset
    sql = f"SET NOCOUNT ON; EXEC clinical_notes.{procedure} " + ", ".join(f"@{name} = ?" for name in params)
    result = connection.exec_driver_sql(sql, values)
    return [SimpleNamespace(**row) for row in result.mappings()] if result.returns_rows else []


class _Door:
    def __init__(self, db: Session, actor: DbActor) -> None:
        self._db, self._actor = db, actor

    def _run(self, procedure: str, **params: Any) -> list[Any]:
        """One call, one connection, one transaction."""
        session = beside(self._db, self._actor)
        try:
            rows = call(session, procedure, **params)
            session.commit()
            return rows
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()


class PatientDoor(_Door):
    def __init__(self, db: Session, *, provider_id: int, patient_id: int) -> None:
        super().__init__(db, DbActor("patient_door", provider_id=provider_id, patient_id=patient_id))

    def sessions(self, consultation_session_id: Optional[int] = None) -> list[Any]:
        """The patient's open consultations here, or the one named (whatever its state), if it is his."""
        return self._run("consultation_patient_sessions", consultation_session_id=consultation_session_id)

    def consents(self, consultation_session_id: int) -> list[Any]:
        return self._run("consultation_patient_consents", consultation_session_id=consultation_session_id)

    def add_consent(self, consultation_session_id: int, *, action: str, text_version: Optional[str], method: str, consent_id: Any, now: datetime) -> Optional[Any]:
        """The new row; None when there was nothing active to withdraw. A consent that is active already answers with itself."""
        rows = self._run("consultation_patient_consent_add", consultation_session_id=consultation_session_id, action=action, text_version=text_version, method=method,
                         consent_id=str(consent_id), now=now)
        return rows[0] if rows else None

    def grant(self, consultation_session_id: int, *, grant_id: str, assurance: str, now: datetime, expires_at: datetime) -> Any:
        """The patient's live room grant: the one he has, or a new one."""
        return self._run("consultation_patient_grant", consultation_session_id=consultation_session_id, grant_id=grant_id, assurance=assurance, now=now,
                         expires_at=expires_at)[0]


class CareDoor(_Door):
    """``staff`` is the verified StaffContext of this request; what it may do is decided again in the database."""

    def __init__(self, db: Session, staff: Any) -> None:
        super().__init__(db, DbActor.care_door(staff))

    def open(self, appointment_id: int) -> str:
        """active | opened | approval_required | refused"""
        return self._run("consultation_care_open", appointment_id=appointment_id, days=CARE_DAYS)[0].outcome

    def approve(self, appointment_id: int) -> str:
        """opened | active | refused"""
        return self._run("consultation_care_approve", appointment_id=appointment_id, days=CARE_DAYS)[0].outcome

    def end(self, *, doctor_id: int, patient_id: int) -> str:
        """ended | none | refused"""
        return self._run("consultation_care_end", doctor_id=doctor_id, patient_id=patient_id)[0].outcome
