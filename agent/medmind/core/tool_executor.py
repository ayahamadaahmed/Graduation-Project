from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from medmind.core import tool_trace
from medmind.core.mcp_reconnect import MCPConnectionLostError, connection_lost, tool_map
from medmind.core.phone_tool_adapters import answer_locally, lookup_booking_by_phone, remap_to_phone_tools
from medmind.core.tool_catalog import CACHEABLE_TOOLS, PATIENT_BOUND_TOOLS, PUBLIC_ARGUMENT_TOOLS, READ_TOOLS, REPLAY_SAFE_TOOLS
from medmind.core.tool_errors import MCPToolError, classify_tool_error_text
from medmind.core.tool_result_parser import parse_mcp_result
from medmind.entity_ids import to_wire

logger = logging.getLogger("uvicorn.error")

# The credential of the verified phone reaches a patient-bound tool ONLY through this reserved argument, passed by the agent's own
# code. It is taken off the call before anything else; a ``patient_credential`` that arrives among the ordinary arguments (from a
# model plan, say) is discarded, so no text a patient or a model produces can ever choose whose records a tool opens.
_CREDENTIAL_ARGUMENT = "_patient_credential"
_TOOL_CREDENTIAL_PARAMETER = "patient_credential"


class MCPToolTimeoutError(RuntimeError):
    """Raised when an MCP tool invocation exceeds the MedMind outer safety timeout. For a WRITE tool this means the outcome is
    unknown: the caller must ask the backend what happened, never say that nothing was done."""

    def __init__(self, *, tool_name: str, timeout_seconds: float) -> None:
        self.tool_name = tool_name
        self.timeout_seconds = timeout_seconds
        super().__init__(f"MCP tool timed out: {tool_name}")


def _raw_text(result: Any) -> str | None:
    """The text of a result that is ONE text block (how an MCP tool reports an error), else None."""
    if isinstance(result, list) and len(result) == 1 and isinstance(result[0], dict) and isinstance(result[0].get("text"), str):
        return result[0]["text"]
    return None


