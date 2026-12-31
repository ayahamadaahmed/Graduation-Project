"""Credentials the MedMind agent presents to the MCP server (P2-05).

The MCP server requires ``Authorization: Bearer <token>`` on every request. The agent mints a short-lived token for the tenant
it is serving. The token names the caller, the scopes and an explicit tenant allow-list; it is signed with HS256 and the
secret ``MCP_JWT_SECRET_KEY``, which is DIFFERENT from the backend staff and service secrets.

Environment (read at call time, never logged):
    MCP_JWT_SECRET_KEY   required unless MCP_AUTH_MODE=disabled (at least 32 bytes)
    MCP_AUTH_MODE        required (default) or disabled; the MCP server accepts "disabled" only when APP_ENV=test
    MCP_JWT_ISSUER       default "medmind-agent"
    MCP_JWT_AUDIENCE     default "medmind-mcp"

The token format is the contract of mcp_server/mcp_auth.py; a test mints with this module and verifies with that one.
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import jwt

ALGORITHM = "HS256"
PRINCIPAL = "mcp_client"
GLOBAL_TENANT_SENTINEL = "__global__"
MIN_SECRET_BYTES = 32
MAX_MINUTES = 60

TENANT_SCOPES = (
    "catalog:read",
    "patients:resolve",
    "patients:read",
    "patients:write",
    "patients:verify",
    "booking:read",
    "booking:write",
)
GLOBAL_SCOPES = ("global:read",)

_TENANT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class McpCredentialError(RuntimeError):
    """The agent cannot present a credential to the MCP server (missing or unusable configuration)."""


def mcp_auth_headers(tenant_id: str | None, *, minutes: int = 50) -> dict[str, str]:
    """Headers that authenticate the agent to the MCP server for ``tenant_id`` (or for global discovery when it is None).

    Returns {} only when MCP_AUTH_MODE=disabled. Raises McpCredentialError when the secret is missing or too short: the agent
    must never call the MCP server without a credential in required mode."""
    if os.getenv("MCP_AUTH_MODE", "required").strip().lower() == "disabled":
        return {}

    secret = (os.getenv("MCP_JWT_SECRET_KEY") or "").strip()
    if len(secret.encode("utf-8")) < MIN_SECRET_BYTES:
        raise McpCredentialError("MCP_JWT_SECRET_KEY is not configured (at least 32 bytes are required).")
    if not 0 < minutes <= MAX_MINUTES:
        raise McpCredentialError("The MCP token lifetime is out of range.")

    if tenant_id is None:
        tenants, scopes = [GLOBAL_TENANT_SENTINEL], list(GLOBAL_SCOPES)
    else:
        tenant = tenant_id.strip()
        if not _TENANT_PATTERN.match(tenant):
            raise McpCredentialError("The tenant key is not valid.")
        tenants, scopes = [tenant], list(TENANT_SCOPES)

    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": "mcp:medmind-agent",
            "principal": PRINCIPAL,
            "scopes": sorted(scopes),
            "tenants": tenants,
            "iss": os.getenv("MCP_JWT_ISSUER", "medmind-agent"),
            "aud": os.getenv("MCP_JWT_AUDIENCE", "medmind-mcp"),
            "jti": str(uuid4()),
            "iat": now,
            "exp": now + timedelta(minutes=minutes),
        },
        secret,
        algorithm=ALGORITHM,
    )
    return {"Authorization": f"Bearer {token}"}


class McpTokenAuth(httpx.Auth):
    """httpx authentication that puts a FRESH MCP token on every request.

    The agent keeps one MCP session open for the lifetime of a tenant service, so a token fixed at connection time would expire
    while the session is still in use. This class mints a new token shortly before the old one expires and reuses it in between.
    Pass it as the ``auth`` entry of the MultiServerMCPClient connection.

    In MCP_AUTH_MODE=disabled it adds nothing. In required mode a missing or short secret raises McpCredentialError on the first
    request: the agent never talks to the MCP server without a credential."""

    requires_request_body = False
    requires_response_body = False

    def __init__(self, tenant_id: str | None, *, minutes: int = 50, refresh_before_minutes: int = 10) -> None:
        if not 0 < refresh_before_minutes < minutes <= MAX_MINUTES:
            raise McpCredentialError("The MCP token refresh settings are out of range.")
        self._tenant_id = tenant_id
        self._minutes = minutes
        self._refresh_after_seconds = (minutes - refresh_before_minutes) * 60
        self._headers: dict[str, str] | None = None
        self._refresh_at = 0.0

    def _current_headers(self) -> dict[str, str]:
        now = time.monotonic()
        if self._headers is None or now >= self._refresh_at:
            headers = mcp_auth_headers(self._tenant_id, minutes=self._minutes)
            if not headers:                      # authentication disabled (test environment): nothing to cache
                return {}
            self._headers = headers
            self._refresh_at = now + self._refresh_after_seconds
        return self._headers

    def auth_flow(self, request: httpx.Request):
        for name, value in self._current_headers().items():
            request.headers[name] = value
        yield request