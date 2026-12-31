"""Who a database connection acts for, so the EXISTING row-level security of ``clinical_notes`` (pol_patient_access) can decide.

The policy's functions read six SESSION_CONTEXT keys: actor_kind, provider_id, doctor_id, user_id, membership_id, tenant_id. This module is the only place that sets
them, from an identity the Backend has ALREADY verified for this request. It never asks who the caller is, never turns the policy off and never widens it.

    doctor    all six. ``fn_p32_doctor_authorized`` checks them again in the database: an active membership with the role Doctor, the permission records.read, an active
              doctor and provider, the tenant; ``fn_p32_row_access`` then asks for an ACTIVE CARE RELATIONSHIP with the patient (``v_patient_access``).
    service   the background Clinical Agent, for ONE provider. The functions accept it only from a member of the role ``sec_service_actor``: a database login of its
              own (``CLINICAL_AGENT_DB_USER``), which may touch the call and its transcript and nothing else (``db_permissions.AGENT``).
    door      the Backend's own login on its way to the stored procedures of ``db_doors`` (a patient, or a care relationship). It is NOT a member of that role, so the
              policy shows it no row at all: only the procedures can, and each is bound to the read-only keys set here (for a patient: ``patient_id``, one more key,
              which no existing function reads).

ONE CONNECTION, ONE IDENTITY. The keys are set with @read_only = 1 in one batch that first refuses a connection which already carries an identity. Such a
connection never goes back to the application's shared pool: these engines have none (``NullPool``), the connection is closed with its transaction, and the ODBC
driver's own pool resets it (sp_reset_connection clears the context) before anyone gets it again; the check at the start of the batch catches a driver that would not.
A login that is an administrator of the database is refused: DENY does not bind it."""
from __future__ import annotations

import logging
from collections.abc import Generator
from dataclasses import dataclass, field, replace
from functools import lru_cache, partial
from typing import Any, Callable, Optional
from urllib.parse import quote_plus

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, event, select
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

logger = logging.getLogger("uvicorn.error")
SERVICE_ROLE = "sec_service_actor"
_ACTOR, _APPLIED = "clinical_db_actor", "clinical_db_actor_applied"
_providers = Table("providers", MetaData(), Column("id", Integer, primary_key=True), Column("tenant_key", String(100)), schema="booking_ai")


class DbContextUnavailable(RuntimeError):
    """The connection cannot be given an identity. A fixed message; no value."""


@dataclass(frozen=True)
class DbActor:
    """A VERIFIED identity, always inside ONE provider. Build it with ``doctor``, ``service``, ``patient_door`` or ``care_door``."""

    kind: str
    provider_id: int
    doctor_id: Optional[int] = None
    user_id: Optional[int] = None
    membership_id: Optional[int] = None
    patient_id: Optional[int] = None
    tenant_key: Optional[str] = field(default=None, compare=False)          # looked up from the provider when the caller does not have it

    def __post_init__(self) -> None:
        staff = (self.user_id, self.membership_id)
        needed = {"doctor": (self.doctor_id, *staff), "service": (), "patient_door": (self.patient_id,), "care_door": staff}.get(self.kind)
        if needed is None or any(not isinstance(v, int) or isinstance(v, bool) or v < 1 for v in (self.provider_id, *needed)):
            raise DbContextUnavailable("the identity is not complete")

    def __repr__(self) -> str:
        return f"DbActor({self.kind}, <identifiers hidden>)"

    @classmethod
    def doctor(cls, staff: Any, tenant_key: Optional[str] = None) -> "DbActor":
        """From the verified ``StaffContext`` of this request."""
        return cls("doctor", provider_id=staff.provider_id, doctor_id=staff.doctor_id, user_id=staff.user_id, membership_id=staff.membership_id, tenant_key=tenant_key)

    @classmethod
    def care_door(cls, staff: Any, tenant_key: Optional[str] = None) -> "DbActor":
        return cls("care_door", provider_id=staff.provider_id, doctor_id=staff.doctor_id, user_id=staff.user_id, membership_id=staff.membership_id, tenant_key=tenant_key)

    def keys(self) -> list[tuple[str, Any]]:
        """The session-context keys of this identity, in the database's own names.."""
        out = [("actor_kind", "doctor" if self.kind == "doctor" else "service"), ("provider_id", self.provider_id), ("doctor_id", self.doctor_id), ("user_id", self.user_id),
               ("membership_id", self.membership_id), ("tenant_id", self.tenant_key), ("patient_id", self.patient_id if self.kind == "patient_door" else None)]
        return [(k, v) for k, v in out if v is not None]


def batch_for(actor: DbActor) -> tuple[str, tuple]:
    """One round trip: refuse a used connection and the wrong kind of login, then set every key read-only."""
    member = "ISNULL(IS_MEMBER(N'sec_service_actor'), 0)"
    wrong = f"{member} <> 1" if actor.kind == "service" else f"{member} = 1" if actor.kind.endswith("_door") else "1 = 0"
    keys = actor.keys()
    sql = ("SET NOCOUNT ON; "
           "IF SESSION_CONTEXT(N'actor_kind') IS NOT NULL OR SESSION_CONTEXT(N'provider_id') IS NOT NULL THROW 51060, N'This connection carries an identity already.', 1; "
           "IF IS_SRVROLEMEMBER(N'sysadmin') = 1 OR ISNULL(IS_MEMBER(N'db_owner'), 0) = 1 THROW 51061, N'An administrator login may not serve clinical requests.', 1; "
           f"IF {wrong} THROW 51062, N'This login may not act in this way.', 1; "
           + " ".join("EXEC sys.sp_set_session_context @key = ?, @value = ?, @read_only = 1;" for _ in keys))
    return sql, tuple(x for pair in keys for x in pair)


