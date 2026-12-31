"""Which MCP tools a conversation may use.

Provider conversations: the read-only catalog tools the language model may call, narrowed to the tenant's capabilities.
Global conversations: exactly the public Global tools, in an executor that never holds a tenant-scoped tool.
Both fail closed: a tool that should exist and does not stops the service instead of being skipped.
"""
from __future__ import annotations

from collections.abc import Iterable

from medmind.core.tool_catalog import GLOBAL_TOOL_NAMES, LLM_READ_TOOLS
from medmind.core.tool_executor import MCPToolExecutor
from medmind.tenancy.capabilities import Capability
from medmind.tenancy.context import TenantContext, require_scope

READ_TOOL_CAPABILITIES: dict[str, Capability] = {
    "get_provider_info": Capability.PROVIDER_INFO,
    "list_specialties": Capability.SPECIALTY_SEARCH,
    "list_doctors": Capability.DOCTOR_SEARCH,
    "list_services": Capability.SERVICE_SEARCH,
    "list_available_slots": Capability.APPOINTMENT_AVAILABLE_SLOTS,
}
if frozenset(READ_TOOL_CAPABILITIES) != LLM_READ_TOOLS:      # the catalog and the policy must describe the same tools
    raise RuntimeError("core.tools.READ_TOOL_CAPABILITIES and core.tool_catalog.LLM_READ_TOOLS differ")


def select_read_tools(tools: Iterable, *, tenant_context: TenantContext | None = None) -> list:
    """The read-only MCP tools exposed to the model: all of them without a TenantContext (unit tests and development only; production
    and staging refuse it), otherwise only those the tenant's capabilities allow."""
    available = {tool.name: tool for tool in tools}
    if require_scope(tenant_context) is None:
        allowed = set(READ_TOOL_CAPABILITIES)
    else:
        allowed = {name for name, capability in READ_TOOL_CAPABILITIES.items() if tenant_context.allows(capability)}

    missing = allowed - available.keys()
    if missing:
        raise RuntimeError("Missing MCP tools: " + ", ".join(sorted(missing)))
    return [available[name] for name in READ_TOOL_CAPABILITIES if name in allowed]


def select_global_tools(tools: Iterable) -> list:
    """Only the approved public Global tools. Fails closed when one is missing or listed twice."""
    available: dict[str, object] = {}
    for tool in tools:
        if tool.name in available:
            raise RuntimeError(f"Duplicate MCP tool: {tool.name}")
        available[tool.name] = tool

    missing = GLOBAL_TOOL_NAMES - available.keys()
    if missing:
        raise RuntimeError("Missing global MCP tools: " + ", ".join(sorted(missing)))
    return [available[name] for name in sorted(GLOBAL_TOOL_NAMES)]


def build_global_tool_executor(all_tools: Iterable) -> MCPToolExecutor:
    """Global conversations must never receive the full tenant-scoped MCP tool collection."""
    return MCPToolExecutor(select_global_tools(all_tools), raise_read_errors=True)
