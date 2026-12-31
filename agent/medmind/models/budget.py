"""Monotonic deadlines for a turn and for the stages inside it (Folder 07C-1).

A ``Budget`` is a deadline on ``time.perf_counter`` (monotonic, system-wide, high resolution on Windows too, where ``time.monotonic`` can
tick in 15.6 ms steps). It is carried in a context variable, so everything awaited inside a turn (the understanding stack, the model
gateway, the Global planner) sees the same deadline without passing it through every signature:

    with turn("provider", seconds=None) as budget:        # the whole turn (None: no turn limit, only measured)
        with scope("understanding", 5.0) as inner:       # a stage: min(its own limit, what is left of the turn)
            inner.remaining()

A budget only ever ANSWERS "how much time is left". Nothing here cancels anything: the model gateway ends its own calls at the deadline,
and a booking write is never cut by a budget (its executor timeout, its journal and its idempotency key decide what happens to it).
Each budget records how long its stages took, for the turn's latency line.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import time
from typing import Any, Iterator

clock = time.perf_counter
logger = logging.getLogger("uvicorn.error")

_CURRENT: contextvars.ContextVar["Budget | None"] = contextvars.ContextVar("medmind_budget", default=None)


class Budget:
    def __init__(self, label: str, seconds: float | None, *, parent: "Budget | None" = None) -> None:
        self.label, self.parent = label, parent
        self.started = clock()
        own = None if seconds is None else self.started + max(0.0, float(seconds))
        inherited = parent.deadline if parent is not None else None
        self.deadline = own if inherited is None else (inherited if own is None else min(own, inherited))
        self.seconds = None if self.deadline is None else self.deadline - self.started
        self.stages: dict[str, float] = {}

    def remaining(self) -> float | None:
        """Seconds left (never negative), or None when nothing limits this budget."""
        return None if self.deadline is None else max(0.0, self.deadline - clock())

    def expired(self) -> bool:
        return self.deadline is not None and clock() >= self.deadline

    def limit(self, cap: float | None) -> float | None:
        """The time a step may take: its own cap, cut to what is left (None when neither limits it)."""
        left = self.remaining()
        if cap is None:
            return left
        return cap if left is None else min(cap, left)

    def elapsed_ms(self) -> float:
        return (clock() - self.started) * 1000

    def add(self, stage: str, ms: float) -> None:
        self.stages[stage] = self.stages.get(stage, 0.0) + ms
        if self.parent is not None:
            self.parent.add(f"{self.label}.{stage}", ms)

    def summary(self) -> dict[str, float | None]:
        left = self.remaining()
        return {"elapsed_ms": round(self.elapsed_ms(), 1), "budget_ms": None if self.seconds is None else round(self.seconds * 1000, 1),
                "remaining_ms": None if left is None else round(left * 1000, 1)}


def current() -> Budget | None:
    return _CURRENT.get()


def remaining() -> float | None:
    budget = _CURRENT.get()
    return None if budget is None else budget.remaining()


def deadline() -> float | None:
    """The absolute deadline (``clock()`` units) of the innermost budget, or None."""
    budget = _CURRENT.get()
    return None if budget is None else budget.deadline


@contextlib.contextmanager
def turn(label: str, seconds: float | None) -> Iterator[Budget]:
    """The budget of one whole turn. Any budget already open (a turn inside a turn) still bounds it."""
    budget = Budget(label, seconds, parent=_CURRENT.get())
    token = _CURRENT.set(budget)
    try:
        yield budget
    finally:
        _CURRENT.reset(token)


@contextlib.contextmanager
def scope(label: str, seconds: float | None, *, record: bool = True) -> Iterator[Budget]:
    """A stage inside the current budget: its deadline is the earlier of its own and the enclosing one. With ``record`` its time is added
    to the parent's stages when it ends (off when the caller already times that stage itself)."""
    parent = _CURRENT.get()
    budget = Budget(label, seconds, parent=parent)
    token = _CURRENT.set(budget)
    try:
        yield budget
    finally:
        _CURRENT.reset(token)
        if parent is not None and record:
            parent.add(label, budget.elapsed_ms())


def add_stage(name: str, ms: float) -> None:
    """Adds a measured stage to the current turn's budget (nothing when there is none)."""
    budget = _CURRENT.get()
    if budget is not None:
        budget.add(name, ms)


def turn_seconds(name: str) -> float | None:
    """A turn limit from the environment: a positive number of seconds, or None (unset, empty, 0 or invalid: no limit, only measured).
    07C-1 sets no default: the values are chosen from measurements (docs/07c/FOLDER_07C1.md)."""
    raw = (os.getenv(name) or "").strip()
    try:
        value = float(raw) if raw else 0.0
    except ValueError:
        return None
    return value if value > 0 else None


def log_turn(scope_name: str, budget: Budget, **fields: Any) -> None:
    """One ``turn_latency`` line per turn: the end-to-end time, the time each stage took, the budget and what was left of it. Codes and
    numbers only. ``tools/latency_report.py`` reads these lines."""
    try:
        summary = budget.summary()
        stages = " ".join(f"{name}_ms={ms:.1f}" for name, ms in sorted(budget.stages.items()))
        extra = " ".join(f"{key}={value}" for key, value in fields.items() if value is not None)
        logger.info("turn_latency scope=%s total_ms=%.1f budget_ms=%s remaining_ms=%s over_budget=%s %s %s", scope_name,
                    summary["elapsed_ms"], summary["budget_ms"], summary["remaining_ms"], "yes" if budget.expired() else "no", stages, extra)
    except Exception:  # noqa: BLE001 - measuring never breaks a turn
        pass
