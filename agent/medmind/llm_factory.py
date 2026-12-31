"""One place that builds the chat models of the Global AI, so that every one of them is private (medmind.privacy) and gets the
parameters its model family accepts.

GPT-5 and GPT-6 are reasoning models: with Chat Completions they take temperature=0 and tool calls only when reasoning effort is
"none" (OpenAI model pages). gpt-4.1 takes no reasoning setting at all.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Awaitable, Callable

import httpx
from langchain_openai import ChatOpenAI

from medmind import llm_trace
from medmind.models.parameters import is_reasoning_model, model_parameters  # noqa: F401 - also imported from here
from medmind.privacy import PrivateAsyncClient, PrivateClient

try:
    from langchain_core.callbacks import BaseCallbackHandler
except ImportError:                                            # offline stand-ins: calls are simply not traced
    BaseCallbackHandler = None


logger = logging.getLogger("uvicorn.error")


def _number(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, default))
    except ValueError:
        return default
    return value if value >= 0 else default


DEFAULT_CONNECT_TIMEOUT = 5.0                  # measured: a TCP + TLS handshake from the target machine intermittently takes more than 3 s
DEFAULT_CONNECT_RETRIES = 0                    # a connect retry is opt-in (<PREFIX>_CONNECT_RETRIES=1) until it is measured to help
WARMUP_RETRY_SECONDS = 5.0                     # after a failed warm-up the next one comes this soon, not after the whole interval


class ConnectTimeoutTransport(httpx.AsyncHTTPTransport):
    """The openai and groq SDKs put a timeout on EVERY request and it replaces the one of the HTTP client, so a connect timeout set on
    the client is not the one that is used. The connect timeout (TCP and TLS) is applied here, whatever the SDK sends. The overall
    understanding deadline and the planner budgets still bound every turn: this only decides how long a connection may take to open."""

    def __init__(self, *, connect_timeout: float, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.connect_timeout = connect_timeout

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        timeout = dict(request.extensions.get("timeout") or {})
        timeout["connect"] = self.connect_timeout
        request.extensions["timeout"] = timeout
        return await super().handle_async_request(request)


def warmup_timeout(prefix: str) -> float:
    """How long a warm-up may take (it opens the connection the next turns reuse): <PREFIX>_WARMUP_TIMEOUT, 10 s."""
    return _number(f"{prefix}_WARMUP_TIMEOUT", 10.0) or 10.0


def http_settings(prefix: str, *, timeout: float, connect_timeout: float = DEFAULT_CONNECT_TIMEOUT, retries: int = DEFAULT_CONNECT_RETRIES,
                  keepalive_expiry: float = 120.0) -> dict[str, Any]:
    """Connection settings of one model provider, from <prefix>_CONNECT_TIMEOUT, <prefix>_CONNECT_RETRIES, <prefix>_KEEPALIVE_EXPIRY.
    ``timeout`` is the read timeout of a call (the provider's own budget); the connect timeout is independent of it and enforced in
    the transport. Only connection ESTABLISHMENT is retried: a request that was sent is never re-sent."""
    connect = _number(f"{prefix}_CONNECT_TIMEOUT", connect_timeout) or connect_timeout
    retries = int(_number(f"{prefix}_CONNECT_RETRIES", retries))
    expiry = _number(f"{prefix}_KEEPALIVE_EXPIRY", keepalive_expiry)
    logger.info("model_connection provider=%s connect_s=%g read_s=%g connect_retries=%d keepalive_expiry_s=%g",
                prefix, connect, timeout, retries, expiry)
    return {
        "timeout": httpx.Timeout(timeout, connect=connect),
        "transport": ConnectTimeoutTransport(
            connect_timeout=connect, retries=retries,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=expiry)),
    }


def build_qwen_http_client(*, timeout: float, event_hooks: dict[str, list] | None = None) -> httpx.AsyncClient:
    """The one Groq connection: reused between turns (long keep-alive), private (no patient identifier leaves)."""
    return PrivateAsyncClient(event_hooks=event_hooks, **http_settings("QWEN", timeout=timeout))


def start_keepalive(warm: Callable[[], Awaitable[Any]], interval: float, name: str, *, warmed: bool = True) -> asyncio.Task:
    """Calls ``warm`` every ``interval`` seconds so the next patient message finds an open connection; after a failed (or refused) warm-up
    the next one comes after WARMUP_RETRY_SECONDS at most. ``warmed=False`` says the warm-up made just before starting it failed: the first
    call then comes after WARMUP_RETRY_SECONDS too, not after a whole interval. Never raises."""
    async def loop() -> None:
        pause = interval if warmed else min(interval, WARMUP_RETRY_SECONDS)
        while True:
            await asyncio.sleep(pause)
            try:
                ok = await warm()
                pause = interval if ok is not False else min(interval, WARMUP_RETRY_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.info("model_keepalive name=%s status=failed error_type=%s", name, type(exc).__name__)
                pause = min(interval, WARMUP_RETRY_SECONDS)
    return asyncio.get_running_loop().create_task(loop(), name=f"keepalive-{name}")


async def stop_keepalive(task: asyncio.Task | None) -> None:
    """Folder 09: stops a keep-alive task from ``start_keepalive`` and waits for it to end (never raises). The application's shutdown
    calls it for each one BEFORE closing the clients they warm; before, both tasks outlived every shutdown."""
    if task is None or task.done():
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):  # noqa: BLE001 - shutdown only
        pass


async def warm_chat_model(model: Any) -> bool:
    """Opens the GPT connection (a model lookup, no completion), so that the first fallback does not pay for the handshake."""
    client = getattr(model, "root_async_client", None)
    if client is None:
        return False
    limit = warmup_timeout("GPT")
    try:
        await asyncio.wait_for(client.models.retrieve(getattr(model, "model_name", None) or "gpt-4.1", timeout=limit), timeout=limit)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("gpt_planner_warmup status=failed error_type=%s", type(exc).__name__)
        return False


def _trace_handler(name: str) -> Any:
    """Records model, latency, tokens and finish reason of each call. It never reads the prompt or the answer's text."""

    class ModelTrace(BaseCallbackHandler):
        run_inline = True

        def __init__(self) -> None:
            self.started: dict[Any, float] = {}

        def _start(self, run_id: Any) -> None:
            if len(self.started) > 200:                        # cancelled calls report no end
                self.started.clear()
            self.started[run_id] = time.perf_counter()

        def _elapsed(self, run_id: Any) -> float | None:
            began = self.started.pop(run_id, None)
            return None if began is None else (time.perf_counter() - began) * 1000

        def on_chat_model_start(self, serialized, messages, *, run_id=None, **kwargs):
            self._start(run_id)

        def on_llm_end(self, response, *, run_id=None, **kwargs):
            usage = (getattr(response, "llm_output", None) or {}).get("token_usage") or {}
            try:
                reason = (response.generations[0][0].generation_info or {}).get("finish_reason")
            except (AttributeError, IndexError, TypeError):
                reason = None
            llm_trace.record("chat_model", model=name, status="answered", latency_ms=self._elapsed(run_id),
                             prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
                             finish_reason=reason)

        def on_llm_error(self, error, *, run_id=None, **kwargs):
            llm_trace.record("chat_model", model=name, status="failed", reason=type(error).__name__,
                             latency_ms=self._elapsed(run_id))

    return ModelTrace()


def build_chat_model(name: str, *, timeout: float = 60, **extra: Any) -> ChatOpenAI:
    if BaseCallbackHandler is not None:
        extra.setdefault("callbacks", [_trace_handler(name)])
    return ChatOpenAI(
        http_async_client=PrivateAsyncClient(**http_settings("GPT", timeout=timeout)),
        http_client=PrivateClient(timeout=timeout),
        **model_parameters(name, timeout=timeout),
        **extra,
    )
