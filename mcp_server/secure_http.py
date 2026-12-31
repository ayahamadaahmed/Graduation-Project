"""The ONE way to run the MCP server over HTTP: the Streamable HTTP application behind the authentication guard.

    python -m mcp_server.http_server

Starting the server without the guard is not possible through this module. In ``MCP_AUTH_MODE=disabled`` (allowed only when
APP_ENV=test) the guard is a pass-through and a warning is logged."""
from __future__ import annotations

import logging

from mcp_server.config import get_mcp_settings
from mcp_server.mcp_http_guard import McpAuthMiddleware, assert_settings

logger = logging.getLogger("uvicorn.error")


def build_secure_app(settings=None):
    """The MCP ASGI application wrapped by the authentication guard. Refuses to build on an unsafe configuration."""
    from mcp_server.server import mcp

    settings = settings or get_mcp_settings()
    assert_settings(settings)
    if settings.auth_mode == "disabled":
        logger.warning("MCP authentication is DISABLED (test environment only)")
    # Folder 09: a FRESH session manager for every application built here. FastMCP keeps one StreamableHTTPSessionManager per server
    # object and its run() may be called only once, so a second start in the same process (a test runner that starts the app again,
    # an in-process restart) failed with "StreamableHTTPSessionManager .run() can only be called once per instance".
    if hasattr(mcp, "_session_manager"):
        mcp._session_manager = None
    return McpAuthMiddleware(mcp.streamable_http_app(), settings)


def run_secure_http() -> None:
    import uvicorn

    from mcp_server.server import mcp

    settings = get_mcp_settings()
    app = build_secure_app(settings)
    uvicorn.run(app, host=mcp.settings.host, port=mcp.settings.port, log_level="info")