"""MCP authentication tokens (P2-05 minimum).

Every request to the MCP server must carry ``Authorization: Bearer <token>``. The token proves WHICH CALLER (for example the
MedMind agent) is calling, for WHICH TENANTS (an explicit allow-list, never a wildcard) and with WHICH SCOPES. It is signed with
HS256 and a secret that is DIFFERENT from the backend staff and service secrets, and it has its own audience, so a backend token
can never be used on the MCP server or the reverse.

This module has no dependency on the backend ``app`` package: the MCP server is a separate process.
Token values and secrets are never logged and never appear in error messages.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
from jwt import ExpiredSignatureError, InvalidTokenError

ALGORITHM = "HS256"            # fixed: no algorithm negotiation
PRINCIPAL = "mcp_client"
MIN_SECRET_BYTES = 32
GLOBAL_TENANT_SENTINEL = "__global__"   # starts with "_", so it can never match a real tenant key

_TENANT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SCOPE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*:[a-z0-9_]+$")


class McpAuthError(Exception):
    """Authentication or authorization failure with the HTTP status to answer and a stable, non-revealing code."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class McpPrincipal:
    caller: str
    scopes: frozenset[str]
    tenants: frozenset[str]
    token_id: str


def _secret(secret: str | None) -> str:
    if secret is None or len(secret.strip().encode("utf-8")) < MIN_SECRET_BYTES:
        # Misconfiguration: fail closed with 503, never "allow".
        raise McpAuthError(503, "MCP_AUTH_UNAVAILABLE")
    return secret.strip()


def _clean_scopes(scopes) -> list[str]:
    cleaned = sorted({str(s).strip() for s in scopes})
    if not cleaned or not all(_SCOPE_PATTERN.match(s) for s in cleaned):
        raise ValueError("scopes must be a non-empty list of names such as 'booking:read'; wildcards are not allowed.")
    return cleaned


def _clean_tenants(tenants) -> list[str]:
    cleaned = sorted({str(t).strip() for t in tenants})
    if not cleaned or not all(t == GLOBAL_TENANT_SENTINEL or _TENANT_PATTERN.match(t) for t in cleaned):
        raise ValueError("tenants must be a non-empty list of explicit tenant keys; wildcards are not allowed.")
    return cleaned


def create_mcp_token(
    *,
    caller: str,
    scopes,
    tenants,
    secret: str | None,
    issuer: str,
    audience: str,
    minutes: int = 15,
    max_minutes: int = 60,
) -> str:
    """Issue a short-lived MCP token. Used by the agent, by tests and by reviewed scripts; never by an HTTP route."""
    if not caller or not caller.strip():
        raise ValueError("caller is required.")
    if not 0 < minutes <= max_minutes:
        raise ValueError("token lifetime is out of range.")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": "mcp:" + caller.strip(),
        "principal": PRINCIPAL,
        "scopes": _clean_scopes(scopes),
        "tenants": _clean_tenants(tenants),
        "iss": issuer,
        "aud": audience,
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
    }
    return jwt.encode(payload, _secret(secret), algorithm=ALGORITHM)


def decode_mcp_token(
    token: str,
    *,
    secret: str | None,
    issuer: str,
    audience: str,
    max_minutes: int = 60,
) -> McpPrincipal:
    key = _secret(secret)
    try:
        payload = jwt.decode(
            token,
            key,
            algorithms=[ALGORITHM],
            audience=audience,
            issuer=issuer,
            options={"require": ["sub", "principal", "scopes", "tenants", "iss", "aud", "jti", "iat", "exp"]},
        )
        sub = payload["sub"]
        if payload.get("principal") != PRINCIPAL or not isinstance(sub, str) or not sub.startswith("mcp:"):
            raise McpAuthError(401, "INVALID_MCP_TOKEN")
        lifetime = int(payload["exp"]) - int(payload["iat"])
        if lifetime <= 0 or lifetime > max_minutes * 60:
            raise McpAuthError(401, "INVALID_MCP_TOKEN")
        scopes, tenants = payload["scopes"], payload["tenants"]
        if not isinstance(scopes, list) or not isinstance(tenants, list) or not scopes or not tenants:
            raise McpAuthError(401, "INVALID_MCP_TOKEN")
        if not all(isinstance(s, str) and _SCOPE_PATTERN.match(s) for s in scopes):
            raise McpAuthError(401, "INVALID_MCP_TOKEN")
        if not all(isinstance(t, str) and (t == GLOBAL_TENANT_SENTINEL or _TENANT_PATTERN.match(t)) for t in tenants):
            raise McpAuthError(401, "INVALID_MCP_TOKEN")
        return McpPrincipal(caller=sub[4:], scopes=frozenset(scopes), tenants=frozenset(tenants), token_id=str(payload["jti"]))
    except McpAuthError:
        raise
    except ExpiredSignatureError as exc:
        raise McpAuthError(401, "INVALID_MCP_TOKEN") from exc
    except (InvalidTokenError, ValueError, KeyError, TypeError) as exc:
        raise McpAuthError(401, "INVALID_MCP_TOKEN") from exc


def bearer_token(authorization: str | None) -> str | None:
    """The token of an ``Authorization: Bearer <token>`` header, or None."""
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        return None
    return parts[1].strip()


def valid_tenant_key(value: str | None) -> bool:
    return bool(value) and bool(_TENANT_PATTERN.match(value.strip()))