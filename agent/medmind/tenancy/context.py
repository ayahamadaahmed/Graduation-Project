from __future__ import annotations

from dataclasses import dataclass

from .capabilities import (
    Capability,
    TenantCapabilitySet,
)

# A service without a TenantContext is the unit tests' and the developer's unscoped mode: every read tool and every capability is
# allowed. That is never acceptable where real patients are served: in a protected environment (medmind.environment) it fails closed.


class TenantScopeRequired(PermissionError):
    """A request reached a tenant-scoped decision without a TenantContext in an environment that serves real patients."""


def require_scope(tenant_context: "TenantContext | None") -> "TenantContext | None":
    """``tenant_context`` unchanged; raises TenantScopeRequired when it is missing and APP_ENV is production or staging."""
    from medmind.environment import is_protected

    if tenant_context is None and is_protected():          # Folder 08: any APP_ENV that is not development/test is protected
        raise TenantScopeRequired("a tenant context is required in this environment")
    return tenant_context


@dataclass(
    frozen=True,
    slots=True,
)
class TenantContext:
    """
    Runtime identity and capability context for one MedMind tenant.

    Business data does not belong here.

    This object only describes:
    - which tenant is active
    - which provider record owns the request
    - what provider type it represents
    - what capabilities are allowed
    - the provider-local timezone
    """

    tenant_id: str
    provider_id: int
    provider_name: str
    capabilities: TenantCapabilitySet
    timezone: str = "Africa/Cairo"

    @property
    def provider_type(self) -> str:
        return (
            self.capabilities
            .provider_type
            .value
        )

    def allows(
        self,
        capability: Capability | str,
    ) -> bool:
        return self.capabilities.allows(
            capability
        )
