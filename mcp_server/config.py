from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import (
    BaseSettings,
    SettingsConfigDict,
)


class MCPSettings(
    BaseSettings
):
    """
    MCP -> FastAPI Backend configuration.

    Environment variables use the MCP_ prefix.

    Examples:

    MCP_BACKEND_BASE_URL=http://127.0.0.1:8002
    MCP_REQUEST_TIMEOUT=30

    MCP_HOST=127.0.0.1
    MCP_PORT=9000
    MCP_STREAMABLE_HTTP_PATH=/mcp
    """

    # -----------------------------------------
    # Backend
    # -----------------------------------------

    backend_base_url: str = (
        "http://127.0.0.1:8001"
    )

    request_timeout: float = (
        30.0
    )

    # -----------------------------------------
    # MCP HTTP Server
    # -----------------------------------------

    host: str = (
        "127.0.0.1"
    )

    port: int = (
        9000
    )

    streamable_http_path: str = (
        "/mcp"
    )

    # -----------------------------------------
    # Authentication (P2-05)
    # -----------------------------------------
    # required = every request needs a valid MCP token. disabled = no check; allowed ONLY when APP_ENV=test (start-up refuses
    # otherwise). The secret is different from the backend staff and service secrets.

    auth_mode: Literal["required", "disabled"] = "required"

    jwt_secret_key: SecretStr | None = None

    jwt_issuer: str = "medmind-agent"

    jwt_audience: str = "medmind-mcp"

    token_max_minutes: int = 60

    # -----------------------------------------
    # Credentials presented to the Backend (P2-06, F2)
    # -----------------------------------------
    # The backend's SERVICE_JWT_SECRET_KEY value, configured here as MCP_BACKEND_SERVICE_JWT_SECRET_KEY. The MCP server mints a short-lived
    # service token per backend call with it. It is NOT the key that protects the MCP server (jwt_secret_key above).

    backend_service_jwt_secret_key: SecretStr | None = None

    backend_service_name: str = "medmind-mcp"        # the verified-patient credential is bound to this name

    backend_jwt_issuer: str = "medmind-backend"

    backend_jwt_audience: str = "medmind-service"

    backend_service_token_minutes: int = 2

    app_env: str = Field(
        default="production",
        validation_alias=AliasChoices(
            "MCP_APP_ENV",
            "APP_ENV",
        ),
    )

    # -----------------------------------------
    # Pydantic Settings
    # -----------------------------------------

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="MCP_",
        extra="ignore",
        populate_by_name=True,
    )


@lru_cache
def get_mcp_settings() -> MCPSettings:

    return MCPSettings()