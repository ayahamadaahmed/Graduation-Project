"""HTTP guard of the MCP server (P2-05 minimum).

A pure ASGI middleware placed in front of the Streamable HTTP application. It runs BEFORE any MCP message is processed:

  1. no valid Bearer token                      -> 401 (even ``initialize`` and ``tools/list`` are refused);
  2. for every ``tools/call`` in the request    -> the tool must be known, the token must hold the tool's scope, and a
                                                   tenant-bound tool's ``X-Tenant-ID`` must be inside the token's tenants;
  3. a tool that is not in TOOL_SCOPES          -> 403 (fail closed: a new tool must be registered here deliberately).
  4. a repeated Authorization, X-Tenant-ID, X-Patient-Credential or MCP session header -> 400 (the guard and the MCP
     application could otherwise read different values);
  5. a POST body that is not plain UTF-8 JSON    -> 400 (the MCP application also accepts other encodings, which this guard
     would not be able to inspect).

``MCP_AUTH_MODE=disabled`` is accepted only together with ``APP_ENV=test`` (checked at start-up). Tokens and secrets are never
logged. The guard only reads the request body to find ``tools/call`` messages and replays it unchanged to the MCP application.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from mcp_server.mcp_auth import McpAuthError, McpPrincipal, bearer_token, decode_mcp_token, valid_tenant_key

logger = logging.getLogger("uvicorn.error")

# tool name -> scope required to call it (the names match the backend scopes where one exists)
TOOL_SCOPES: dict[str, str] = {
    # catalog (public data of one tenant)
    "get_provider_info": "catalog:read",
    "list_specialties": "catalog:read",
    "list_doctors": "catalog:read",
    "get_working_hours": "catalog:read",
    "list_services": "catalog:read",
    "list_available_slots": "catalog:read",
    # phone verification by one-time code (F2): a code proves control of a PHONE, nothing more
    "start_patient_verification": "patients:verify",
    "confirm_patient_verification": "patients:verify",
    "revoke_patient_verification": "patients:verify",
    # phone-based bookings: the ONLY patient tools. The national-ID tools of the staff flow (resolve_patient, lookup_patient, update_patient_profile,
    # create_booking, search_patient_bookings, lookup_booking, cancel_booking, reschedule_booking) are NOT registered here, so the guard refuses them.
    "confirm_patient_booking": "booking:write",
    "confirm_patient_lab_booking": "booking:write",   # L-2: one laboratory time with its tests (the same phone credential)
    "get_verified_patient_profile": "booking:read",
    "list_my_bookings": "booking:read",
    "cancel_my_booking": "booking:write",
    "reschedule_my_booking": "booking:write",
    # the patient's own online consultation: open or not, and who consented. A scope of its own: a booking agent's token does not have it. No other Clinical Notes
    # operation is a tool: transcripts, notes, room tokens, consent and approval are refused because they do not exist here
    "start_consultation_verification": "consultation:read",
    "get_my_consultation_status": "consultation:read",
    # global discovery: public data across providers, no tenant
    "list_global_providers": "global:read",
    "search_global_services": "global:read",
    "search_global_doctors": "global:read",
    "search_global_doctor_slots": "global:read",
    "list_global_provider_branches": "global:read",   # Stage 3E: a provider's public branches (read-only)
    "search_global_lab_slots": "global:read",         # Stage 3F-lab: one laboratory branch's free times on one day (read-only)
}
GLOBAL_TOOLS = frozenset(name for name, scope in TOOL_SCOPES.items() if scope == "global:read")

MAX_BODY_BYTES = 1_000_000

# Headers that decide WHO is calling and FOR WHOM. Each may appear once.
SINGLE_HEADERS = frozenset({"authorization", "x-tenant-id", "x-patient-credential", "mcp-session-id"})


def read_headers(raw_headers: Any) -> dict[str, str]:
    """Header names in lower case. Refuses a repeated identity header: this dictionary keeps the LAST value while the MCP
    application reads the FIRST one, so a repeated header would be checked with one tenant and executed with another."""
    headers: dict[str, str] = {}
    for key, value in raw_headers:
        name = key.decode("latin-1").lower()
        if name in SINGLE_HEADERS and name in headers:
            raise McpAuthError(400, "MCP_DUPLICATE_HEADER")
        headers[name] = value.decode("latin-1")
    return headers


def settings_problems(settings: Any) -> list[str]:
    """Problems that must stop the MCP server from starting. Messages never contain secret values."""
    problems: list[str] = []
    if settings.auth_mode == "disabled":
        if str(settings.app_env).lower() != "test":
            problems.append("MCP_AUTH_MODE=disabled is allowed only when APP_ENV=test.")
        return problems
    secret = settings.jwt_secret_key.get_secret_value().strip() if settings.jwt_secret_key is not None else ""
    if len(secret.encode("utf-8")) < 32:
        problems.append("MCP_JWT_SECRET_KEY is required (at least 32 bytes) when MCP authentication is required.")
    if not settings.jwt_issuer or not settings.jwt_audience:
        problems.append("The MCP token issuer and audience must be set.")
    return problems


def assert_settings(settings: Any) -> None:
    problems = settings_problems(settings)
    if problems:
        raise RuntimeError("MCP security configuration refused: " + " ".join(problems))


def authorize_tool_call(principal: McpPrincipal, tool: Any, tenant_header: str | None) -> None:
    """Raise McpAuthError unless this principal may call this tool for this tenant."""
    if not isinstance(tool, str) or tool not in TOOL_SCOPES:
        raise McpAuthError(403, "MCP_TOOL_NOT_AUTHORIZED")
    if TOOL_SCOPES[tool] not in principal.scopes:
        raise McpAuthError(403, "MCP_SCOPE_DENIED")
    if tool in GLOBAL_TOOLS:
        return
    if not valid_tenant_key(tenant_header):
        raise McpAuthError(400, "MCP_TENANT_REQUIRED")
    if tenant_header.strip() not in principal.tenants:
        raise McpAuthError(403, "MCP_TENANT_DENIED")


def _tool_calls(body: bytes) -> list[Any]:
    """Names of every tools/call in a JSON-RPC body (single message or batch). A body this guard cannot read is refused:
    the MCP application parses bytes and also accepts a byte order mark, UTF-16 and UTF-32, so "unreadable here" does not
    mean "nothing can run"."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise McpAuthError(400, "MCP_REQUEST_UNREADABLE") from None
    messages = data if isinstance(data, list) else [data]
    names: list[Any] = []
    for message in messages:
        if isinstance(message, dict) and message.get("method") == "tools/call":
            params = message.get("params")
            names.append(params.get("name") if isinstance(params, dict) else None)
    return names


