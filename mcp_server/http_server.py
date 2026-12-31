"""
MedMind MCP Streamable HTTP Server.

Run:

    python -m mcp_server.http_server

Default endpoint:

    http://127.0.0.1:9000/mcp

Every request must carry a valid MCP token (see mcp_server/mcp_auth.py). MCP_AUTH_MODE=disabled is allowed only when
APP_ENV=test.
"""

from mcp_server.server import (
    mcp,
)
from mcp_server.secure_http import (
    run_secure_http,
)


if __name__ == "__main__":
    run_secure_http()