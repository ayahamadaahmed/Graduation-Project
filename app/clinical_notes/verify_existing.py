"""What a signed-in doctor may see of the clinical records that exist already. READ ONLY: counts, codes, yes/no and the row number of a note; no name, no text, no patient.

    $env:MEDMIND_STAFF_TOKEN = "<the access token of the doctor's own sign-in>"
    python -m app.clinical_notes.verify_existing

Row-level security hides these tables from everyone without an identity, administrators included, so a plain query shows nothing although the rows are there. This
asks as the doctor the token was issued to (checked against the live membership), through the same connection rules as the application, and compares with the row
counts of the database's own metadata. A doctor WITHOUT an active care relationship sees nothing, and that is correct: the integration opens none for existing
records. The four existing notes become visible to a doctor only after a Provider Admin approves him (or in the restored test copy, where the tests do it)."""
from __future__ import annotations

import os
import sys
from typing import Callable, Optional

from sqlalchemy import Boolean, Column, Integer, MetaData, Table, column, func, select, table, text
from sqlalchemy.orm import Session

from app.clinical_notes.db_context import DbActor, DbContextUnavailable, acting_as
from app.clinical_notes.note_digests import VERIFIED, examine_all, is_verified
from app.clinical_notes.note_store import clinical_notes

TABLES = ("consultation_sessions", "consultation_consents", "consultation_join_grants", "consultation_transcript_lines", "consultation_transcript_edits",
          "consultation_transcript_status", "clinical_notes", "care_plan", "follow_up_item", "referral")
_members = Table("staff_permissions", MetaData(), Column("id", Integer, primary_key=True), Column("user_id", Integer), Column("provider_id", Integer),
                 Column("doctor_id", Integer), Column("is_active", Boolean), schema="accounts")
_METADATA = text("SELECT t.name, SUM(p.rows) FROM sys.partitions p JOIN sys.tables t ON t.object_id = p.object_id WHERE t.schema_id = SCHEMA_ID(N'clinical_notes') "
                 "AND p.index_id IN (0, 1) GROUP BY t.name")


def doctor_of_token(db: Session, token: str) -> DbActor:
    from app.security.tokens import decode_access_token

    claims, m = decode_access_token(token), _members.c
    row = db.execute(select(m.doctor_id).where(m.id == claims.membership_id, m.user_id == claims.user_id, m.provider_id == claims.provider_id,
                                               m.is_active == True)).first()  # noqa: E712
    if row is None or row.doctor_id is None:
        raise DbContextUnavailable("the token does not belong to an active doctor")
    return DbActor("doctor", provider_id=claims.provider_id, doctor_id=row.doctor_id, user_id=claims.user_id, membership_id=claims.membership_id)


def _count(db: Session, name: str) -> int:
    return int(db.execute(select(func.count()).select_from(table(name, schema="clinical_notes"))).scalar_one())


def run(factory: Callable[[], Session], token: str, say: Callable[[str], None] = print) -> bool:
    with factory() as db:
        actor = doctor_of_token(db, token)
        live = db.get_bind().dialect.name == "mssql"
        total: Optional[dict] = {n: int(r) for n, r in db.execute(_METADATA)} if live else None
        hidden = {n: _count(db, n) for n in TABLES} if live else None       # this connection has no identity: every number must be 0
    good = True
    say("table | rows in the metadata | seen without an identity | seen by this doctor | of another provider")
    with acting_as(factory, actor)() as db:
        for n in TABLES:
            seen = _count(db, n)
            t = table(n, column("provider_id"), schema="clinical_notes")
            foreign = "-" if n in ("consultation_transcript_lines", "consultation_transcript_edits", "consultation_transcript_status") else int(
                db.execute(select(func.count()).select_from(t).where(t.c.provider_id != actor.provider_id)).scalar_one())
            say(f"{n} | {'?' if total is None else total.get(n, 0)} | {'?' if hidden is None else hidden[n]} | {seen} | {foreign}")
            good = good and not (hidden and hidden[n]) and foreign in ("-", 0)
        c, whole, readable, states = clinical_notes.c, 0, 0, {}
        rows = db.execute(select(c.id, c.note_id, c.tenant_id, c.provider_id, c.doctor_id, c.patient_id, c.status, c.last_actor_kind, c.record_json, c.record_sha256, c.content_sha256)).all()
        findings = examine_all([r._mapping for r in rows])
        for r in rows:
            states[(r.status, r.last_actor_kind)] = states.get((r.status, r.last_actor_kind), 0) + 1
            whole += is_verified(r.record_json, r.record_sha256)
            readable += _readable(r.record_json)
    say(f"notes seen: {len(rows)}; content equals its stored digest: {whole}; can be displayed by this version: {readable}")
    for (status, actor_kind), n in sorted(states.items()):
        say(f"  {status}, last changed by {actor_kind}: {n}")
    for f in findings:                                                 # why a digest differs. Such a note is listed, and its content is never shown as verified
        if f.verdict != VERIFIED:
            say(f"  {f}")
    say("isolation OK" if good else "ISOLATION PROBLEM: a row was visible that must not be. Stop and report this.")
    return good


def _readable(record_json: str) -> bool:
    from app.clinical_notes.note_store import record_from_json

    try:
        return record_from_json(record_json) is not None
    except Exception:  # noqa: BLE001 - yes or no only: the message could carry text of the note
        return False


def main() -> int:
    from app.clinical_notes.db_context import ClinicalSession
    from app.clinical_notes.runtime_paths import ensure_clinical_notes_on_path
    from app.security.tokens import TokenError

    ensure_clinical_notes_on_path()
    token = os.environ.get("MEDMIND_STAFF_TOKEN", "").strip()
    if not token:
        print("Set MEDMIND_STAFF_TOKEN to the access token of the doctor's own sign-in (in this window only).")
        return 2
    try:
        return 0 if run(ClinicalSession, token) else 1
    except TokenError:
        print("The token is not valid or has expired: sign in again.")
    except DbContextUnavailable as error:
        print(f"Not possible: {error}.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