class McpAuthMiddleware:
    def __init__(self, app: Any, settings: Any) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or self.settings.auth_mode == "disabled":
            await self.app(scope, receive, send)
            return

        try:
            headers = read_headers(scope.get("headers", []))
            token = bearer_token(headers.get("authorization"))
            if token is None:
                raise McpAuthError(401, "MCP_AUTH_REQUIRED")
            principal = decode_mcp_token(
                token,
                secret=self.settings.jwt_secret_key.get_secret_value() if self.settings.jwt_secret_key is not None else None,
                issuer=self.settings.jwt_issuer,
                audience=self.settings.jwt_audience,
                max_minutes=self.settings.token_max_minutes,
            )

            if str(scope.get("method", "")).upper() == "POST":
                body = await self._read_body(receive)
                for tool in _tool_calls(body):
                    authorize_tool_call(principal, tool, headers.get("x-tenant-id"))
                receive = self._replay(body, receive)
        except McpAuthError as error:
            logger.warning("mcp_request_refused code=%s", error.code)
            await self._respond(send, error)
            return

        await self.app(scope, receive, send)

    @staticmethod
    async def _read_body(receive: Any) -> bytes:
        chunks: list[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                raise McpAuthError(413, "MCP_REQUEST_TOO_LARGE")
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        return b"".join(chunks)

    @staticmethod
    def _replay(body: bytes, original_receive: Any) -> Any:
        sent = False

        async def receive() -> dict:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await original_receive()

        return receive

    @staticmethod
    async def _respond(send: Any, error: McpAuthError) -> None:
        payload = json.dumps({"error": {"code": error.code}}).encode("utf-8")
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]
        if error.status == 401:
            headers.append((b"www-authenticate", b"Bearer"))
        await send({"type": "http.response.start", "status": error.status, "headers": headers})
        await send({"type": "http.response.body", "body": payload})
