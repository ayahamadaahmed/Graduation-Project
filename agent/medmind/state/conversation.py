"""The conversation history a model may see: short, masked, bounded, expiring.

Messages are masked (``medmind.privacy.mask``) before they are kept, so neither process memory nor Redis holds a phone, national id,
one-time code or booking reference. The history is context for understanding only; the workflow state decides what happens.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

from medmind import privacy
from medmind.state import redis_backend as rb
from medmind.state.store import StateSettings

MAX_MESSAGE_CHARS = 4000


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def _masked(role: str, content: str) -> ChatMessage:
    return ChatMessage(role=role, content=privacy.mask((content or "")[:MAX_MESSAGE_CHARS]))


class _Base:
    def __init__(self, recent_message_limit: int, max_stored_messages: int) -> None:
        if recent_message_limit <= 0:
            raise ValueError("recent_message_limit must be greater than 0")
        if max_stored_messages <= 0:
            raise ValueError("max_stored_messages must be greater than 0")
        if max_stored_messages < recent_message_limit:
            raise ValueError("max_stored_messages must be greater than or equal to recent_message_limit")
        self._limit, self._max_stored = recent_message_limit, max_stored_messages

    async def add_user_message(self, *, session_id: str, content: str) -> None:
        await self._append(session_id, _masked("user", content))

    async def add_assistant_message(self, *, session_id: str, content: str) -> None:
        await self._append(session_id, _masked("assistant", content))

    async def get_recent(self, session_id: str) -> list[ChatMessage]:
        return (await self.get_all(session_id))[-self._limit:]


class ConversationMemory(_Base):
    """In-process history (development and synthetic tests). A conversation idle for CONVERSATION_TTL_SECONDS is forgotten and at
    most CONVERSATION_MAX_SESSIONS are held (the longest idle goes first)."""

    def __init__(self, *, recent_message_limit: int = 12, max_stored_messages: int = 100, settings: StateSettings | None = None) -> None:
        super().__init__(recent_message_limit, max_stored_messages)
        s = settings or StateSettings.from_env()
        self._ttl, self._max_sessions = s.conversation_ttl, s.conversation_max
        self._messages: dict[str, list[ChatMessage]] = {}
        self._last_seen: dict[str, float] = {}
        self._lock = asyncio.Lock()

    def _expire(self) -> None:
        cutoff = time.monotonic() - self._ttl
        for session_id in [s for s, seen in self._last_seen.items() if seen < cutoff]:
            self._messages.pop(session_id, None)
            self._last_seen.pop(session_id, None)

    async def _append(self, session_id: str, message: ChatMessage) -> None:
        async with self._lock:
            self._expire()
            if session_id not in self._messages and len(self._messages) >= self._max_sessions:
                oldest = min(self._last_seen, key=self._last_seen.get)
                self._messages.pop(oldest, None)
                self._last_seen.pop(oldest, None)
            messages = self._messages.setdefault(session_id, [])
            self._last_seen[session_id] = time.monotonic()
            messages.append(message)
            del messages[:-self._max_stored]

    async def replace_last_assistant_message(self, *, session_id: str, expected: str, content: str) -> bool:
        """Keeps the memory equal to what the patient actually read: replaces the last message only when it is the assistant message
        ``expected`` (the draft stored earlier in the same turn); anything else is left untouched."""
        async with self._lock:
            messages = self._messages.get(session_id, [])
            if not messages or messages[-1].role != "assistant" or messages[-1].content != privacy.mask(expected):
                return False
            messages[-1] = _masked("assistant", content)
            return True

    async def get_all(self, session_id: str) -> list[ChatMessage]:
        async with self._lock:
            self._expire()
            return list(self._messages.get(session_id, []))

    async def clear(self, session_id: str) -> None:
        async with self._lock:
            self._messages.pop(session_id, None)
            self._last_seen.pop(session_id, None)


class RedisConversationMemory(_Base):
    """The same history in Redis: sealed messages in one expiring list per conversation."""

    def __init__(self, session: rb.RedisSession, settings: StateSettings, *, recent_message_limit: int = 12, max_stored_messages: int = 100) -> None:
        super().__init__(recent_message_limit, max_stored_messages)
        self.r, self.s = session, settings
        self.sealer = rb.Sealer(settings.encryption_key)

    def _key(self, session_id: str) -> str:
        return self.r.key("h", session_id)

    def _seal(self, session_id: str, message: ChatMessage) -> bytes:
        return self.sealer.seal(message.model_dump_json().encode("utf-8"), binding=self._key(session_id))

    async def _append(self, session_id: str, message: ChatMessage) -> None:
        await self.r.run("append", rb.APPEND, keys=[self._key(session_id)],
                         args=[self._seal(session_id, message), self._max_stored, self.s.conversation_ttl])

    async def replace_last_assistant_message(self, *, session_id: str, expected: str, content: str) -> bool:
        key = self._key(session_id)
        raw = await self.r.call(self.r.client.lindex(key, -1))
        if raw is None:
            return False
        try:
            last = ChatMessage.model_validate_json(self.sealer.open(raw, binding=key))
        except (rb.StateCorrupt, ValueError):
            return False
        if last.role != "assistant" or last.content != privacy.mask(expected):
            return False
        return bool(await self.r.run("replace", rb.REPLACE_LAST, keys=[key], args=[raw, self._seal(session_id, _masked("assistant", content))]))

    async def get_all(self, session_id: str) -> list[ChatMessage]:
        key = self._key(session_id)
        out: list[ChatMessage] = []
        for raw in await self.r.call(self.r.client.lrange(key, 0, -1)):
            try:
                out.append(ChatMessage.model_validate_json(self.sealer.open(raw, binding=key)))
            except (rb.StateCorrupt, ValueError):
                continue                                     # an unreadable message is dropped, never repaired
        return out

    async def clear(self, session_id: str) -> None:
        await self.r.call(self.r.client.delete(self._key(session_id)))


def build_conversation_memory(settings: StateSettings | None = None, *, recent_message_limit: int = 12, max_stored_messages: int = 100):
    s = settings or StateSettings.from_env()
    if s.backend == "memory":
        return ConversationMemory(recent_message_limit=recent_message_limit, max_stored_messages=max_stored_messages, settings=s)
    return RedisConversationMemory(rb.shared_session(s.redis_url, namespace=s.namespace, timeout=s.redis_timeout), s,
                                   recent_message_limit=recent_message_limit, max_stored_messages=max_stored_messages)
