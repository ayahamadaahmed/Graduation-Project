"""Which database identity does the application REALLY use, and what may it do? READ ONLY; prints names of logins, roles and tables, no data.

    python -m app.clinical_notes.verify_permissions

It connects exactly as the Backend does (its .env and environment), and as the Clinical Agent does (CLINICAL_AGENT_DB_USER / _PASSWORD), and asks the server as each of them.
Impersonating a user from an administrator's window is not the same: an orphaned user cannot be impersonated, and a Backend with a trusted connection is somebody else
altogether. Run it before cn2_2b (it names the user for ApiUser) and again after it (everything must be OK). Exit code 0 only when everything is."""
from __future__ import annotations

import sys
from typing import Any, Callable, Iterable

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.clinical_notes import db_permissions as rights

WHO = text("SELECT SUSER_SNAME() AS login_name, USER_NAME() AS user_name, DB_NAME() AS db, ISNULL(IS_SRVROLEMEMBER(N'sysadmin'), 0) AS sysadmin, ISNULL(IS_MEMBER(N'db_owner'), 0) AS owner_, "
           "ISNULL(IS_MEMBER(N'sec_service_actor'), 0) AS service")
ROLES = text("SELECT name FROM sys.database_principals WHERE type = 'R' AND IS_MEMBER(name) = 1 AND name <> N'public' ORDER BY name")
MAY = text("SELECT HAS_PERMS_BY_NAME(:o, N'OBJECT', :p)")
MAY_COLUMN = text("SELECT HAS_PERMS_BY_NAME(:o, N'OBJECT', :p, :c, N'COLUMN')")
# metadata shows a login only the objects it has some right on
REACHABLE = text("SELECT SCHEMA_NAME(o.schema_id) + N'.' + o.name AS o, p.p FROM sys.objects o CROSS JOIN (VALUES (N'SELECT'), (N'INSERT'), (N'UPDATE'), (N'DELETE')) p(p) "
                 "WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0 AND HAS_PERMS_BY_NAME(QUOTENAME(SCHEMA_NAME(o.schema_id)) + N'.' + QUOTENAME(o.name), N'OBJECT', p.p) = 1")


def missing(ask: Callable[..., Any], wanted: dict) -> list[str]:
    out = []
    for obj, permissions in wanted.items():
        for permission, columns in permissions.items():
            if columns is None:
                if ask(obj, permission) != 1:
                    out.append(f"{permission} ON {obj}")
            else:
                lost = [c for c in columns if ask(obj, permission, c) != 1]
                if lost:
                    out.append(f"{permission} ({', '.join(lost)}) ON {obj}")
    return out


def findings(ask: Callable[..., Any], me: Any, reachable: Iterable[tuple[str, str]], *, agent: bool) -> list[tuple[bool, str]]:
    """(fine, sentence) for each question. ``ask(object, permission[, column])`` answers 1, 0 or None (no such object)."""
    out = [(not me.sysadmin and not me.owner_, "is not an administrator (DENY and permissions do not bind one)"),
           (bool(me.service) == agent, "is a member of sec_service_actor" if agent else "is NOT a member of sec_service_actor")]
    wanted = rights.AGENT if agent else {**rights.API, **rights.API_EXPECTED}
    lost = missing(ask, wanted)
    out.append((not lost, "has every right the feature needs" + (": MISSING " + "; ".join(lost) if lost else "")))
    never = rights.FORBIDDEN_AGENT if agent else rights.FORBIDDEN
    held = [f"{p} ON {o}" for o, ps in never.items() for p in ps if ask(o, p) == 1]
    out.append((not held, "has none of the rights it must not have" + (": HAS " + "; ".join(held) if held else "")))
    if agent:
        known = {(o, p) for m in (rights.AGENT, rights.VISIT_AGENT) for o, ps in m.items() for p in ps}
        more = sorted(f"{p} ON {o}" for o, p in reachable if (o, p) not in known)
        out.append((not more, "can reach no other table" + (": CAN " + "; ".join(more[:20]) if more else "")))
    return out


def check(factory: Callable[[], Session], *, agent: bool, say: Callable[[str], None] = print) -> bool:
    with factory() as db:
        me = db.execute(WHO).one()
        say(f"{'Clinical Agent' if agent else 'Backend'}: login [{me.login_name}], database user [{me.user_name}], database [{me.db}]")
        say("  roles: " + (", ".join(db.execute(ROLES).scalars()) or "none"))

        def ask(obj: str, permission: str, column: str | None = None) -> Any:
            return db.execute(MAY, {"o": obj, "p": permission}).scalar() if column is None else db.execute(MAY_COLUMN, {"o": obj, "p": permission, "c": column}).scalar()
        result = findings(ask, me, [tuple(r) for r in db.execute(REACHABLE)], agent=agent)
        visits = missing(ask, rights.VISIT_AGENT if agent else rights.VISIT_API)
    for fine, sentence in result:
        say(f"  {'OK ' if fine else 'NOT'}  {sentence}")
    say("  --   may record the telehealth visit (cn2_2c, optional): " + ("no" if visits else "yes"))
    return all(fine for fine, _s in result)


def main() -> int:
    from app.clinical_notes.db_context import AgentSession, ClinicalSession, DbContextUnavailable

    good = True
    for factory, agent in ((ClinicalSession, False), (AgentSession, True)):
        try:
            good = check(factory, agent=agent) and good
        except DbContextUnavailable as error:
            good = False
            print(f"{'Clinical Agent' if agent else 'Backend'}: not configured ({error}).")
        except SQLAlchemyError as error:
            good = False
            print(f"{'Clinical Agent' if agent else 'Backend'}: could not connect or ask ({type(getattr(error, 'orig', error)).__name__}).")
    print("everything OK" if good else "NOT READY: keep the consultation flags off")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
