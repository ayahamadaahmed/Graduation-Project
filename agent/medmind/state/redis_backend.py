"""Redis plumbing for the state layer: one shared client, authenticated encryption, and the scripts that must be atomic.

Everything stored here is sealed (AES-256-GCM, the Redis key is the associated data) when ``STATE_ENCRYPTION_KEY`` is set, and every
key expires. Failures of Redis or its network surface as ``StateUnavailable``; nothing falls back to memory.
"""
from __future__ import annotations

import asyncio
import os
from typing import Any


class StateUnavailable(RuntimeError):
    """Redis cannot be used right now. The turn is answered safely; nothing is guessed."""


class StateCorrupt(RuntimeError):
    """A stored value failed authentication or parsing: it was altered, copied from another key, or has another schema."""


_PLAIN, _SEALED = b"\x00", b"\x01"


class Sealer:
    def __init__(self, key: bytes | None) -> None:
        self._aead = None
        if key is not None:
            if len(key) != 32:
                raise ValueError("The state encryption key must be 32 bytes.")
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
            self._aead = AESGCM(key)

    @property
    def encrypting(self) -> bool:
        return self._aead is not None

    def seal(self, data: bytes, *, binding: str) -> bytes:
        if self._aead is None:
            return _PLAIN + data
        nonce = os.urandom(12)
        return _SEALED + nonce + self._aead.encrypt(nonce, data, binding.encode("utf-8"))

    def open(self, blob: bytes, *, binding: str) -> bytes:
        if not blob:
            raise StateCorrupt("empty value")
        marker, body = blob[:1], blob[1:]
        if marker == _PLAIN and self._aead is None:
            return body
        if marker != _SEALED or self._aead is None or len(body) < 28:
            raise StateCorrupt("unreadable value")
        try:
            return self._aead.decrypt(body[:12], body[12:], binding.encode("utf-8"))
        except Exception as exc:                                        # noqa: BLE001 - InvalidTag and friends
            raise StateCorrupt("value failed authentication") from exc


# ---- atomic scripts -------------------------------------------------------------------------------------------------------
# create: KEYS state, index | ARGV now, ttl, max, sid, data, prefix, evict(1/0)   -> 1 created, 0 exists, -1 full
CREATE = """
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', ARGV[1] - ARGV[2])
if redis.call('EXISTS', KEYS[1]) == 1 then return 0 end
local n = redis.call('ZCARD', KEYS[2])
while n >= tonumber(ARGV[3]) do
  if ARGV[7] ~= '1' then return -1 end
  local old = redis.call('ZPOPMIN', KEYS[2], 1)
  if #old == 0 then break end
  redis.call('DEL', ARGV[6] .. old[1])
  n = n - 1
end
redis.call('HSET', KEYS[1], 'v', 0)
if ARGV[5] ~= '' then redis.call('HSET', KEYS[1], 'd', ARGV[5]) end
redis.call('EXPIRE', KEYS[1], ARGV[2])
redis.call('ZADD', KEYS[2], ARGV[1], ARGV[4])
redis.call('EXPIRE', KEYS[2], ARGV[2] * 2)
return 1
"""

# load and touch: returns {version, data} or false when absent
LOAD = """
local r = redis.call('HMGET', KEYS[1], 'v', 'd')
if not r[1] then return false end
redis.call('EXPIRE', KEYS[1], ARGV[2])
redis.call('ZADD', KEYS[2], ARGV[1], ARGV[3])
return r
"""

# save: ARGV expected(-1 = whatever is stored), data, ttl, now, sid  -> new version, -1 conflict, -2 absent
SAVE = """
local v = redis.call('HGET', KEYS[1], 'v')
if not v then return -2 end
if ARGV[1] ~= '-1' and tonumber(v) ~= tonumber(ARGV[1]) then return -1 end
local n = tonumber(v) + 1
redis.call('HSET', KEYS[1], 'v', n, 'd', ARGV[2])
redis.call('EXPIRE', KEYS[1], ARGV[3])
redis.call('ZADD', KEYS[2], ARGV[4], ARGV[5])
return n
"""

RELEASE = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0"
APPEND = """
redis.call('RPUSH', KEYS[1], ARGV[1])
redis.call('LTRIM', KEYS[1], -tonumber(ARGV[2]), -1)
redis.call('EXPIRE', KEYS[1], ARGV[3])
return 1
"""
REPLACE_LAST = "if redis.call('LINDEX', KEYS[1], -1) == ARGV[1] then redis.call('LSET', KEYS[1], -1, ARGV[2]) return 1 end return 0"


class RedisSession:
    """The one shared connection pool of a process, the key names and the guarded command call."""

    def __init__(self, client: Any, *, namespace: str, timeout: float) -> None:
        self.client, self.ns, self.timeout = client, namespace, timeout
        self._scripts: dict[str, Any] = {}

    def key(self, kind: str, session_id: str | None = None) -> str:
        return f"{self.ns}:{kind}" if session_id is None else f"{self.ns}:{kind}:{session_id}"

    async def call(self, awaitable):
        import redis.exceptions as rex
        try:
            return await asyncio.wait_for(awaitable, timeout=self.timeout)
        except (rex.RedisError, asyncio.TimeoutError, OSError) as exc:
            raise StateUnavailable(f"redis unavailable: {type(exc).__name__}") from exc

    async def run(self, name: str, body: str, *, keys: list[str], args: list):
        if name not in self._scripts:
            self._scripts[name] = self.client.register_script(body)
        return await self.call(self._scripts[name](keys=keys, args=args))

    async def ping(self) -> bool:
        try:
            return bool(await self.call(self.client.ping()))
        except StateUnavailable:
            return False

    async def close(self) -> None:
        try:
            await self.client.aclose()
        except Exception:                                               # noqa: BLE001
            pass


_SHARED: dict[tuple[str, str, float], RedisSession] = {}


def shared_session(url: str, *, namespace: str, timeout: float) -> RedisSession:
    """One client per process (the registry builds a store for every provider agent; they share the pool)."""
    key = (url, namespace, timeout)
    if key not in _SHARED:
        try:
            import redis.asyncio as aioredis
        except ImportError as exc:
            raise RuntimeError('STATE_BACKEND=redis needs the redis package:  pip install "redis>=5"') from exc
        client = aioredis.Redis.from_url(url, socket_timeout=timeout, socket_connect_timeout=timeout, decode_responses=False,
                                         health_check_interval=15, max_connections=50)
        _SHARED[key] = RedisSession(client, namespace=namespace, timeout=timeout)
    return _SHARED[key]

RENEW = "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('PEXPIRE', KEYS[1], ARGV[2]) end return 0"
