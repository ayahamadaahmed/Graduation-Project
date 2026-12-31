"""Why a database statement was slow, written down when it happens: how long, on which tables, and what SQL Server itself says the connection waited for.

One warning for each statement over DB_SLOW_MS (1500; 0 turns it off): the names of its tables, never its text or a value. When its connection goes back to
the pool, the waits SQL Server counted for it (sys.dm_exec_session_wait_stats of that very connection, which a login may always read) are added:

  RESOURCE_SEMAPHORE_QUERY_COMPILE, SLEEP_BPOOL_STEAL, MEMORY_ALLOCATION_EXT   it prepared the statement again while memory was short
  LCK_M_SCH_M                                                                  it refreshed statistics first, or waited for another copy that did
  LCK_M_*                                                                      another transaction held the rows
  PAGEIOLATCH_*                                                                it read from the disk
"""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Any

from sqlalchemy import event

logger = logging.getLogger("uvicorn.error")

_TABLE = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+\[?(\w+)\]?\.\[?(\w+)\]?", re.IGNORECASE)
_WAITS = ("SELECT TOP 5 wait_type, wait_time_ms FROM sys.dm_exec_session_wait_stats WHERE session_id = @@SPID AND wait_time_ms > 0 "
          "AND wait_type NOT IN ('ASYNC_NETWORK_IO', 'MEMORY_ALLOCATION_EXT_IDLE') ORDER BY wait_time_ms DESC")


def limit_ms() -> float:
    try:
        return max(float(os.getenv("DB_SLOW_MS") or 1500), 0.0)
    except ValueError:
        return 1500.0


def tables_of(statement: str) -> str:
    return ",".join(dict.fromkeys(f"{schema}.{name}".lower() for schema, name in _TABLE.findall(statement)[:8])) or "-"


def watch(engine: Any, *, clock: Any = time.perf_counter, limit: Any = limit_ms) -> None:
    @event.listens_for(engine, "before_cursor_execute")
    def started(connection, _cursor, _statement, _parameters, _context, _many):
        connection.info["statement_started"] = clock()

    @event.listens_for(engine, "after_cursor_execute")
    def ended(connection, _cursor, statement, _parameters, _context, _many):
        began, most = connection.info.pop("statement_started", None), limit()
        if began is None or not most or (took := (clock() - began) * 1000) < most:
            return
        connection.info["slow_tables"] = tables_of(statement)
        logger.warning("db_slow_statement tables=%s ms=%d connections_out=%s", connection.info["slow_tables"], took, _out(engine))

    @event.listens_for(engine, "checkin")
    def returned(dbapi_connection, record):
        tables = record.info.pop("slow_tables", None)
        if tables is None or dbapi_connection is None or engine.dialect.name != "mssql":
            return
        try:
            cursor = dbapi_connection.cursor()
            try:
                waits = " ".join(f"{kind}:{ms}" for kind, ms in cursor.execute(_WAITS).fetchall())
            finally:
                cursor.close()
            logger.warning("db_slow_waits tables=%s waits_ms=%s", tables, waits or "-")
        except Exception as exc:  # noqa: BLE001 - evidence only: the connection's own work is finished
            logger.info("db_slow_waits_unread error_type=%s", type(exc).__name__)


def _out(engine: Any) -> str:
    try:
        return f"{engine.pool.checkedout()}/{engine.pool.size()}"
    except Exception:  # noqa: BLE001 - a pool of another kind
        return "-"
