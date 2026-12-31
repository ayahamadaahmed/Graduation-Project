"""The ONE execution pipeline of a MedMind turn, for every scope (Folder 07C-2).

A turn - a Provider turn (one provider's booking agent) or a Global turn (discovery across every verified provider) - is the same
sequence of named stages, run by the same runner:

    safety  ->  prepare  ->  read_by_code  ->  understand  ->  route  ->  context  ->  act  ->  respond  ->  finish

  safety        emergencies and self-harm first (``medmind.safety.guard``): no model, no workflow, a fixed answer
  prepare       the session and its state, the conversation language, the recent history
  read_by_code  what code reads without a model (answers to the question just asked, choices from a list just shown, fast paths)
  understand    the understanding stack: the shared model gateway (Qwen primary, GPT fallback; ``medmind.models``)
  route         what this turn is: a write workflow, a side question, a read, a clarification, a discovery search
  context       the conversation context updated with what was understood
  act           the workflow, the read, the search - the tools
  respond       the reply in the patient's language
  finish        memory, state, history, timing

A scope gives the runner its stages; a stage is ``async def stage(turn) -> result | None``. The first stage that returns a result
decides the turn (later stages do not run; ``after`` steps still do). Stages a scope does not need are simply not in its list; the ORDER
is the same for every scope and the runner refuses a list out of order. What is shared, and how:

  * the runner itself: the turn budget (``medmind.models.budget``), every stage timed into it, the stage that decided the turn, one
    ``turn_latency`` line, errors turned into the scope's safe answer (``recover``), and ``around`` scopes (a conversation lock);
  * the safety stage (one implementation, the scope gives only its fixed answer);
  * understanding through one model gateway and one outcome vocabulary (``understanding.orchestrator.cause_of``; the Global planner's
    failures map onto the same causes);
  * the conversation language (``medmind.engine.language``).

Scope-specific stays only what must: the Provider's authorization, verification and write workflows (book, cancel, reschedule, lab), and
the Global's discovery, choice and handover. The two authorization boundaries are not merged: a Provider turn is bound to its tenant;
a Global turn never accepts a tenant and reaches a provider only through a verified handover.
"""
from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass, field
from typing import Any, AsyncContextManager, Awaitable, Callable, Sequence

from medmind import llm_trace
from medmind.models import budget as budgets

logger = logging.getLogger("uvicorn.error")

STAGES = ("safety", "prepare", "read_by_code", "understand", "route", "context", "act", "respond", "finish")

StageFunction = Callable[["Turn"], Awaitable[Any]]


@dataclass
class Turn:
    scope: str                                  # "provider" | "global"
    session_id: str
    message: str
    channel: str | None = None
    work: Any = None                            # the scope's working state for this turn
    result: Any = None
    decided_by: str | None = None
    budget: budgets.Budget | None = None
    notes: dict[str, Any] = field(default_factory=dict)


def check_order(stages: Sequence[tuple[str, StageFunction]]) -> None:
    positions = []
    for name, _ in stages:
        if name not in STAGES:
            raise ValueError(f"unknown pipeline stage {name!r}")
        positions.append(STAGES.index(name))
    if positions != sorted(positions):
        raise ValueError("pipeline stages must keep the shared order: " + " -> ".join(STAGES))


async def run_stages(turn: Turn, stages: Sequence[tuple[str, StageFunction]]) -> Any:
    """Runs ``stages`` in order until one returns a result; every stage is timed into the turn budget (``stage.<name>_ms``). The first
    stage of the turn that decides it is recorded once (an inner run decides before the outer stage that holds it returns)."""
    check_order(stages)
    for name, stage in stages:
        if getattr(stage, "composite", False):                  # it runs stages of its own: they are timed, not the wrapper
            result = await stage(turn)
        else:
            started = budgets.clock()
            try:
                result = await stage(turn)
            finally:
                budgets.add_stage(f"stage.{name}", (budgets.clock() - started) * 1000)
        if result is not None:
            turn.result = result
            turn.decided_by = turn.decided_by or name
            budget = budgets.current()
            if budget is not None and getattr(budget, "decided_by", None) is None:
                budget.decided_by = name
            return result
    return None


