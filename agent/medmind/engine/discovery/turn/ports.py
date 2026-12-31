"""
What a Global turn needs from the application around it, as interfaces: no web framework and no database are imported here.

* TurnRequest: the turn's surroundings. The router passes its HTTP request; tests pass any object with the same two attributes.
* the handoff bridge: the application's in-process bridge to the provider booking agents (app/api/global_handoff_bridge.py, which
  reads the provider from the database and reaches the agent through the per-tenant registry). The router plugs it in when it is
  imported; the engine never imports the application.
"""
from __future__ import annotations

from typing import Any, Protocol


class TurnRequest(Protocol):
    """``app.state``: the stores, the conversation memory, the agent registry and the models created at start-up. ``state``: this
    turn's own notes (what was picked, what was shown), read again by the steps after the turn."""

    app: Any
    state: Any


_bridge: Any = None


def use_handoff_bridge(bridge: Any) -> None:
    """Set once, by app/api/routers/global_ai.py when it is imported."""
    global _bridge
    _bridge = bridge


def handoff_bridge() -> Any:
    """The bridge to the provider booking agents (load_provider, provider_agent, bookable_places, start, start_manage, operations,
    ticket_store, handoff_booking_enabled). Looked up at call time, so a test may replace one of its functions."""
    if _bridge is None:
        raise RuntimeError("No handoff bridge is set: app/api/routers/global_ai.py sets it when it is imported.")
    return _bridge
