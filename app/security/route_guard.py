"""Route guard (P2-06): in ``enforce`` mode, routes that are not integrated yet stay DISABLED.

A pure ASGI middleware, so it cannot be bypassed by a route that forgets a dependency. It consults the route registry only;
authentication itself is done by the route dependencies (``app/api/trust.py``). It never reads or logs credentials."""
from __future__ import annotations

import json
import logging
from typing import Any, Callable

from app.security import route_registry as registry

logger = logging.getLogger("uvicorn.error")

_DISABLED = {"code": "ROUTE_DISABLED", "message": "This operation is not available yet."}


class RouteGuardMiddleware:
    def __init__(self, app: Any, policy: Callable[[], str]) -> None:
        self.app = app
        self._policy = policy

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        policy = self._policy()
        method = str(scope.get("method", "")).upper()

        if policy == "enforce" and method not in ("HEAD", "OPTIONS"):
            spec = registry.classify_request(method, str(scope.get("path", "")))
            if spec is not None and not spec.enabled:
                logger.warning("route_disabled route=%s %s", spec.method, spec.path)
                status = 404 if spec.cls == "DOC" else 403
                body = json.dumps({"detail": _DISABLED}).encode("utf-8")
                await send({"type": "http.response.start", "status": status,
                            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
                await send({"type": "http.response.body", "body": body})
                return

        await self.app(scope, receive, send)


def assert_registry_complete(app: Any) -> None:
    """Refuse to start when a route exists that nobody classified, or the enumerator met a route type it cannot read."""
    diff = registry.compare_with_app(app)
    problems = [f"{k}: {v}" for k, v in diff.items() if k in ("unclassified", "unknown") and v]
    if problems:
        raise RuntimeError("Route registry is incomplete: " + "; ".join(problems))