class Pipeline:
    """The runner of one scope. ``around``: async context managers entered (in order) after the safety stage, around every other stage
    (the Provider's conversation lock and its recovery). ``recover(turn, exc)``: the scope's safe answer for an error of a stage, or
    None to let it propagate. ``after(turn, result)``: steps applied to a decided result (not to a safety answer)."""

    def __init__(self, scope: str, *, stages: Sequence[tuple[str, StageFunction]], safety: StageFunction | None = None,
                 around: Sequence[Callable[[Turn], AsyncContextManager]] = (),
                 recover: Callable[[Turn, Exception], Awaitable[Any]] | None = None,
                 after: Callable[[Turn, Any], Awaitable[Any]] | None = None, deadline_env: str | None = None,
                 describe: Callable[[Any], dict[str, Any]] | None = None) -> None:
        check_order(([("safety", safety)] if safety else []) + list(stages))
        self.scope, self.stages, self.safety, self.around = scope, list(stages), safety, list(around)
        self.recover, self.after, self.deadline_env, self.describe = recover, after, deadline_env, describe

    async def run(self, turn: Turn) -> Any:
        seconds = budgets.turn_seconds(self.deadline_env) if self.deadline_env else None
        with budgets.turn(turn.scope, seconds) as budget:
            turn.budget = budget
            budget.decided_by = None
            outcome = "error"
            try:
                result = await self._run(turn)
                outcome = "ok"
                return result
            except BaseException:
                outcome = "error"
                raise
            finally:
                decided = getattr(budget, "decided_by", None) or turn.decided_by
                llm_trace.record("pipeline", status="decided", reason=decided or "none", scope=turn.scope)
                described = {}
                if self.describe is not None and turn.result is not None:
                    try:
                        described = dict(self.describe(turn.result))
                    except Exception:  # noqa: BLE001 - describing never breaks a turn
                        described = {}
                budgets.log_turn(turn.scope, budget, decided_by=decided, outcome=turn.notes.get("outcome", outcome),
                                 **{key: value for key, value in {**turn.notes, **described}.items() if key != "outcome"})

    async def _run(self, turn: Turn) -> Any:
        if self.safety is not None:
            started = budgets.clock()
            try:
                result = await self.safety(turn)
            finally:
                budgets.add_stage("stage.safety", (budgets.clock() - started) * 1000)
            if result is not None:
                turn.result, turn.decided_by = result, "safety"
                return result
        async with contextlib.AsyncExitStack() as stack:
            for enter in self.around:
                await stack.enter_async_context(enter(turn))
                if turn.result is not None:                       # an around scope answered (the conversation is busy)
                    return turn.result
            try:
                result = await run_stages(turn, self.stages)
            except Exception as exc:
                if self.recover is None:
                    raise
                handled = await self.recover(turn, exc)
                if handled is None:
                    raise
                turn.result = handled
                turn.decided_by = turn.decided_by or "recover"
                return handled
            if result is not None and self.after is not None:
                result = turn.result = await self.after(turn, result)
            return result
        return turn.result                                      # an around scope stopped an error and answered (its recovery)


def safety_stage(answer: Callable[[Turn, Any], Awaitable[Any]]) -> StageFunction:
    """The one safety stage: ``medmind.safety.guard.check_message`` decides; the scope only says how its fixed answer is shaped."""
    from medmind.safety.guard import check_message

    async def safety(turn: Turn) -> Any:
        alert = check_message(turn.message)
        if alert is None:
            return None
        llm_trace.record("pipeline", status="safety", reason=getattr(alert, "kind", None) or "alert", scope=turn.scope)
        return await answer(turn, alert)
    return safety
