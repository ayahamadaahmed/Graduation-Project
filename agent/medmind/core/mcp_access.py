"""The one way to the MCP server (Component 5): an authenticated session that stays open and is reopened when the server restarts.

  open_mcp(tenant_id)      a provider's session: its token names that tenant only, and every request carries X-Tenant-ID
  open_mcp(None)           the public Global session: its token may read public data only, and of the tools the server lists exactly the
                           approved public ones are kept, also after a reconnection
  global_executor()        the Global executor of this process, opened by the first turn that needs it

Before, every Global turn connected and listed the tools again, and each of its tool calls opened and closed a session of its own; only
the provider agents kept one. The two now share this code: the same token renewal, time limits, error reading and reconnection. What a
session may do is decided by its token on the MCP server, not here.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
import weakref

import httpx
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp.client.streamable_http import create_mcp_http_client

from medmind.core.catalog_cache import PUBLIC, build_catalog_cache
from medmind.core.mcp_reconnect import McpSessionHolder, TaskOwnedStack
from medmind.core.tool_executor import MCPToolExecutor
from medmind.core.tools import select_global_tools
from medmind.mcp_credentials import McpTokenAuth, mcp_auth_headers

logger = logging.getLogger("uvicorn.error")

OPEN_TIMEOUT_SECONDS = 5.0


def mcp_url() -> str:
    return os.getenv("MCP_URL", "http://127.0.0.1:9000/mcp")


# ------------------------------------------------------------------------------------------------ HTTP timing
async def _request_started(request: httpx.Request) -> None:
    if request.method == "POST" and request.url.path.endswith("/mcp"):
        request.extensions["medmind_mcp_started_at"] = time.perf_counter()


async def _response_arrived(response: httpx.Response) -> None:
    started_at = response.request.extensions.get("medmind_mcp_started_at")
    if started_at is not None:
        logger.info("mcp_http_client_timing method=%s path=%s headers_ms=%.2f status_code=%s content_type=%s", response.request.method,
                    response.request.url.path, (time.perf_counter() - started_at) * 1000, response.status_code,
                    response.headers.get("content-type"))


def instrumented_mcp_http_client(headers: dict[str, str] | None = None, timeout: httpx.Timeout | None = None,
                                 auth: httpx.Auth | None = None) -> httpx.AsyncClient:
    client = create_mcp_http_client(headers=headers, timeout=timeout, auth=auth)
    client.event_hooks["request"].append(_request_started)
    client.event_hooks["response"].append(_response_arrived)
    return client


# ------------------------------------------------------------------------------------------------ sessions
async def open_mcp(tenant_id: str | None) -> McpSessionHolder:
    """An initialized session with its tools. The caller closes it (``aclose``)."""
    name = "public" if tenant_id is None else "healthcare"
    client = MultiServerMCPClient({name: {
        "transport": "http", "url": mcp_url(), "headers": {} if tenant_id is None else {"X-Tenant-ID": tenant_id},
        "httpx_client_factory": instrumented_mcp_http_client, "auth": McpTokenAuth(tenant_id)}})

    async def enter(stack):
        session = await stack.enter_async_context(client.session(name))
        tools = await load_mcp_tools(session, callbacks=client.callbacks, tool_interceptors=client.tool_interceptors, server_name=name,
                                     tool_name_prefix=client.tool_name_prefix, handle_tool_errors=client.handle_tool_errors)
        return select_global_tools(tools) if tenant_id is None else tools

    async def open_session():
        return await TaskOwnedStack.open(enter)

    stack, tools = await open_session()
    return McpSessionHolder(open_session=open_session, stack=stack, tools=tools, open_timeout=OPEN_TIMEOUT_SECONDS)


def executor_for(holder: McpSessionHolder, *, scope: str) -> MCPToolExecutor:
    """A failed read is raised, never returned as data, for provider and Global tools alike. ``scope``: whose catalog the session reads (the
    tenant its token names, or PUBLIC); what is kept for one scope is never found by another."""
    return MCPToolExecutor(holder.tools, session=holder, raise_read_errors=True, cache=build_catalog_cache(scope))


class _GlobalAccess:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.holder: McpSessionHolder | None = None
        self.executor: MCPToolExecutor | None = None


# one per event loop: a session belongs to the loop that opened it
_GLOBAL: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _GlobalAccess]" = weakref.WeakKeyDictionary()


async def global_executor() -> MCPToolExecutor:
    """The process's executor for the public read-only tools. Raises when the MCP server cannot be reached; the next turn tries again."""
    access = _GLOBAL.setdefault(asyncio.get_running_loop(), _GlobalAccess())
    if access.executor is not None:
        return access.executor
    async with access.lock:
        if access.executor is None:
            mcp_auth_headers(None)                                  # a missing secret is said as such, before any connection
            holder = await asyncio.wait_for(open_mcp(None), timeout=OPEN_TIMEOUT_SECONDS)
            access.holder, access.executor = holder, executor_for(holder, scope=PUBLIC)
            logger.info("global_mcp_session status=open tools=%d", len(holder.tools))
        return access.executor


async def close_global_mcp() -> None:
    """At application shutdown."""
    access = _GLOBAL.pop(asyncio.get_running_loop(), None)
    if access is not None and access.holder is not None:
        await access.holder.aclose()
