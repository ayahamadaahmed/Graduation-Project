"""Conversation state: provider sessions (SessionState), global sessions (GlobalDiscoveryContext) and the one-turn-at-a-time rule.

Two backends behind one interface. ``InMemoryStateStore`` is for development and synthetic tests; ``RedisStateStore`` is for
deployment. Both give a turn the same guarantee the service has always relied on: inside ``async with store.turn(session_id)`` every
``get_or_create`` / ``get`` returns the SAME live object, and ``save`` (or the end of the turn) persists it.

What never reaches Redis: every ``SessionState`` field declared ``exclude=True`` (patient credential and its expiry and operations,
the verified phone, the safety stop, the confirmed-write counter, the stall key). They are kept in a process-local vault and
re-attached when the same process loads the session again. A conversation that continues on another worker therefore keeps its progress
but the patient verifies again; the Backend stays the authority on identity and writes.

An unresolved write's journal entry (``pending_write``: idempotency key, keyed fingerprint, non-personal references; never a phone, a
national ID, a name, a credential or a code) IS part of the stored session, written BEFORE the request is sent (workflows/transaction.py),
so a restart or another worker re-sends the SAME key after a new verification and an explicit yes, and the Backend (SQL Server) answers
from its own record instead of booking twice. It lives for the state TTL; after that it is forgotten here.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import random
import secrets
import time
from dataclasses import dataclass, field
from secrets import token_urlsafe
from typing import Any

from pydantic import ValidationError

from medmind.engine.discovery.session.context import GlobalDiscoveryContext
from medmind.state import redis_backend as rb
from medmind.state.models import ConversationChannel, SessionState

logger = logging.getLogger("uvicorn.error")

PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod", "staging"})


class GlobalSessionLimitError(RuntimeError):
    """The table of global sessions is full: a new anonymous session cannot be created now."""


class StateConflictError(RuntimeError):
    """The state was changed by someone else since it was read."""


StateUnavailable = rb.StateUnavailable


def _int_env(name: str, default: int, minimum: int = 1) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if value >= minimum else default


@dataclass(frozen=True)
class StateSettings:
    backend: str = "memory"                    # memory | redis
    redis_url: str | None = None
    namespace: str = "medmind:v1"
    encryption_key: bytes | None = field(default=None, repr=False)        # 32 bytes; never printed
    provider_ttl: int = 7200
    provider_max: int = 5000
    global_ttl: int = 7200
    global_max: int = 5000
    conversation_ttl: int = 7200
    conversation_max: int = 5000
    redis_timeout: float = 1.5
    lease_seconds: int = 30                    # a turn lock that its owner stops renewing is free after this long
    environment: str = "development"

    @classmethod
    def from_env(cls) -> "StateSettings":
        import base64

        from medmind.environment import app_env

        backend = (os.getenv("STATE_BACKEND") or "memory").strip().lower()
        key, raw = None, (os.getenv("STATE_ENCRYPTION_KEY") or "").strip()
        if raw:
            try:
                key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
            except ValueError as exc:
                raise RuntimeError("STATE_ENCRYPTION_KEY must be url-safe base64.") from exc
        try:
            timeout = float(os.getenv("STATE_REDIS_TIMEOUT_SECONDS") or 1.5)
        except ValueError as exc:
            raise RuntimeError("STATE_REDIS_TIMEOUT_SECONDS must be a number.") from exc
        settings = cls(
            backend=backend,
            redis_url=(os.getenv("STATE_REDIS_URL") or "").strip() or None,
            namespace=(os.getenv("STATE_REDIS_NAMESPACE") or "medmind:v1").strip(),
            encryption_key=key,
            provider_ttl=_int_env("PROVIDER_SESSION_TTL_SECONDS", 7200, 60),
            provider_max=_int_env("PROVIDER_SESSION_MAX", 5000),
            global_ttl=_int_env("GLOBAL_SESSION_TTL_SECONDS", 7200, 60),
            global_max=_int_env("GLOBAL_SESSION_MAX", 5000),
            conversation_ttl=_int_env("CONVERSATION_TTL_SECONDS", 7200, 60),
            conversation_max=_int_env("CONVERSATION_MAX_SESSIONS", 5000),
            redis_timeout=timeout,
            lease_seconds=_int_env("TURN_LOCK_LEASE_SECONDS", 30, 5),
            environment=app_env(),                       # Folder 08: the one APP_ENV reader (medmind.environment)
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if self.backend not in ("memory", "redis"):
            raise RuntimeError("STATE_BACKEND must be 'memory' or 'redis'.")
        if self.backend != "redis":
            return
        if not self.redis_url:
            raise RuntimeError("STATE_REDIS_URL is required when STATE_BACKEND=redis.")
        if self.encryption_key is not None and len(self.encryption_key) != 32:
            raise RuntimeError("STATE_ENCRYPTION_KEY must decode to exactly 32 bytes.")
        # Folder 08 (WP4): the provider state holds the patient's national ID and phone, so Redis is NEVER written in plain text, in
        # any environment (before: only production required the key)
        if self.encryption_key is None:
            raise RuntimeError("STATE_ENCRYPTION_KEY is required whenever STATE_BACKEND=redis: the state holds patient data.")
        from medmind.environment import is_protected

        if is_protected(self.environment):                  # Folder 08: any APP_ENV that is not development / test
            if not self.redis_url.startswith(("rediss://", "unix://")):
                raise RuntimeError("Redis in production must use TLS (rediss://) or a unix socket.")


def process_local_fields() -> tuple[str, ...]:
    """The SessionState fields that are never dumped (declared ``exclude=True``): the ones that stay in this process."""
    return tuple(name for name, field in SessionState.model_fields.items() if field.exclude)


class _TurnLocks:
    """One turn at a time per conversation, inside this process (the Redis store adds the cross-worker lease)."""

    def __init__(self) -> None:
        self._locks: dict[str, list] = {}             # session id -> [lock, holders and waiters]
        self.stops: set[str] = set()

    def busy(self, session_id: str) -> bool:
        entry = self._locks.get(session_id)
        return entry is not None and entry[0].locked()

    @contextlib.asynccontextmanager
    async def hold(self, session_id: str, timeout: float):
        entry = self._locks.setdefault(session_id, [asyncio.Lock(), 0])
        entry[1] += 1
        acquired = False
        try:
            try:
                await asyncio.wait_for(entry[0].acquire(), timeout=timeout)
                acquired = True
            except asyncio.TimeoutError:
                pass
            yield acquired
        finally:
            if acquired:
                self.stops.discard(session_id)
                entry[0].release()
            entry[1] -= 1
            if entry[1] == 0:
                self._locks.pop(session_id, None)


def _as_stored(value: Any) -> None:
    """Raises when Redis would not be able to give this value back. The memory backend keeps the object itself, so without this a value that the model does
    not know works in development and in tests, and is lost in deployment (state_corrupt)."""
    type(value).model_validate_json(value.model_dump_json())


def _why(exc: Exception) -> str:
    """The names of the fields the model did not accept (this program wrote them), or that the value could not be opened. Never a value."""
    if not isinstance(exc, ValidationError):
        return "reason=unreadable"
    known = {*SessionState.model_fields, *GlobalDiscoveryContext.model_fields}
    return "fields=" + ",".join(sorted({str(e["loc"][0]) if e["loc"] and e["loc"][0] in known else "unknown" for e in exc.errors()}))


class InMemoryStateStore:
    """Development and synthetic-test backend. Holds the live objects; bounded and expiring. Takes only what the Redis backend can read back."""

    backend = "memory"

    def __init__(self, settings: StateSettings | None = None) -> None:
        s = settings or StateSettings.from_env()
        self._states: dict[str, SessionState] = {}
        self._state_last_seen: dict[str, float] = {}
        self._state_ttl, self._state_max = s.provider_ttl, s.provider_max
        self._global_contexts: dict[str, GlobalDiscoveryContext | None] = {}
        self._global_versions: dict[str, int] = {}
        self._global_last_seen: dict[str, float] = {}
        self._global_ttl, self._global_max = s.global_ttl, s.global_max
        self._lock = asyncio.Lock()
        self._turns = _TurnLocks()

    # ---- provider sessions -------------------------------------------------------------------------------------------
    async def get_or_create(self, *, session_id: str, tenant_id: str, channel: ConversationChannel) -> SessionState:
        async with self._lock:
            self._expire_states()
            existing = self._states.get(session_id)
            if existing is not None:
                self._state_last_seen[session_id] = time.monotonic()
                if existing.tenant_id != tenant_id:
                    raise PermissionError("Session belongs to another tenant.")
                existing.channel = channel
                return existing
            state = SessionState(session_id=session_id, tenant_id=tenant_id, channel=channel)
            while len(self._states) >= self._state_max and self._state_last_seen:
                self._drop_state(min(self._state_last_seen, key=self._state_last_seen.get))
            self._states[session_id] = state
            self._state_last_seen[session_id] = time.monotonic()
            return state

    async def get(self, session_id: str) -> SessionState | None:
        async with self._lock:
            self._expire_states()
            return self._states.get(session_id)

    async def save(self, state: SessionState) -> None:
        _as_stored(state)
        async with self._lock:
            self._states[state.session_id] = state
            self._state_last_seen[state.session_id] = time.monotonic()

    async def clear(self, session_id: str) -> None:
        async with self._lock:
            self._drop_state(session_id)

    def _drop_state(self, session_id: str) -> None:
        self._states.pop(session_id, None)
        self._state_last_seen.pop(session_id, None)

    def _expire_states(self) -> None:
        cutoff = time.monotonic() - self._state_ttl
        for session_id in [s for s, seen in self._state_last_seen.items() if seen < cutoff]:
            self._drop_state(session_id)

    # ---- turns -------------------------------------------------------------------------------------------------------
    def turn(self, session_id: str, *, timeout: float):
        """``async with store.turn(id, timeout=...) as owned``: True when this turn owns the conversation, False when an earlier
        turn is still running after ``timeout``."""
        return self._turns.hold(session_id, timeout)

    async def is_busy(self, session_id: str) -> bool:
        return self._turns.busy(session_id)

    async def request_stop(self, session_id: str) -> None:
        """An emergency arrived while a turn runs: that turn must send nothing more and stop its workflow."""
        self._turns.stops.add(session_id)

    # ---- global sessions ---------------------------------------------------------------------------------------------
    async def create_global_session(self) -> str:
        """A server-generated global session. Client-supplied ids never create one."""
        async with self._lock:
            self._purge_global()
            if len(self._global_contexts) >= self._global_max:
                raise GlobalSessionLimitError("Too many active global sessions.")
            session_id = token_urlsafe(32)
            while session_id in self._global_contexts or session_id in self._states:
                session_id = token_urlsafe(32)
            self._global_contexts[session_id] = None
            self._global_versions[session_id] = 0
            self._global_last_seen[session_id] = time.monotonic()
            return session_id

    def _purge_global(self) -> None:
        cutoff = time.monotonic() - self._global_ttl
        for session_id in [s for s, seen in self._global_last_seen.items() if seen < cutoff]:
            self._drop_global(session_id)

    def _drop_global(self, session_id: str) -> None:
        self._global_contexts.pop(session_id, None)
        self._global_versions.pop(session_id, None)
        self._global_last_seen.pop(session_id, None)

    def _touch_global(self, session_id: str) -> bool:
        if session_id not in self._global_contexts:
            return False
        seen = self._global_last_seen.get(session_id)
        if seen is None or time.monotonic() - seen > self._global_ttl:
            self._drop_global(session_id)
            return False
        self._global_last_seen[session_id] = time.monotonic()
        return True

    async def get_global_context(self, *, session_id: str) -> tuple[GlobalDiscoveryContext | None, int]:
        """A defensive copy of the context and its storage version."""
        async with self._lock:
            if not self._touch_global(session_id):
                raise PermissionError("Unknown global session.")
            context = self._global_contexts[session_id]
            return (context.model_copy(deep=True) if context is not None else None), self._global_versions[session_id]

    async def save_global_context(self, *, session_id: str, context: GlobalDiscoveryContext, expected_version: int) -> int:
        """Optimistic concurrency: a stale update is rejected."""
        if context.session_id != session_id:
            raise PermissionError("Global context session mismatch.")
        _as_stored(context)
        async with self._lock:
            if not self._touch_global(session_id):
                raise PermissionError("Unknown global session.")
            if self._global_versions[session_id] != expected_version:
                raise StateConflictError("Global session was modified concurrently.")
            self._global_contexts[session_id] = context.model_copy(deep=True)
            self._global_versions[session_id] = expected_version + 1
            return expected_version + 1

    async def clear_global_session(self, *, session_id: str) -> None:
        async with self._lock:
            self._drop_global(session_id)

    async def health(self) -> bool:
        return True

    async def close(self) -> None:
        return None


class _Live:
    __slots__ = ("state", "dump")

    def __init__(self, state: SessionState, dump: str) -> None:
        self.state, self.dump = state, dump


class RedisStateStore:
    """Deployment backend. See the module docstring for what is and is not stored."""

    backend = "redis"

    def __init__(self, session: rb.RedisSession, settings: StateSettings) -> None:
        self.r, self.s = session, settings
        self.sealer = rb.Sealer(settings.encryption_key)
        self._vault: dict[str, tuple[dict[str, Any], float]] = {}
        self._live: dict[str, _Live] = {}
        self._turns: set[str] = set()
        self._fields = process_local_fields()

    # ---- helpers -----------------------------------------------------------------------------------------------------
    def _seal(self, key: str, text: str) -> bytes:
        return self.sealer.seal(text.encode("utf-8"), binding=key)

    def _open(self, key: str, blob: bytes) -> str:
        return self.sealer.open(blob, binding=key).decode("utf-8")

    def _vault_put(self, state: SessionState) -> None:
        cutoff = time.monotonic() - self.s.provider_ttl
        for stale in [s for s, (_, seen) in self._vault.items() if seen < cutoff]:
            self._vault.pop(stale, None)
        while len(self._vault) >= self.s.provider_max and state.session_id not in self._vault:
            self._vault.pop(min(self._vault, key=lambda s: self._vault[s][1]), None)
        self._vault[state.session_id] = ({name: getattr(state, name) for name in self._fields}, time.monotonic())

    def _vault_apply(self, state: SessionState) -> None:
        item = self._vault.get(state.session_id)
        if item:
            for name, value in item[0].items():
                setattr(state, name, value)

    async def _read_provider(self, session_id: str) -> SessionState | None:
        key = self.r.key("p", session_id)
        row = await self.r.run("load", rb.LOAD, keys=[key, self.r.key("pidx")], args=[int(time.time()), self.s.provider_ttl, session_id])
        if not row or row[1] is None:
            return None
        try:
            state = SessionState.model_validate_json(self._open(key, row[1]))
            if state.session_id != session_id:
                raise rb.StateCorrupt("state belongs to another session")
        except (rb.StateCorrupt, ValueError) as exc:
            logger.warning("state_corrupt kind=provider %s", _why(exc))
            await self.clear(session_id)                    # an altered value is never trusted and never repaired
            return None
        state._store_version = int(row[0])
        self._vault_apply(state)
        return state

    async def _create_provider(self, state: SessionState) -> bool:
        key = self.r.key("p", state.session_id)
        done = await self.r.run("create", rb.CREATE, keys=[key, self.r.key("pidx")],
                                args=[int(time.time()), self.s.provider_ttl, self.s.provider_max, state.session_id,
                                      self._seal(key, state.model_dump_json()), self.r.key("p") + ":", 1])
        state._store_version = 0
        return done == 1

    def _register(self, state: SessionState) -> SessionState:
        if state.session_id in self._turns:
            self._live[state.session_id] = _Live(state, state.model_dump_json())
        return state

    # ---- provider sessions -------------------------------------------------------------------------------------------
    async def get_or_create(self, *, session_id: str, tenant_id: str, channel: ConversationChannel) -> SessionState:
        live = self._live.get(session_id)
        if live is not None:
            if live.state.tenant_id != tenant_id:
                raise PermissionError("Session belongs to another tenant.")
            live.state.channel = channel
            return live.state
        state = await self._read_provider(session_id)
        if state is None:
            state = SessionState(session_id=session_id, tenant_id=tenant_id, channel=channel)
            if not await self._create_provider(state):          # another worker created it first
                state = await self._read_provider(session_id) or state
        if state.tenant_id != tenant_id:
            raise PermissionError("Session belongs to another tenant.")
        state.channel = channel
        return self._register(state)

    async def get(self, session_id: str) -> SessionState | None:
        live = self._live.get(session_id)
        if live is not None:
            return live.state
        state = await self._read_provider(session_id)
        return self._register(state) if state is not None else None

    async def save(self, state: SessionState) -> None:
        key = self.r.key("p", state.session_id)
        in_turn = state.session_id in self._turns             # the lock holder is authoritative; anyone else must not overwrite
        expected = -1 if in_turn or state._store_version is None else state._store_version
        dump = state.model_dump_json()
        result = await self.r.run("save", rb.SAVE, keys=[key, self.r.key("pidx")],
                                  args=[expected, self._seal(key, dump), self.s.provider_ttl, int(time.time()), state.session_id])
        if result == -2:                                        # expired or evicted meanwhile: store it again
            await self._create_provider(state)
            result = await self.r.run("save", rb.SAVE, keys=[key, self.r.key("pidx")],
                                      args=[-1, self._seal(key, dump), self.s.provider_ttl, int(time.time()), state.session_id])
        if result == -1:
            raise StateConflictError("Session was modified concurrently.")
        state._store_version = int(result)
        self._vault_put(state)
        live = self._live.get(state.session_id)
        if live is not None:
            live.dump = dump

    async def clear(self, session_id: str) -> None:
        await self.r.call(self.r.client.delete(self.r.key("p", session_id)))
        await self.r.call(self.r.client.zrem(self.r.key("pidx"), session_id))
        self._vault.pop(session_id, None)
        self._live.pop(session_id, None)

    # ---- turns -------------------------------------------------------------------------------------------------------
    @contextlib.asynccontextmanager
    async def turn(self, session_id: str, *, timeout: float):
        lock_key, token = self.r.key("l", session_id), secrets.token_hex(16)
        lease_ms, deadline, acquired = self.s.lease_seconds * 1000, time.monotonic() + timeout, False
        while True:
            if await self.r.call(self.r.client.set(lock_key, token, nx=True, px=lease_ms)):
                acquired = True
                break
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(random.uniform(0.03, 0.09))
        if not acquired:
            yield False
            return
        self._turns.add(session_id)
        watcher = asyncio.create_task(self._watch(session_id, lock_key, token, lease_ms))
        try:
            yield True
        finally:
            watcher.cancel()
            try:
                await self._flush(session_id)
            finally:
                self._turns.discard(session_id)
                self._live.pop(session_id, None)
                with contextlib.suppress(Exception):            # the lease expires by itself if this fails
                    await self.r.run("release", rb.RELEASE, keys=[lock_key], args=[token])
                    await self.r.call(self.r.client.delete(self.r.key("x", session_id)))

    async def _watch(self, session_id: str, lock_key: str, token: str, lease_ms: int) -> None:
        """While the turn runs: keep its lease alive, and carry a stop request from another worker to the live state."""
        last_renew = time.monotonic()
        while True:
            await asyncio.sleep(0.4)
            try:
                if time.monotonic() - last_renew > self.s.lease_seconds / 3:
                    renewed = await self.r.run("renew", rb.RENEW, keys=[lock_key], args=[token, lease_ms])
                    if not renewed:
                        # Folder 08 (WP4): the lease expired (this worker stalled, or Redis was away longer than the lease) and the
                        # lock may now belong to another worker. This turn is no longer authoritative: its saves become
                        # version-checked (compare-and-set), so it can never overwrite the newer turn's state.
                        self._turns.discard(session_id)
                        logger.warning("state_turn_lease_lost")
                        return
                    last_renew = time.monotonic()
                live = self._live.get(session_id)
                if live is not None and not live.state.safety_stop and await self.r.call(self.r.client.exists(self.r.key("x", session_id))):
                    live.state.safety_stop = True
            except StateUnavailable:
                continue

    async def _flush(self, session_id: str) -> None:
        live = self._live.get(session_id)
        if live is None:
            return
        try:
            if live.state.model_dump_json() != live.dump:
                await self.save(live.state)
            else:
                self._vault_put(live.state)
        except StateUnavailable:
            logger.error("state_flush_failed reason=redis_unavailable")      # the reply was already made; the next turn starts from the last save
        except StateConflictError:
            # Folder 08 (WP4): this turn lost its lease and another turn saved meanwhile: the newer state wins, nothing is overwritten
            logger.error("state_flush_failed reason=lease_lost_newer_state_kept")

    async def is_busy(self, session_id: str) -> bool:
        return bool(await self.r.call(self.r.client.exists(self.r.key("l", session_id))))

    async def request_stop(self, session_id: str) -> None:
        await self.r.call(self.r.client.set(self.r.key("x", session_id), b"1", ex=120))

    # ---- global sessions ---------------------------------------------------------------------------------------------
    async def create_global_session(self) -> str:
        for _ in range(5):
            session_id = token_urlsafe(32)
            done = await self.r.run("create", rb.CREATE, keys=[self.r.key("g", session_id), self.r.key("gidx")],
                                    args=[int(time.time()), self.s.global_ttl, self.s.global_max, session_id, "", "", 0])
            if done == -1:
                raise GlobalSessionLimitError("Too many active global sessions.")
            if done == 1:
                return session_id
        raise RuntimeError("Could not create a global session.")

    async def get_global_context(self, *, session_id: str) -> tuple[GlobalDiscoveryContext | None, int]:
        key = self.r.key("g", session_id)
        row = await self.r.run("load", rb.LOAD, keys=[key, self.r.key("gidx")], args=[int(time.time()), self.s.global_ttl, session_id])
        if not row:
            raise PermissionError("Unknown global session.")
        if row[1] is None:
            return None, int(row[0])
        try:
            context = GlobalDiscoveryContext.model_validate_json(self._open(key, row[1]))
        except (rb.StateCorrupt, ValueError) as exc:
            logger.warning("state_corrupt kind=global %s", _why(exc))
            await self.clear_global_session(session_id=session_id)
            raise PermissionError("Unknown global session.") from None
        return context, int(row[0])

    async def save_global_context(self, *, session_id: str, context: GlobalDiscoveryContext, expected_version: int) -> int:
        if context.session_id != session_id:
            raise PermissionError("Global context session mismatch.")
        key = self.r.key("g", session_id)
        result = await self.r.run("save", rb.SAVE, keys=[key, self.r.key("gidx")],
                                  args=[expected_version, self._seal(key, context.model_dump_json()), self.s.global_ttl,
                                        int(time.time()), session_id])
        if result == -2:
            raise PermissionError("Unknown global session.")
        if result == -1:
            raise StateConflictError("Global session was modified concurrently.")
        return int(result)

    async def clear_global_session(self, *, session_id: str) -> None:
        await self.r.call(self.r.client.delete(self.r.key("g", session_id)))
        await self.r.call(self.r.client.zrem(self.r.key("gidx"), session_id))

    async def health(self) -> bool:
        return await self.r.ping()

    async def close(self) -> None:
        await self.r.close()


StateStore = InMemoryStateStore | RedisStateStore


def build_state_store(settings: StateSettings | None = None):
    """The state store of this process, chosen by STATE_BACKEND (default: memory)."""
    s = settings or StateSettings.from_env()
    if s.backend == "memory":
        return InMemoryStateStore(s)
    return RedisStateStore(rb.shared_session(s.redis_url, namespace=s.namespace, timeout=s.redis_timeout), s)