def _apply(connection: Connection, actor: DbActor) -> None:
    held = connection.info.get(_APPLIED)
    if held == actor:
        return
    if held is not None:
        raise DbContextUnavailable("this connection acts for someone else")
    if connection.dialect.name == "mssql":
        if not isinstance(connection.engine.pool, NullPool):
            raise DbContextUnavailable("a connection of the shared pool may not carry an identity")
        if actor.tenant_key is None:
            actor = replace(actor, tenant_key=connection.execute(select(_providers.c.tenant_key).where(_providers.c.id == actor.provider_id)).scalar())
        if actor.tenant_key is None:
            raise DbContextUnavailable("the provider is not known")
        try:
            connection.exec_driver_sql(*batch_for(actor))
        except DBAPIError as error:
            code = next((c for c in ("51060", "51061", "51062") if c in str(error.orig)), type(error.orig).__name__)
            logger.error("clinical_db_identity_refused kind=%s code=%s", actor.kind, code)       # 51061: an administrator login; 51062: role membership
            raise DbContextUnavailable("the database refused this identity") from None
    connection.info[_APPLIED] = actor                                  # one physical connection, for its whole life


@event.listens_for(Session, "after_begin")
def _after_begin(session: Session, _transaction: Any, connection: Connection) -> None:
    actor = session.info.get(_ACTOR)                                    # sessions of the rest of the Backend have none: nothing happens to them
    if actor is not None:
        _apply(connection, actor)


def bind(session: Session, actor: DbActor) -> None:
    """From here on this session acts for ``actor``: the transaction that is open, and every later one."""
    session.info[_ACTOR] = actor
    if session.in_transaction():
        try:
            _apply(session.connection(), actor)
        except BaseException:
            session.info.pop(_ACTOR, None)
            raise


def acting_as(factory: Callable[[], Session], actor: DbActor) -> Callable[[], Session]:
    """A session factory whose sessions act for ``actor`` from their first statement."""
    return partial(_open, factory, actor)


def _open(factory: Callable[[], Session], actor: DbActor) -> Session:
    session = factory()
    session.info[_ACTOR] = actor
    return session


def beside(session: Session, actor: DbActor) -> Session:
    """A second session on the same engine (the same login), for another identity than ``session`` has or will have."""
    return _open(sessionmaker(bind=session.get_bind(), autoflush=False, expire_on_commit=False), actor)


# ------------------------------------------------------------------------------------------------ the engines
class AgentLogin(BaseSettings):
    """The Clinical Agent's own database login (never the Backend's). From the environment or the Backend's .env; never logged."""

    clinical_agent_db_user: str = ""
    clinical_agent_db_password: SecretStr = SecretStr("")
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore")


def _engine(url: str) -> sessionmaker:
    from app.db.slow_reads import watch

    engine = create_engine(url, poolclass=NullPool, future=True)
    watch(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@lru_cache(maxsize=1)
def _sessions() -> sessionmaker:
    from app.core.config import get_settings

    return _engine(get_settings().database_url)                         # the same login and rights as the rest of the Backend


def agent_url(settings: Any, login: AgentLogin) -> str:
    if not login.clinical_agent_db_user or not login.clinical_agent_db_password.get_secret_value():
        raise DbContextUnavailable("CLINICAL_AGENT_DB_USER and CLINICAL_AGENT_DB_PASSWORD are not set")
    if not settings.db_trusted_connection and login.clinical_agent_db_user.casefold() == (settings.db_user or "").casefold():
        raise DbContextUnavailable("the Clinical Agent needs a database login of its own, not the Backend's")
    brace = lambda v: "{" + v.replace("}", "}}") + "}"  # noqa: E731
    parts = (f"DRIVER={{{settings.db_driver}}}", f"SERVER={settings.db_server}", f"DATABASE={settings.db_name}", f"UID={brace(login.clinical_agent_db_user)}",
             f"PWD={brace(login.clinical_agent_db_password.get_secret_value())}", f"Encrypt={'yes' if settings.db_encrypt else 'no'}",
             f"TrustServerCertificate={'yes' if settings.db_trust_server_certificate else 'no'}")
    return "mssql+pyodbc:///?odbc_connect=" + quote_plus(";".join(parts))


@lru_cache(maxsize=1)
def _agent_sessions() -> sessionmaker:
    from app.core.config import get_settings

    return _engine(agent_url(get_settings(), AgentLogin()))


def ClinicalSession() -> Session:
    return _sessions()()


def AgentSession() -> Session:
    return _agent_sessions()()


def get_clinical_db() -> Generator[Session, None, None]:
    session = ClinicalSession()
    try:
        yield session
    finally:
        session.close()
