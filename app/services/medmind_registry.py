from __future__ import annotations

import asyncio
import logging
import time

from medmind.engine.access import ProviderAccess
from medmind.tenancy.context import TenantContext


# ============================================================
# LOGGER
# ============================================================

logger = logging.getLogger(
    "uvicorn.error"
)


# ============================================================
# SERVICE REGISTRY
# ============================================================

class MedMindServiceRegistry:
    """
    One ``ProviderAccess`` per tenant: its MCP session with that tenant's credentials, and the store of its open booking steps.
    Nothing is shared between two tenants.
    """

    def __init__(self) -> None:
        self._services: dict[str, ProviderAccess] = {}
        self._lock = asyncio.Lock()

    @staticmethod
    def _validate_cached_context(
        service: ProviderAccess,
        requested_context: TenantContext | None,
    ) -> None:

        # Legacy callers that do not supply a context
        # keep their current behavior.
        if requested_context is None:
            return

        cached_context = getattr(
            service,
            "tenant_context",
            None,
        )

        # A production request must never reuse a
        # legacy cached service with no tenant context.
        if cached_context is None:
            raise RuntimeError(
                "Cached ProviderAccess is missing "
                "tenant context."
            )

        # These fields define the security/business
        # identity of the tenant service.
        if (
            cached_context.tenant_id
            != requested_context.tenant_id
            or cached_context.provider_id
            != requested_context.provider_id
            or cached_context.provider_type
            != requested_context.provider_type
            or cached_context.capabilities.enabled
            != requested_context.capabilities.enabled
        ):
            raise RuntimeError(
                "Cached ProviderAccess tenant context "
                "does not match requested tenant context."
            )
    
    async def get(
        self,
        *,
        tenant_id: str,
        tenant_context: TenantContext | None = None,
    ) -> ProviderAccess:

        if (
            tenant_context is not None
            and tenant_context.tenant_id != tenant_id
        ):
            raise ValueError(
                "tenant_context tenant_id does not match "
                "registry tenant_id"
            )

        total_started = (
            time.perf_counter()
        )

        # ====================================================
        # FAST PATH
        # ====================================================

        existing = (
            self._services.get(
                tenant_id
            )
        )

        if existing is not None:

            self._validate_cached_context(
                existing,
                tenant_context,
            )

            total_ms = (
                time.perf_counter()
                - total_started
            ) * 1000

            logger.info(
                "medmind_registry_timing "
                "cached=True "
                "lock_wait_ms=0.00 "
                "service_create_ms=0.00 "
                "total_ms=%.2f",
                total_ms,
            )

            return existing
        # ====================================================
        # REGISTRY LOCK
        # ====================================================

        lock_started = (
            time.perf_counter()
        )

        async with self._lock:

            lock_wait_ms = (
                time.perf_counter()
                - lock_started
            ) * 1000

            # ================================================
            # DOUBLE CHECK
            # ================================================

            existing = (
                self._services.get(
                    tenant_id
                )
            )

            if existing is not None:

                self._validate_cached_context(
                    existing,
                    tenant_context,
                )

                total_ms = (
                    time.perf_counter()
                    - total_started
                ) * 1000

                logger.info(
                    "medmind_registry_timing "
                    "cached=True "
                    "lock_wait_ms=%.2f "
                    "service_create_ms=0.00 "
                    "total_ms=%.2f",
                    lock_wait_ms,
                    total_ms,
                )

                return existing

            # ================================================
            # TENANT ACCESS CREATION
            # ================================================

            create_started = (
                time.perf_counter()
            )

            service = await ProviderAccess.create(tenant_id=tenant_id, tenant_context=tenant_context)

            service_create_ms = (
                time.perf_counter()
                - create_started
            ) * 1000

            # ================================================
            # CACHE TENANT SERVICE
            # ================================================

            self._services[
                tenant_id
            ] = service

            total_ms = (
                time.perf_counter()
                - total_started
            ) * 1000

            logger.info(
                "medmind_registry_timing "
                "cached=False "
                "lock_wait_ms=%.2f "
                "service_create_ms=%.2f "
                "total_ms=%.2f",
                lock_wait_ms,
                service_create_ms,
                total_ms,
            )

            return service

    async def close(
        self,
    ) -> None:

        async with self._lock:

            services = list(
                self._services.values()
            )

            self._services.clear()

        if not services:

            logger.info(
                "medmind_registry_closed "
                "service_count=0"
            )

            return

        results = await asyncio.gather(
            *(
                service.close()
                for service in services
            ),
            return_exceptions=True,
        )

        error_count = 0

        for result in results:

            if isinstance(
                result,
                Exception,
            ):

                error_count += 1

                logger.error(
                    "medmind_service_close_failed "
                    "error_type=%s",
                    type(
                        result
                    ).__name__,
                )

        logger.info(
            "medmind_registry_closed "
            "service_count=%s "
            "error_count=%s",
            len(
                services
            ),
            error_count,
        )    