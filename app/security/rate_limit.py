"""Rate limiting for the anonymous Global AI endpoints (Phase 1, Global AI hardening).

A sliding window per (bucket, client), kept in memory of ONE process: with several backend processes each keeps its own count, so
the real limit is the configured one times the number of processes. Move it to a shared store (for example Redis) before running more
than one worker. The limiter never sees or stores what the client sent, only a bucket name, a client key and timestamps.

Settings (environment variables, read on every request so they can be changed without code):
  GLOBAL_AI_RATE_SESSIONS_PER_MINUTE   default 10   new global sessions per client
  GLOBAL_AI_RATE_CHAT_PER_MINUTE       default 30   chat messages per client (each one can call the language model)
  GLOBAL_AI_RATE_IMAGES_PER_MINUTE     default 6    messages with images per client (each one runs the image models)
  GLOBAL_AI_RATE_WINDOW_SECONDS        default 60
  GLOBAL_AI_TRUST_FORWARDED_FOR        default false: when the backend runs behind ONE reverse proxy that appends the client address to
                                       X-Forwarded-For, set true; the LAST entry (the one the proxy added) is then the client key.
                                       Never set it without such a proxy: the header is client-controlled otherwise.
"""
from __future__ import annotations

import math
import os
import threading
import time
from collections import deque
from typing import Any, Callable

from fastapi import HTTPException, Request

_MAX_KEYS = 10_000
BUCKET_SESSIONS = "global_sessions"
BUCKET_CHAT = "global_chat"
BUCKET_IMAGES = "global_images"
_LIMITS = {BUCKET_SESSIONS: ("GLOBAL_AI_RATE_SESSIONS_PER_MINUTE", 10), BUCKET_CHAT: ("GLOBAL_AI_RATE_CHAT_PER_MINUTE", 30), BUCKET_IMAGES: ("GLOBAL_AI_RATE_IMAGES_PER_MINUTE", 6)}


def _int_env(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        return default
    return value if low <= value <= high else default


class SlidingWindowRateLimiter:
    def __init__(self, *, max_keys: int = _MAX_KEYS, clock: Callable[[], float] = time.monotonic) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()
        self._max_keys = max_keys
        self._clock = clock

    def check(self, bucket: str, key: str, limit: int, window_seconds: float) -> float | None:
        """Record one request. Returns None when allowed, or the seconds to wait when the client is over the limit."""
        now = self._clock()
        slot = (bucket, key)
        with self._lock:
            hits = self._hits.get(slot)
            if hits is None:
                if len(self._hits) >= self._max_keys:
                    self._purge(now, window_seconds)
                if len(self._hits) >= self._max_keys:
                    return float(window_seconds)          # memory is bounded: when the table is full of live clients, new ones wait
                hits = self._hits[slot] = deque()
            while hits and now - hits[0] >= window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                return max(1.0, window_seconds - (now - hits[0]))
            hits.append(now)
            return None

    def _purge(self, now: float, window_seconds: float) -> None:
        for slot in [s for s, h in self._hits.items() if not h or now - h[-1] >= window_seconds]:
            del self._hits[slot]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_limiter = SlidingWindowRateLimiter()


def reset_for_tests() -> None:
    _limiter.reset()


def client_key(request: Request) -> str:
    if os.getenv("GLOBAL_AI_TRUST_FORWARDED_FOR", "").strip().lower() in ("1", "true", "yes"):
        forwarded = request.headers.get("x-forwarded-for", "")
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            return parts[-1][:64]
    client: Any = request.client
    return (client.host if client is not None and client.host else "unknown")[:64]


def enforce_global_ai_rate_limit(request: Request, bucket: str) -> None:
    """Call first in an anonymous Global AI handler. Raises 429 with Retry-After when the client is over its limit."""
    per_minute_name, default = _LIMITS[bucket]
    limit = _int_env(per_minute_name, default, 1, 10_000)
    window = _int_env("GLOBAL_AI_RATE_WINDOW_SECONDS", 60, 1, 3600)
    wait = _limiter.check(bucket, client_key(request), limit, float(window))
    if wait is not None:
        raise HTTPException(
            status_code=429,
            detail={"code": "RATE_LIMITED", "message": "Too many requests. Please try again shortly."},
            headers={"Retry-After": str(int(math.ceil(wait)))},
        )