class MCPToolExecutor:
    """
    Small wrapper around MCP tools.

    Workflow code never needs to know LangChain's tool message format.
    """

    def __init__(self, tools, *, timeout_seconds: float = 35.0, session=None, raise_read_errors: bool = False, cache=None) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than 0")
        self._tools = {tool.name: tool for tool in tools}
        # the McpSessionHolder of this tenant's persistent session (None: no reconnection)
        self._session = session
        self._raise_read_errors = raise_read_errors
        self.cache = cache                                    # core.catalog_cache.CatalogCache of this executor's own scope, or None
        self._timeout_seconds = float(timeout_seconds)

    def has(self, name: str) -> bool:
        return name in self._tools

    async def call(self, name: str, *, _fresh: bool = False, **kwargs) -> Any:
        """A catalog read may come from the cache of this scope; ``_fresh``: it must be read now (a check before a booking)."""
        if self.cache is None or _fresh or name not in CACHEABLE_TOOLS or kwargs.get(_CREDENTIAL_ARGUMENT) or kwargs.get(_TOOL_CREDENTIAL_PARAMETER):
            return await self._call_live(name, **kwargs)
        return await self.cache.read(name, kwargs, lambda: self._call_live(name, **kwargs))

    async def _call_live(self, name: str, **kwargs) -> Any:
        """
        A call whose MCP session was lost (the MCP server restarted) reconnects (bounded) and, ONLY for a read-only catalog tool, is
        made once more on the new session; any other tool (a booking, cancellation, patient write or verification code) is never sent
        again: MCPConnectionLostError (the next call uses the new session).
        """
        generation = self._session.generation if self._session is not None else None
        original = dict(kwargs)
        try:
            return await self._call_once(name, **kwargs)
        except MCPConnectionLostError:
            raise
        except Exception as exc:
            lost, sent = connection_lost(exc)
            if not lost or self._session is None:
                raise
            recovered = await self._session.reconnect(seen_generation=generation)
            if recovered:
                self._tools = tool_map(self._session.tools)
            replay = recovered and name in REPLAY_SAFE_TOOLS
            logger.warning("mcp_session_lost tool=%s recovered=%s replayed=%s", name, recovered, replay)
            if replay:
                return await self._call_once(name, **original)          # a read: once more, on the new session
            raise MCPConnectionLostError(name, recovered=recovered, request_sent=sent) from exc

    async def preflight(self, required: str, *, probe: str = "list_services", probe_arguments: dict | None = None) -> bool:
        """
        Before a verification code is requested for a booking: is the tool that will WRITE it there, and does this tenant's MCP session
        answer? True only when ``required`` is one of the tools the server listed for this session and a read-only probe (a catalog
        read of this tenant, through the same executor, credentials and allow-lists; a lost session is reconnected by it) succeeds. It
        checks availability only: the write itself still goes through every backend check.
        """
        if required not in self._tools:
            logger.warning("mcp_preflight_failed reason=tool_not_listed")
            return False
        if probe in self._tools:
            try:
                answer = await self.call(probe, _fresh=True, **(probe_arguments or {}))
                error = classify_tool_error_text(_raw_text(answer) if isinstance(answer, list) else answer)
                if error is not None and (error.retryable or error.http_status in (401, 403)):
                    logger.warning("mcp_preflight_failed reason=probe_error_answer")
                    return False
            except Exception as exc:  # noqa: BLE001 - not available now; the patient gets a fixed, safe answer
                logger.warning("mcp_preflight_failed reason=probe_failed error=%s", type(exc).__name__)
                return False
            if required not in self._tools:            # the probe may have reconnected to a server without it
                logger.warning("mcp_preflight_failed reason=tool_not_listed_after_reconnect")
                return False
        return True

    async def _call_once(self, name: str, **kwargs) -> Any:
        credential = kwargs.pop(_CREDENTIAL_ARGUMENT, None)
        kwargs.pop(_TOOL_CREDENTIAL_PARAMETER, None)

        handled, local_result = answer_locally(name, kwargs)
        if handled:
            return local_result
        if name == "lookup_booking":
            return await lookup_booking_by_phone(self.call, kwargs, credential)

        name, kwargs = remap_to_phone_tools(name, kwargs)
        if credential and name in PATIENT_BOUND_TOOLS:
            kwargs[_TOOL_CREDENTIAL_PARAMETER] = credential

        tool = self._tools.get(name)
        if tool is None:
            raise RuntimeError(f"MCP tool not found: {name}")

        started = time.perf_counter()
        traced_arguments = dict(kwargs) if name in PUBLIC_ARGUMENT_TOOLS else None          # test evidence only (core.tool_trace)

        try:
            result = await asyncio.wait_for(tool.ainvoke(to_wire(kwargs)), timeout=self._timeout_seconds)
            invoked = time.perf_counter()
            parsed = parse_mcp_result(result)
            # The transport worked, but the TOOL may have failed: an error comes back as one text block that starts with "Error".
            tool_error = classify_tool_error_text(_raw_text(result))
            total_ms = (time.perf_counter() - started) * 1000

            tool_trace.record(name, status="ok" if tool_error is None else "tool_error", ms=total_ms, arguments=traced_arguments,
                              reason=None if tool_error is None else tool_error.reason,
                              http_status=None if tool_error is None else tool_error.http_status)
            if tool_error is None:
                logger.info("mcp_tool_timing tool=%s invoke_ms=%.2f parse_ms=%.2f total_ms=%.2f status=success", name,
                            (invoked - started) * 1000, (time.perf_counter() - invoked) * 1000, total_ms)
            else:
                logger.warning("mcp_tool_timing tool=%s invoke_ms=%.2f total_ms=%.2f status=tool_error transport=ok reason=%s "
                               "http_status=%s error_code=%s", name, (invoked - started) * 1000, total_ms, tool_error.reason,
                               tool_error.http_status, tool_error.code)

            if (tool_error is not None and self._raise_read_errors and name in READ_TOOLS
                    and (tool_error.retryable or tool_error.http_status in (401, 403))):
                # the service is down or slow, or refused the credential. A refusal of the request itself (404, 409, 422) stays an
                # ordinary answer: the workflow that asked knows what it means.
                raise MCPToolError(tool_error)
            return parsed

        except MCPToolError:
            raise
        except asyncio.TimeoutError as exc:
            total_ms = (time.perf_counter() - started) * 1000
            tool_trace.record(name, status="timeout", ms=total_ms, arguments=traced_arguments)
            logger.warning("mcp_tool_timing tool=%s total_ms=%.2f status=timeout timeout_seconds=%.2f", name, total_ms,
                           self._timeout_seconds)
            raise MCPToolTimeoutError(tool_name=name, timeout_seconds=self._timeout_seconds) from exc
        except Exception as exc:
            total_ms = (time.perf_counter() - started) * 1000
            tool_trace.record(name, status="error", ms=total_ms, arguments=traced_arguments, reason=type(exc).__name__)
            logger.error("mcp_tool_timing tool=%s total_ms=%.2f status=error error_type=%s", name, total_ms, type(exc).__name__)
            raise
