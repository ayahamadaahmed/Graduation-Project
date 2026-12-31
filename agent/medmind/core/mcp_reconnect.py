"""
p110: the provider agent's MCP session survives a restart of the MCP server.

Each tenant's ProviderAccess keeps ONE initialized MCP session for its lifetime (see medmind.engine.access). When the MCP server restarts,
that session is unknown to the new server: every call answers 404 and the client raises McpError("Session terminated") (code 32600);
live 21 Nov 17:08 the lab agent could not send a code until uvicorn was restarted. The holder below opens a NEW session (the same
client: the same URL, tenant header and per-call service token) when a call fails that way, with a bounded number of attempts, a
short backoff, one reconnect at a time and a cool-down after a failed round, so a server that stays down is not hammered.

Safety rules (MCPToolExecutor applies them):
  * only a READ-ONLY catalog tool (REPLAY_SAFE_TOOLS) is called again after a reconnect, once;
  * a booking, cancellation, reschedule, patient write or verification-code call is NEVER sent again automatically: it fails with
    MCPConnectionLostError (the workflow says nothing was done and the patient can try again, on the new session);
  * whether the failed request reached the server at all is kept (request_sent), so a write is never reported as "nothing booked"
    when that cannot be known;
  * timeouts are not reconnects (they keep their own handling); authentication is the client's own, unchanged.
"""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import AsyncExitStack
from typing import Any, Awaitable, Callable

# REPLAY_SAFE_TOOLS, the only tools called again after a reconnect, is listed in medmind.core.tool_catalog

logger = logging.getLogger(__name__)

_SESSION_TERMINATED = 32600
# longer than one tool call may take (MCPToolExecutor's own limit is 35 seconds)
RETIRED_SECONDS = 60.0
# transport failures BEFORE the request reached the server (nothing can have been done)
_NOT_SENT = frozenset({"ConnectError", "ConnectTimeout"})
# the session or stream broke; the request may or may not have reached the server
_UNKNOWN = frozenset({"ClosedResourceError", "BrokenResourceError", "EndOfStream", "RemoteProtocolError", "ReadError", "WriteError",
                      "ReadTimeout", "WriteTimeout"})


class MCPConnectionLostError(RuntimeError):
    """The MCP session broke during this call. The message is fixed (no server detail reaches a patient)."""

    def __init__(self, tool_name: str, *, recovered: bool, request_sent: bool | None) -> None:
        super().__init__("MCP_CONNECTION_LOST: the assistant's tool service was restarted; nothing was sent again.")
        self.tool_name = tool_name
        self.recovered = recovered
        self.request_sent = request_sent


def _chain(exc: BaseException):
    """The exception, its causes and contexts, and the members of exception groups (bounded)."""
    seen, stack = [], [exc]
    while stack and len(seen) < 20:
        item = stack.pop()
        if item is None or any(item is s for s in seen):
            continue
        seen.append(item)
        stack.extend(getattr(item, "exceptions", ()) or ())
        stack.append(item.__cause__)
        stack.append(item.__context__)
    return seen


def connection_lost(exc: BaseException) -> tuple[bool, bool | None]:
    """(lost, request_sent): whether ``exc`` means the MCP session is gone, and whether the request can have reached the server
    (False: certainly not; None: unknown). A tool's own error, a validation error or a timeout is not a lost connection."""
    if isinstance(exc, (asyncio.TimeoutError, asyncio.CancelledError)):
        return False, None
    unknown = False
    for item in _chain(exc):
        name = type(item).__name__
        error = getattr(item, "error", None)
        if name == "McpError" and (getattr(error, "code", None) == _SESSION_TERMINATED
                                   or "session terminated" in str(item).casefold()):
            return True, False                    # the new server never knew the session: the request was not executed
        if name in _NOT_SENT:
            return True, False
        if name in _UNKNOWN:
            unknown = True
    return (True, None) if unknown else (False, None)


