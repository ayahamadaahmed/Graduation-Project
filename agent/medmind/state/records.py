"""Small shared records beside the conversations (Component 3): handoff tickets and the "this call belongs to that conversation" links.

One interface, two backends chosen by STATE_BACKEND like the conversations themselves (medmind.state.store):

  put_once(kind, name, value, ttl)   store it only when nothing is stored: True for exactly ONE caller, on any worker
  put / get / drop                   replace, read, remove

Every record expires. In Redis the value is sealed (AES-256-GCM, bound to its key) and the name is a keyed hash, because a name can be a
caller's line or call id. When Redis cannot be used the caller gets ``StateUnavailable``: nothing falls back to memory, so "once" stays
once.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Callable

from medmind.state import redis_backend as rb
from medmind.state.store import StateSettings


class RecordsFull(RuntimeError):
    """The in-process table is full (development backend only; Redis records are bounded by their expiry)."""


class MemoryRecords:
    backend = "memory"

    def __init__(self, *, clock: Callable[[], float] = time.time, limit: int = 20_000) -> None:
        self._rows: dict[tuple[str, str], tuple[str, float]] = {}
        self._clock, self._limit = clock, limit

    def _sweep(self) -> None:
        now = self._clock()
        for key in [k for k, (_, until) in self._rows.items() if until <= now]:
            del self._rows[key]

    async def put(self, kind: str, name: str, value: str, ttl: int) -> None:
        self._sweep()
        if len(self._rows) >= self._limit and (kind, name) not in self._rows:
            raise RecordsFull(kind)
        self._rows[(kind, name)] = (value, self._clock() + ttl)

    async def put_once(self, kind: str, name: str, value: str, ttl: int) -> bool:
        self._sweep()
        if (kind, name) in self._rows:
            return False
        await self.put(kind, name, value, ttl)                     # no other task runs between the check and this line
        return True

    async def get(self, kind: str, name: str) -> str | None:
        self._sweep()
        row = self._rows.get((kind, name))
        return row[0] if row else None

    async def drop(self, kind: str, name: str) -> None:
        self._rows.pop((kind, name), None)


class RedisRecords:
    backend = "redis"

    def __init__(self, session: rb.RedisSession, settings: StateSettings) -> None:
        self.r, self._secret = session, settings.encryption_key or b""
        self._sealer = rb.Sealer(settings.encryption_key)

    def _key(self, kind: str, name: str) -> str:
        return self.r.key(f"r:{kind}", hmac.new(self._secret, name.encode("utf-8"), hashlib.sha256).hexdigest())

    async def _set(self, kind: str, name: str, value: str, ttl: int, *, once: bool) -> bool:
        key = self._key(kind, name)
        return bool(await self.r.call(self.r.client.set(key, self._sealer.seal(value.encode("utf-8"), binding=key), ex=max(1, int(ttl)), nx=once)))

    async def put(self, kind: str, name: str, value: str, ttl: int) -> None:
        await self._set(kind, name, value, ttl, once=False)

    async def put_once(self, kind: str, name: str, value: str, ttl: int) -> bool:
        return await self._set(kind, name, value, ttl, once=True)

    async def get(self, kind: str, name: str) -> str | None:
        key = self._key(kind, name)
        blob = await self.r.call(self.r.client.get(key))
        if blob is None:
            return None
        try:
            return self._sealer.open(blob, binding=key).decode("utf-8")
        except rb.StateCorrupt:                                    # altered or copied from another key: never used
            await self.drop(kind, name)
            return None

    async def drop(self, kind: str, name: str) -> None:
        await self.r.call(self.r.client.delete(self._key(kind, name)))


Records = MemoryRecords | RedisRecords


def build_records(settings: StateSettings | None = None) -> Records:
    """The records of this process, on the same backend as the conversations."""
    s = settings or StateSettings.from_env()
    if s.backend == "memory":
        return MemoryRecords()
    return RedisRecords(rb.shared_session(s.redis_url, namespace=s.namespace, timeout=s.redis_timeout), s)
