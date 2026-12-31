"""
The read-only public catalog for one turn: the planner first, one MCP connection only when a search needs it.

Folder 07B-2: moved here unchanged from app/api/routers/global_ai.py (see docs/FOLDER_07B2_GLOBAL_ENGINE.md).
"""
from __future__ import annotations

import logging
from typing import Any
from medmind.core.mcp_access import global_executor, mcp_url
from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan, GlobalDiscoveryPlanner
from medmind.engine.discovery.search.service import GlobalDiscoveryResult, GlobalDiscoveryService
from medmind.engine.discovery.session.context import GlobalSearchCriteria
from medmind.engine.discovery.session.line import LineExecutor
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.mcp_credentials import McpCredentialError

logger = logging.getLogger(__name__)


class LazyGlobalDiscoveryService:
    """
    Plan first; connect to MCP only when
    actual provider discovery is required.

    Preserves search() and search_plan().
    """

    def __init__(
        self,
        *,
        planner: GlobalDiscoveryPlanner,
    ) -> None:
        self.planner = planner
        self.line = None                    # session.line.ProviderLine: every catalog call of the turn is kept to that provider

    async def search(
        self,
        message: str,
    ) -> GlobalDiscoveryResult:

        plan = await self.planner.plan(message)

        return await self.search_plan(plan)

    async def search_plan(
        self,
        plan: GlobalDiscoveryPlan,
        *,
        criteria: GlobalSearchCriteria | None = None,
        selection: Any = None,
    ) -> GlobalDiscoveryResult:

        # No MCP needed for clarification.
        if plan.action == "clarify":
            return GlobalDiscoveryResult(
                plan=plan,
                providers=[],
                applied_filters=(),
                pending_filters=(),
            )

        service = await self.connect()

        if criteria is None:
            return await service.search_plan(plan)

        if selection is not None:
            # Stage 3E: the doctor search kept to the doctor, branch and service chosen inside the provider
            return await service.search_plan(plan, criteria=criteria, selection=selection)

        return await service.search_plan(
            plan,
            criteria=criteria,
        )

    # Stage 3D: the services of the chosen provider (provider-scoped search_global_services), through the same public MCP connection
    async def provider_services(self, **arguments):
        return await (await self.connect()).provider_services(**arguments)

    # Folder 08 (WP1): the public catalog rows a laboratory test the patient named is recognized from
    async def lab_test_rows(self, queries):
        return await (await self.connect()).lab_test_rows(queries)

    # what kind of service the patient named is, who offers it, and whether a doctor can be booked for it
    async def procedures(self, term, **arguments):
        return await (await self.connect()).procedures(term, **arguments)

    # the doctors of a specialty (or of one place), as a list: no times
    async def doctors_of(self, **arguments):
        return await (await self.connect()).doctors_of(**arguments)

    async def other_offerers(self, term, **arguments):
        return await (await self.connect()).other_offerers(term, **arguments)

    async def search_offering(self, plan, criteria, **arguments):
        return await (await self.connect()).search_offering(plan, criteria, **arguments)

    # Stage 3E: the active branches of the chosen provider (list_global_provider_branches, read-only public data)
    async def provider_branches(self, **arguments):
        return await (await self.connect()).provider_branches(**arguments)

    # Stage 3F-lab: one laboratory branch's free times on one day (search_global_lab_slots, read-only public data)
    async def lab_slots(self, **arguments):
        return await (await self.connect()).lab_slots(**arguments)

    # the free times read again: one doctor's (a picked time), some laboratory branches' (which can be booked, and when)
    async def one_reading(self, plan, criteria, **arguments):
        return await (await self.connect()).one_reading(plan, criteria, **arguments)

    async def free_times(self, **arguments):
        return await (await self.connect()).free_times(**arguments)

    async def lab_day(self, branches, **arguments):
        return await (await self.connect()).lab_day(branches, **arguments)

    async def lab_next_days(self, branches, **arguments):
        return await (await self.connect()).lab_next_days(branches, **arguments)

    # p50: information answers (provider-scoped doctor offerings, the public provider list), read-only public data
    async def provider_doctors(self, **arguments):
        return await (await self.connect()).provider_doctors(**arguments)

    # Folder 21 Gate 1: the public doctor rows a name fits
    async def doctors_called(self, name):
        return await (await self.connect()).doctors_called(name)

    async def public_providers(self, **arguments):
        return await (await self.connect()).public_providers(**arguments)

    async def connect(self) -> GlobalDiscoveryService:
        """The public catalog on the process's one Global MCP session (medmind.core.mcp_access); 503 when it cannot be reached."""
        connected = self.__dict__.get("_connected")
        if connected is None:
            connected = self.__dict__["_connected"] = await self._connect()
        return connected

    async def _connect(self) -> GlobalDiscoveryService:
        try:
            executor = await global_executor()
        except Exception as exc:
            if isinstance(exc, McpCredentialError):
                logger.error("global_mcp_credentials_unavailable")
            else:
                logger.exception("global_mcp_connection_failed")
            raise TurnRefused(status_code=503, detail="Global discovery is unavailable.") from exc
        if self.line is not None:
            executor = LineExecutor(executor, self.line)
        discovery = GlobalDiscoveryService(planner=self.planner, executor=executor)
        discovery.catalog_key = "mcp:" + mcp_url() + (f"|provider:{self.line.provider_id}" if self.line is not None else "")     # one specialty snapshot per catalog
        return discovery


def discovery_service(qwen: Any, fallback_model: Any) -> LazyGlobalDiscoveryService:
    """The turn's catalog with its planner: Qwen first, the GPT fallback created at start-up (PLANNER_FALLBACK_MODEL). 503 when
    neither model exists. Moved from the router's get_global_discovery_service."""
    if qwen is None and fallback_model is None:
        raise TurnRefused(
            status_code=503,
            detail="Global AI is not ready.",
        )

    return LazyGlobalDiscoveryService(
        planner=GlobalDiscoveryPlanner(
            qwen,
            fallback_model=fallback_model,
        ),
    )
