"""The catalog in Redis (Component 12): who and what exists, read once from SQL Server and used again for a few minutes.

  what       only the reads listed in tool_catalog.CACHEABLE_TOOLS: places, branches, services, and which doctor does what. Never a free time, an
             appointment, a patient or a code: those tools are not in the list, and a call with a credential is never looked up here.
  whose      each executor has one scope: a provider's own tenant, or the public catalog. The scope is part of the key, the key is a keyed hash, and
             the stored value is sealed to that key, so nothing of one tenant can be read for another, even if a value is copied inside Redis.
  how long   CATALOG_CACHE_TTL_SECONDS (300; 30 to 3600), an empty answer 30 seconds. A change of the catalog is seen after that at the latest.
  the truth  is SQL Server: times are always read live, and a booking checks doctor, branch, service and time again in its own transaction.
  without    Redis (or with a value that cannot be read) every read goes to the MCP server as before; a Redis that failed is left alone for 30 seconds.

GLOBAL_CATALOG_CACHE=off turns it off. It is only used with STATE_BACKEND=redis. Several equal reads at the same moment are one read.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import time
from typing import Any, Awaitable, Callable

logger = logging.getLogger("uvicorn.error")

PUBLIC = "public"
_VERSION, _KIND = 1, "catalog"
_EMPTY_SECONDS, _PAUSE_SECONDS, _MAX_BYTES = 30, 30.0, 512_000


def _ttl() -> int:
    try:
        return min(3600, max(30, int(os.getenv("CATALOG_CACHE_TTL_SECONDS") or 300)))
    except ValueError:
        return 300


class CatalogCache:
    def __init__(self, records: Any, *, scope: str, ttl: int | None = None, clock: Callable[[], float] = time.monotonic) -> None:
        if not scope:
            raise ValueError("a cache needs its scope")
        self.records, self.scope, self.ttl, self._clock = records, scope, ttl or _ttl(), clock
        self._running: dict[str, asyncio.Future] = {}
        self._paused_until = 0.0
        self.stats = {"hits": 0, "misses": 0, "shared": 0, "unavailable": 0}

    def name_of(self, tool: str, arguments: dict[str, Any]) -> str:
        said = {k: v for k, v in arguments.items() if v is not None}
        return json.dumps([_VERSION, self.scope, tool, said], sort_keys=True, ensure_ascii=False, default=str)

    async def read(self, tool: str, arguments: dict[str, Any], load: Callable[[], Awaitable[Any]]) -> Any:
        name = self.name_of(tool, arguments)
        stored = await self._stored(name)
        if stored is not None:
            self.stats["hits"] += 1
            return stored
        running = self._running.get(name)
        if running is not None:
            try:
                text = await asyncio.shield(running)
            except Exception:  # noqa: BLE001 - the other caller has its own error; this one reads for itself
                text = None
            if text is not None:
                self.stats["shared"] += 1
                return json.loads(text)
            return await load()
        mine = self._running[name] = asyncio.get_running_loop().create_future()
        text = None
        try:
            answer = await load()
            text = self._text(answer)
        finally:                                                     # never an error for the others: they read for themselves
            self._running.pop(name, None)
            mine.set_result(text)
        self.stats["misses"] += 1
        if text is not None:
            await self._store(name, text, empty=not answer)
        return answer

    @staticmethod
    def _text(answer: Any) -> str | None:
        """What may be kept: a list or an object of plain values. A text is how a tool reports a refusal, so it is never kept."""
        if not isinstance(answer, (list, dict)):
            return None
        try:
            text = json.dumps(answer, ensure_ascii=False)
        except (TypeError, ValueError):
            return None
        return text if len(text) <= _MAX_BYTES and json.loads(text) == answer else None

    async def _stored(self, name: str) -> Any:
        if self._clock() < self._paused_until:
            return None
        try:
            text = await self.records.get(_KIND, name)
            return None if text is None else json.loads(text)
        except Exception as exc:  # noqa: BLE001 - the catalog is then read as before
            self._pause(exc)
            return None

    async def _store(self, name: str, text: str, *, empty: bool) -> None:
        if self._clock() < self._paused_until:
            return
        seconds = _EMPTY_SECONDS if empty else int(self.ttl * random.uniform(0.9, 1.0))          # not all at the same second
        try:
            await self.records.put(_KIND, name, text, seconds)
        except Exception as exc:  # noqa: BLE001
            self._pause(exc)

    def _pause(self, exc: Exception) -> None:
        self.stats["unavailable"] += 1
        self._paused_until = self._clock() + _PAUSE_SECONDS
        logger.warning("catalog_cache_unavailable error_type=%s", type(exc).__name__)


def build_catalog_cache(scope: str) -> CatalogCache | None:
    """The cache of one executor, or None (switched off, or the conversations are not in Redis)."""
    if (os.getenv("GLOBAL_CATALOG_CACHE") or "on").strip().lower() in ("off", "0", "false", "no"):
        return None
    from medmind.state.records import build_records
    from medmind.state.store import StateSettings

    settings = StateSettings.from_env()
    return CatalogCache(build_records(settings), scope=scope) if settings.backend == "redis" else None
