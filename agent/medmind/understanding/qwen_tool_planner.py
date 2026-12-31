"""The application's one Qwen connection (Groq): the filtered client, the model's name and limits, and its warm-up. Every request to it goes
through medmind.models.requests. (Component 7: it also held a planner of its own; the name stays for the Medical Information Agent.)"""
from __future__ import annotations

import asyncio
import logging
import time

import httpx
from groq import AsyncGroq

from medmind.llm_factory import start_keepalive, warmup_timeout
from medmind.models.defaults import QWEN_PLANNER_MODEL
from medmind.privacy import PrivateAsyncClient

logger = logging.getLogger("uvicorn.error")

WARMUP_COOLDOWN_SECONDS = 20.0


class QwenToolPlanner:
    def __init__(self, *, api_key: str, model: str = QWEN_PLANNER_MODEL, timeout: float = 3.0, max_tokens: int = 160,
                 http_client: httpx.AsyncClient | None = None, service_tier: str = "on_demand",
                 keepalive_seconds: float = 25.0) -> None:
        if not api_key:
            raise ValueError("Groq API key is required.")
        if timeout <= 0 or max_tokens <= 0:
            raise ValueError("timeout and max_tokens must be greater than zero.")
        if service_tier not in {"on_demand", "flex"}:
            raise ValueError("service_tier must be 'on_demand' or 'flex'.")
        # always a filtered client (medmind.privacy): no patient identifier leaves in a request
        self.client = AsyncGroq(api_key=api_key, max_retries=0, http_client=http_client or PrivateAsyncClient(timeout=timeout))
        self.model, self.timeout, self.max_tokens, self.service_tier = model, timeout, max_tokens, service_tier
        self.keepalive_seconds = keepalive_seconds
        self._warm_lock = asyncio.Lock()
        self._warm_at: float | None = None
        self._keepalive: asyncio.Task | None = None

    async def warmup(self) -> bool:
        """Opens (or checks) the connection without a completion, and keeps it open while the server is idle. Calls within the
        cooldown share one request. A warm-up has its own, longer timeout (QWEN_WARMUP_TIMEOUT): it is the call that pays for the
        handshake so that the patient's turns do not. The keep-alive starts even when this first warm-up fails."""
        warmed = await self._warm_once()
        if self._keepalive is None and self.keepalive_seconds > 0:
            self._keepalive = start_keepalive(self.warmup, self.keepalive_seconds, "qwen", warmed=warmed)
        return warmed

    async def _warm_once(self) -> bool:
        async with self._warm_lock:
            if self._warm_at is not None and time.monotonic() - self._warm_at < WARMUP_COOLDOWN_SECONDS:
                return True
            started, limit = time.perf_counter(), warmup_timeout("QWEN")
            try:
                await asyncio.wait_for(self.client.models.list(timeout=limit), timeout=limit)
            except Exception as exc:  # noqa: BLE001
                logger.warning("qwen_planner_warmup status=failed error_type=%s elapsed_ms=%.0f", type(exc).__name__,
                               (time.perf_counter() - started) * 1000)
                return False
            self._warm_at = time.monotonic()
            logger.info("qwen_planner_warmup status=success elapsed_ms=%.0f", (time.perf_counter() - started) * 1000)
        return True
