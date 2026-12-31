"""The database connection of ONE consultation's consent check, kept open between the checks. (2026-12-30)

The agent asks every 100 ms whether both people still consent, and an answer counts for 250 ms from when its read STARTED (``CachedConsentSource``). The clinical
engines have no pool (``db_context``: a connection carries one identity and never goes back to a shared pool), so every check opened a connection of its own. On
Windows the ODBC driver manager hides that cost; in a Linux container it was half a second, and every answer was too old when it arrived.

Only the connection is kept. The rule (``SqlConsentSource``), its queries, the login, the row-level security and the 250 ms are what they were.

  * ONE CONSULTATION, ONE PROVIDER, ONE THREAD. The connection belongs to the thread that made it: any other thread is refused, and only that thread closes it.
    It is never given to another consultation, provider or part of the Backend, and there is no pool.
  * A NEW TRANSACTION FOR EVERY CHECK, rolled back at its end: a check that starts after a withdrawal was committed sees it.
  * THE IDENTITY is the verified service actor, set once and read-only by ``db_context``. SQL Server is asked before every check whether the connection still
    carries it: a driver may reconnect by itself, and that connection would carry none.
  * ANY DOUBT CLOSES IT. An error, a lost identity or a check that takes longer than ``CHECK_TIMEOUT_S`` throws the connection away and answers "unavailable",
    never "active". The next check opens a new one.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional

from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, sessionmaker

from app.clinical_notes.consultation_sessions import SqlConsentSource
from app.clinical_notes.db_context import DbActor, DbContextUnavailable, acting_as

logger = logging.getLogger("uvicorn.error")
CHECK_TIMEOUT_S = 2                # a statement on a dead network ends here, not never. Far above a normal check (milliseconds), below the gate's own limit (5 s)


def carries(connection: Connection, actor: DbActor) -> bool:
    """Does the SERVER still know this connection as ``actor``? (SQLite, in the tests, has no session context.)"""
    if connection.dialect.name != "mssql":
        return True
    held = connection.exec_driver_sql("SELECT CAST(SESSION_CONTEXT(N'actor_kind') AS nvarchar(40)), CAST(SESSION_CONTEXT(N'provider_id') AS int)").one()
    keys = dict(actor.keys())
    return tuple(held) == (keys["actor_kind"], keys["provider_id"])


class ConsentConnection:
    """``load`` of ``CachedConsentSource`` for one consultation. Nothing is opened before the first check."""

    def __init__(self, session_factory: Callable[[], Session], *, provider_id: int, session_ref: str, result: Callable[..., Any], unavailable: type[Exception]) -> None:
        self._factory, self._ref, self._result, self._unavailable = session_factory, session_ref, result, unavailable
        self._actor = DbActor("service", provider_id=provider_id)
        self._owner: Optional[threading.Thread] = None
        self._connection: Optional[Connection] = None
        self._closed = False
        self._failing = False

    def __call__(self, session_ref: str) -> Any:
        if session_ref != self._ref or not self._mine():
            raise self._unavailable()                                      # another consultation or another thread: never this connection
        try:
            if self._closed:
                raise DbContextUnavailable("the consent connection is closed")
            if self._connection is None:
                self._open()
            state = SqlConsentSource(self._session, unavailable=self._unavailable).check(session_ref)
        except Exception as error:  # noqa: BLE001 - whatever it was, this connection is not trusted again
            self._drop(error)
            raise self._unavailable() from None
        self._failing = False
        return self._result(state.active, state.granted_at_ms, state.withdrawn_at_ms)

    def close(self) -> None:
        """No check after this. The owner's call closes the connection; from another thread it is only marked, and its owner closes it."""
        self._closed = True
        if self._owner is threading.current_thread() and self._connection is not None:
            connection, self._connection = self._connection, None
            connection.close()

    # ------------------------------------------------------------------ the owner's thread only
    def _mine(self) -> bool:
        if self._owner is None:
            self._owner = threading.current_thread()
        return self._owner is threading.current_thread()

    def _open(self) -> None:
        began, probe = time.perf_counter(), self._factory()
        try:
            engine = probe.get_bind()
        finally:
            probe.close()
        self._connection = connection = engine.connect()                   # from here on ``_drop`` closes it, whatever happens
        raw = connection.connection.dbapi_connection
        if hasattr(raw, "timeout"):                                        # pyodbc
            raw.timeout = CHECK_TIMEOUT_S
        db = self._session()                                               # the identity, in a transaction of its own
        db.commit()
        db.close()
        logger.info("consultation_consent_connection_opened ms=%d", (time.perf_counter() - began) * 1000)

    def _session(self) -> Session:
        """A new session, so a new transaction, on the kept connection. Closing it ends the transaction and leaves the connection open."""
        db = acting_as(sessionmaker(bind=self._connection, autoflush=False, autocommit=False, expire_on_commit=False), self._actor)()
        try:
            if not carries(db.connection(), self._actor):
                raise DbContextUnavailable("the connection lost its identity")
            return db
        except BaseException:
            db.close()
            raise

    def _drop(self, error: Exception) -> None:
        connection, self._connection = self._connection, None
        if not self._failing and not self._closed:                         # once, not ten times a second; the class only, never a message
            logger.warning("consultation_consent_connection_lost type=%s", type(error.__context__ or error).__name__)
        self._failing = True
        if connection is not None:
            try:
                connection.invalidate()
                connection.close()
            except Exception:  # noqa: BLE001 - it was broken already
                pass
