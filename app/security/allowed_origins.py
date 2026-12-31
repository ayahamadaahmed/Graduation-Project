"""The browser origins allowed to call the API with credentials (feature adoption Step 3: cross-site frontends).

``CORS_ALLOWED_ORIGINS`` is a comma-separated list of EXACT origins, e.g. ``https://staff.medmind.example``. Empty (the default) =
no cross-origin access at all, exactly as before. Each entry must be scheme://host[:port] with no path, no wildcard and no "null";
https is required except for http://localhost / 127.0.0.1 while APP_ENV is development or test.

Used for: the CORS middleware (credentialed, only these origins), and the Origin check of POST /auth/refresh when the browser's
refresh cookie is SameSite=None (the cookie is then sent on cross-site requests, so the server checks who is asking).
"""
from __future__ import annotations

from functools import lru_cache
from urllib.parse import urlsplit

_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


@lru_cache(maxsize=16)
def parse_origins(value: str, allow_local_http: bool = False) -> tuple[str, ...]:
    """The normalized allowed origins; raises ValueError on any unsafe or malformed entry."""
    origins: list[str] = []
    for part in (value or "").split(","):
        part = part.strip()
        if not part:
            continue
        if "*" in part or part.lower() == "null":
            raise ValueError("a wildcard or null origin is not allowed")
        parts = urlsplit(part)
        if parts.scheme not in ("https", "http") or not parts.hostname or parts.path not in ("", "/") or parts.query or parts.fragment \
                or parts.username or parts.password:
            raise ValueError(f"not an origin (scheme://host[:port]): {part[:60]!r}")
        if parts.scheme == "http" and not (allow_local_http and parts.hostname in _LOCAL_HOSTS):
            raise ValueError(f"an origin must use https (http only for localhost in development/test): {part[:60]!r}")
        origin = f"{parts.scheme}://{parts.netloc.lower()}"
        if origin not in origins:
            origins.append(origin)
    return tuple(origins)


def allowed_origins(settings) -> tuple[str, ...]:
    local = str(getattr(settings, "app_env", "")).lower() in ("development", "test")
    try:
        return parse_origins(getattr(settings, "cors_allowed_origins", "") or "", local)
    except ValueError:
        return ()                                        # start-up refuses a malformed list; never allow on a parse problem