class TaskOwnedStack:
    """
    The resources of one MCP session, entered AND left by one dedicated task.

    A streamable-HTTP MCP session holds an anyio task group, which must be left by the task that entered it. It used to be
    entered by whichever task first created the tenant service and left from another one (the registry closes all services
    together at shutdown): that cancelled the task that had opened it (CancelledError at application shutdown).
    """

    def __init__(self) -> None:
        self._close = asyncio.Event()
        self._task: asyncio.Task | None = None

    @classmethod
    async def open(cls, enter: Callable[[AsyncExitStack], Awaitable[Any]]) -> tuple["TaskOwnedStack", Any]:
        """Run ``enter(stack)`` in the owning task; returns (owner, its result). A failure or a cancellation of the caller
        closes what was opened before it is raised."""
        owner = cls()
        ready = asyncio.get_running_loop().create_future()
        owner._task = asyncio.create_task(owner._own(enter, ready), name="medmind-mcp-session")
        try:
            value = await asyncio.shield(ready)
        except BaseException:
            if not ready.done():                          # the caller was cancelled or timed out: stop opening
                owner._task.cancel()
            await asyncio.wait({owner._task})
            if ready.done() and not ready.cancelled():
                ready.exception()                         # seen: no "never retrieved" warning
            raise
        return owner, value

    async def _own(self, enter, ready) -> None:
        try:
            async with AsyncExitStack() as stack:
                value = await enter(stack)
                ready.set_result(value)
                await self._close.wait()
        except BaseException as exc:  # noqa: BLE001 - this task owns the session: its end is reported, not spread
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            if not ready.done():
                ready.set_exception(exc if isinstance(exc, Exception) else ConnectionError("the MCP session could not be opened"))
            else:
                logger.warning("mcp_session_ended error_type=%s", type(exc).__name__)

    async def aclose(self, timeout: float = 5.0) -> None:
        """Safe from any task, any order and more than once."""
        self._close.set()
        task = self._task
        if task is None or task.done():
            return
        done, _ = await asyncio.wait({task}, timeout=timeout)
        if not done:
            task.cancel()
            await asyncio.wait({task}, timeout=timeout)
            logger.warning("mcp_session_close_timeout")


class McpSessionHolder:
    """The tenant's current MCP session and its tools; ``reconnect`` replaces them (bounded, one at a time)."""

    def __init__(self, *, open_session: Callable[[], Awaitable[tuple[AsyncExitStack, list]]], stack: AsyncExitStack, tools: list,
                 attempts: int = 3, backoff: tuple[float, ...] = (0.5, 1.0, 2.0), open_timeout: float = 5.0,
                 cooldown: float = 5.0, clock: Callable[[], float] = time.monotonic, sleep=asyncio.sleep) -> None:
        self._open = open_session
        self._stack = stack
        self.tools = list(tools)
        self.generation = 0
        self._attempts = max(1, min(int(attempts), 5))
        self._backoff = tuple(backoff) or (0.5,)
        self._open_timeout = open_timeout
        self._cooldown = cooldown
        self._clock = clock
        self._sleep = sleep
        self._failed_at: float | None = None
        self._lock = asyncio.Lock()
        self._closed = False
        # the replaced sessions and when: a call may still be waiting on one, so it is closed only when no call can be (RETIRED_SECONDS).
        # Kept here until then, so that the garbage collector never finalizes one in the middle of a request
        self._retired: list[tuple[AsyncExitStack, float]] = []
        self._closing: set[asyncio.Task] = set()

    async def reconnect(self, *, seen_generation: int) -> bool:
        """A new session, unless another caller already made one since ``seen_generation`` (then True at once). False when the
        server could not be reached in the bounded attempts, or inside the cool-down after such a round."""
        async with self._lock:
            if self._closed:
                return False
            if self.generation != seen_generation:
                return True
            if self._failed_at is not None and self._clock() - self._failed_at < self._cooldown:
                return False
            for attempt in range(self._attempts):
                try:
                    # opened in its OWN task (as medmind.engine.access opens the first session inside the creating request): the
                    # session's task group then never belongs to, nor cancels, the patient's request that triggered the reconnect
                    stack, tools = await asyncio.wait_for(asyncio.ensure_future(self._open()), timeout=self._open_timeout)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - the server is not back yet: wait a little, bounded
                    logger.warning("mcp_reconnect_attempt_failed attempt=%d error=%s", attempt + 1, type(exc).__name__)
                    if attempt + 1 < self._attempts:
                        await self._sleep(self._backoff[min(attempt, len(self._backoff) - 1)])
                    continue
                old, self._stack, self.tools = self._stack, stack, list(tools)
                self.generation += 1
                self._failed_at = None
                self._close_retired()
                self._retired.append((old, self._clock()))
                logger.info("mcp_reconnected generation=%d tools=%d", self.generation, len(self.tools))
                return True
            self._failed_at = self._clock()
            logger.error("mcp_reconnect_failed attempts=%d", self._attempts)
            return False

    def _close_retired(self) -> None:
        """Closes, beside the patient's request, the sessions that were replaced long enough ago. Only a TaskOwnedStack: any other
        stack would cancel the task that closes it."""
        now = self._clock()
        done = [old for old, since in self._retired if now - since > RETIRED_SECONDS and isinstance(old, TaskOwnedStack)]
        self._retired = [(old, since) for old, since in self._retired if not any(old is closed for closed in done)]
        for old in done:
            task = asyncio.create_task(old.aclose(), name="medmind-mcp-close-retired")
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    async def aclose(self) -> None:
        """Closes the current session (ProviderAccess.close calls this as it called the stack's aclose)."""
        self._closed = True
        await self._stack.aclose()
        for old, _since in self._retired:              # sessions replaced after an MCP restart: their owners end too
            if isinstance(old, TaskOwnedStack):
                await old.aclose()
        self._retired = []
        if self._closing:
            await asyncio.wait(set(self._closing))


def tool_map(tools: list) -> dict[str, Any]:
    return {tool.name: tool for tool in tools}
