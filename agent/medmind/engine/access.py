"""What one provider gives the Global conversation: its own MCP session (its credentials, its tools only) and the store of its open steps.

It has no planner, prompt, history or replies: the conversation is the Global engine's, the steps are ``engine.operations``."""
from __future__ import annotations

import logging
from typing import Any

from medmind.core.mcp_access import executor_for, open_mcp
from medmind.state.store import build_state_store
from medmind.tenancy.context import TenantContext

logger = logging.getLogger("uvicorn.error")


class ProviderAccess:
    def __init__(self, *, tenant_id: str, tools: Any, state_store: Any, tenant_context: TenantContext | None = None, session: Any = None) -> None:
        if tenant_context is not None and tenant_context.tenant_id != tenant_id:
            raise ValueError("tenant_context does not belong to this tenant")
        self.tenant_id, self.tools, self.state_store, self.tenant_context = tenant_id, tools, state_store, tenant_context
        self._session = session

    @classmethod
    async def create(cls, *, tenant_id: str, tenant_context: TenantContext | None = None) -> "ProviderAccess":
        if not tenant_id:
            raise ValueError("A tenant is required. No provider is chosen by default.")
        session = await open_mcp(tenant_id)
        try:
            return cls(tenant_id=tenant_id, tools=executor_for(session, scope=f"tenant:{tenant_id}"), state_store=build_state_store(), tenant_context=tenant_context, session=session)
        except BaseException:
            await session.aclose()
            raise

    async def session_is_busy(self, session_id: str) -> bool:
        return await self.state_store.is_busy(session_id)

    async def close(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            await session.aclose()
            logger.info("medmind_provider_access_closed tenant_id=%s", self.tenant_id)
