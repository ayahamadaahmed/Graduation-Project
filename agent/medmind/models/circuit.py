"""The circuits of the model layer (Folder 07C-2: moved here from understanding/fallback_tool_planner.py and
global_engine/planning/models.py, unchanged except the separate lost-race accounting of ``CircuitBreaker``).

  CircuitBreaker   the Provider planner's per-provider breaker (failures, lost races, half-open probe)
  PrimaryCircuit   the Global planner's and reply writer's primary circuit (auth opens at once; invalid answers do not count)
  circuit_for      one PrimaryCircuit per primary client and purpose, shared by every request
"""
from __future__ import annotations

import logging
import os
import time
import weakref
from typing import Any, Callable

logger = logging.getLogger("uvicorn.error")


def number_env(name: str, default: float, low: float, high: float, cast=float):
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = cast(raw)
    except (TypeError, ValueError):
        return default
    return value if low <= value <= high else default


# Folder 08 (WP2, approved): the failure kinds that are SLOWNESS (the provider did not answer in time), not a provider failure. They
# are counted and logged but never open a circuit; "unavailable" (connection, 5xx), "rate_limited", "auth" and "error" still do.
SLOW_REASONS = frozenset({"timeout"})


class CircuitBreaker:
    """closed -> open after ``threshold`` consecutive failures -> half-open after ``cooldown`` (one probe) -> closed on success.

    Folder 07C-2: a lost race (the other model answered first while this one was still running) is counted APART from failures, in
    ``slow_losses``, with its own threshold (``slow_threshold``, the same number by default): a chronically slow provider is still
    skipped, but one lost race plus one timeout no longer adds up to "failing". A call cancelled because its own side won, or because
    the caller ended the turn, counts as neither (``release``)."""

    def __init__(self, name: str, threshold: int = 2, cooldown: float = 30.0, clock: Callable[[], float] = time.monotonic,
                 slow_threshold: int | None = None) -> None:
        self.name, self.threshold, self.cooldown, self.clock = name, max(1, threshold), cooldown, clock
        self.slow_threshold = max(1, slow_threshold if slow_threshold is not None else threshold)
        self.failures, self.slow_losses, self.open_until, self.opened, self.probing = 0, 0, 0.0, False, False

    @property
    def state(self) -> str:
        if not self.opened:
            return "closed"
        return "open" if self.clock() < self.open_until or self.probing else "half_open"

    def allow(self) -> bool:
        if not self.opened:
            return True
        if self.clock() < self.open_until or self.probing:
            return False
        self.probing = True                                  # half-open: this one request tests the provider
        return True

    def success(self) -> None:
        if self.opened:
            logger.info("planner_circuit_closed provider=%s", self.name)          # 07C-3 final: the recovery is traced too
        self.failures, self.slow_losses, self.opened, self.probing = 0, 0, False, False

    def failure(self) -> None:
        self.failures += 1
        self.probing = False
        if self.opened or self.failures >= self.threshold:
            self._open("failures")

    def slow(self, kind: str = "lost_race") -> None:
        """Slowness (a lost race, or no answer within the call's own time limit): recorded, NEVER a reason to open.

        Folder 08 (approved decision): slowness alone must not open a provider circuit; only real provider failures (connection,
        5xx, rate limit, authorization, other errors) do. The losses are still counted (``slow_losses``) and logged, so a
        chronically slow provider is visible in the latency report. 07C-3 final kept: a half-open probe that is slow does not start a
        new cooldown either; it is released and the next request probes again."""
        self.slow_losses += 1
        self.probing = False
        if self.opened:
            logger.info("planner_circuit_probe_lost_race provider=%s kind=%s slow_losses=%s", self.name, kind, self.slow_losses)
            return
        if self.slow_losses % self.slow_threshold == 0:
            logger.info("planner_circuit_slow provider=%s kind=%s slow_losses=%s opened=false", self.name, kind, self.slow_losses)

    def _open(self, cause: str) -> None:
        self.opened, self.open_until = True, self.clock() + self.cooldown
        logger.warning("planner_circuit_open provider=%s cause=%s failures=%s slow_losses=%s cooldown_seconds=%.0f", self.name, cause,
                       self.failures, self.slow_losses, self.cooldown)

    def release(self) -> None:
        self.probing = False                                 # a cancelled probe says nothing about the provider


class PrimaryCircuit:
    """Skips a failing primary for a cooldown. After the cooldown one request tries it again."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, name: str = "primary") -> None:
        self._clock = clock
        self.name = name
        self.failures = 0
        self.slow_calls = 0                  # Folder 08: timeouts, recorded apart; never a reason to open
        self.open_until = 0.0

    def is_open(self) -> bool:
        return self._clock() < self.open_until

    def record_success(self) -> None:
        if self.open_until:
            logger.info("global_circuit_closed scope=%s", self.name)
        self.failures = 0
        self.open_until = 0.0

    def record_failure(self, reason: str) -> None:
        if reason == "invalid_output":
            return  # a bad answer says nothing about the provider's health
        if reason in SLOW_REASONS:
            # Folder 08 (approved decision): slowness alone never opens the circuit; it is recorded and logged
            self.slow_calls += 1
            logger.info("global_circuit_slow scope=%s kind=%s slow_calls=%s opened=false", self.name, reason, self.slow_calls)
            return
        self.failures += 1
        threshold = number_env("GLOBAL_PLANNER_PRIMARY_FAILURE_THRESHOLD", 2, 1, 10, int)
        if reason == "auth" or self.failures >= threshold:
            cooldown = number_env("GLOBAL_PLANNER_PRIMARY_COOLDOWN_SECONDS", 60.0, 5.0, 3600.0)
            self.open_until = self._clock() + cooldown
            logger.warning("global_circuit_open scope=%s cause=%s failures=%s cooldown_seconds=%.0f", self.name, reason, self.failures,
                           cooldown)


_CIRCUITS: "weakref.WeakKeyDictionary[Any, dict[str, PrimaryCircuit]]" = weakref.WeakKeyDictionary()


def circuit_for(primary: Any, scope: str = "planner") -> PrimaryCircuit:
    """
    One circuit per primary client and purpose, shared by every request (the route builds a planner per request).

    Planning and reply writing have SEPARATE circuits: a slow reply must never make the planner skip a healthy primary.
    """
    try:
        circuits = _CIRCUITS.get(primary)
        if circuits is None:
            circuits = _CIRCUITS[primary] = {}
        circuit = circuits.get(scope)
        if circuit is None:
            circuit = circuits[scope] = PrimaryCircuit(name=scope)
        return circuit
    except TypeError:  # an object that cannot be weakly referenced: no memory between requests
        return PrimaryCircuit(name=scope)
