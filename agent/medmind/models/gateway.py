"""The one model gateway (Folder 07C-1): Qwen primary, GPT fallback, for every scope (Provider understanding, Global planning, Global
reply writing). Each user of it supplies two LANES (a coroutine per provider, its circuit and its own time limit) and a POLICY; the
gateway runs the race, keeps the deadline and records what happened to EVERY call it started.

Scheduling (the policy decides which parts apply):
  * the primary starts alone (unless its circuit is open);
  * the fallback starts when the primary failed, gave an unusable answer, reached its own limit, or - with a hedge - was still running
    after ``hedge_delay``. With ``fit_fallback`` the hedge comes no later than ``deadline - fallback timeout``, so the fallback is never
    started too late to use the time it is allowed (a slow semantic router leaves less time; the hedge then comes earlier). No time
    value is changed by this: it only uses the configured ones;
  * the first USABLE answer wins and the other call is cancelled. A primary that is still running keeps its own limit;
  * an unusable fallback answer is asked again only while ``fallback_attempts`` allow it (never after a timeout or an error);
  * ``primary_retry``: one more primary attempt after transient failures of both, only when enough time is left;
  * the deadline (the policy's, cut to the turn budget: ``medmind.models.budget``) ends every call still running.

Outcome: the winning value, or ``GatewayFailed`` whose ``kind`` says WHY there is none:
  ``unavailable``  no provider answered (errors, timeouts, open circuits) - the patient's message was never read
  ``deadline``     the time ran out before a usable answer
  ``invalid``      the models answered, but no answer could be used (a lane may offer a safe substitute: then it is returned, kind
                   ``invalid``, and the caller decides - the Provider planner turns it into a clarification)
A genuine ambiguity is not a failure: it is a usable answer that says "ask the patient".

Trace (``medmind.llm_trace``; codes and numbers only, never text): one terminal event per started call - ``used`` (the winner),
``answered`` (usable but not used), ``rejected`` (unusable), ``failed`` (error / timeout / deadline), ``cancelled`` (lost the race,
another won, or the caller cancelled) - one ``skipped`` event per provider not asked (open circuit, no time), and one ``outcome``
summary per request: winner, kind, total, hedge time, time left. Cancelled calls are recorded too: an outer cancel leaves no call
without its outcome.
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from medmind import llm_trace
from medmind.models import budget as budgets

logger = logging.getLogger("uvicorn.error")

clock = budgets.clock
CLOCK_STEP_SECONDS = 0.05         # a call's own timer may end it this much before the deadline (Windows clocks move in steps of 16 ms)
BACKSTOP_SECONDS = 0.25          # a lane that applies its own timeout is cut by the gateway only this much later (never past the deadline)
INVALID = frozenset({"invalid_output"})


class InvalidOutput(ValueError):
    """The model answered, but not with a usable structured answer (the Global planner's ``InvalidModelOutput`` is one)."""


def http_status(exc: BaseException) -> int | None:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if isinstance(status, int) else None


def classify_failure(exc: BaseException) -> str:
    """One vocabulary for every provider failure: invalid_output | auth | timeout | rate_limited | unavailable | error."""
    try:
        from pydantic import ValidationError
    except ImportError:  # pragma: no cover
        ValidationError = ()  # type: ignore[assignment]
    if isinstance(exc, (InvalidOutput, InvalidAnswer, json.JSONDecodeError)) or (ValidationError and isinstance(exc, ValidationError)):
        return "invalid_output"
    status = http_status(exc)
    if status in (401, 403):
        return "auth"
    name = type(exc).__name__
    if "Connect" in name:
        # Folder 08: a connection that could not be made (httpx/openai ConnectTimeout, ConnectError) is the provider being
        # unreachable, a real failure; only a call that was made and did not answer in time is "timeout" (slowness)
        return "unavailable"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)) or "Timeout" in name:
        return "timeout"
    if status == 429 or "RateLimit" in name:
        return "rate_limited"
    if (status is not None and status >= 500) or status == 498 or "Connection" in name or isinstance(exc, OSError):
        # Folder 08: 498 is Groq's flex tier "capacity_exceeded" (it fails fast when flex capacity is short): the provider is
        # unavailable for now, not a generic error (a real failure all the same: it may open the circuit)
        return "unavailable"
    if "Authentication" in name or "PermissionDenied" in name:
        return "auth"
    return "error"


class InvalidAnswer(Exception):
    """The model answered, but the answer may not be used. ``reason`` is a code. ``substitute``: a safe value the caller may return
    when nothing better arrives (``has_substitute``)."""

    def __init__(self, reason: str, *, substitute: Any = None, has_substitute: bool = False, rule: str | None = None) -> None:
        super().__init__(reason)
        self.reason, self.substitute, self.has_substitute, self.rule = reason, substitute, has_substitute, rule


class Circuit:
    """How a lane's circuit hears about its calls. The neutral circuit allows every call and remembers nothing."""

    def allow(self) -> bool:
        return True

    def succeeded(self) -> None:
        pass

    def invalid(self) -> None:
        pass

    def failed(self, reason: str, attempt: int) -> None:
        pass

    def cancelled(self, *, lost_race: bool) -> None:
        pass

    def lost_race(self) -> None:
        """The other model answered first while this one was still running (07C-2: never counted as a failure)."""


@dataclass
class Lane:
    role: str                                                  # "primary" | "fallback"
    model: str
    call: Callable[[int, float | None], Awaitable[Any]]        # (attempt number, seconds allowed) -> usable value | InvalidAnswer | raises
    circuit: Circuit = field(default_factory=Circuit)
    timeout: float | None = None                               # the lane's own limit per attempt
    enforces_timeout: bool = False                             # the call applies ``seconds`` itself; the gateway cut is only a backstop


@dataclass
class Policy:
    hedge_delay: float | None = None
    deadline: float | None = None                              # seconds for the whole request (cut to the turn budget)
    fallback_attempts: int = 1
    primary_retry: bool = False
    retry_min_seconds: float = 2.0
    min_start_seconds: float = 0.0                             # no attempt starts with less time than this left
    fit_fallback: bool = False
    count_lost_races: bool = False                             # tell the circuit about lost races (its own count, not a failure)
    transient: frozenset = frozenset({"timeout", "unavailable"})


@dataclass
class Attempt:
    role: str
    number: int
    model: str
    started_ms: float
    status: str = "running"
    reason: str | None = None
    ended_ms: float | None = None
    rule: str | None = None
    cut_at: float | None = field(default=None, repr=False)     # clock() time at which the gateway ends it
    cut_by_deadline: bool = field(default=False, repr=False)
    error: BaseException | None = field(default=None, repr=False)

    @property
    def latency_ms(self) -> float | None:
        return None if self.ended_ms is None else round(self.ended_ms - self.started_ms, 1)


@dataclass
class Outcome:
    value: Any
    winner: str | None
    kind: str                                                  # answered | invalid | unavailable | deadline | cancelled
    reason: str
    attempts: list[Attempt]
    total_ms: float
    hedge_ms: float | None
    remaining_ms: float | None
    primary_reason: str
    fallback_reason: str
    hedge_reason: str | None = None

    @property
    def hedged(self) -> bool:
        return self.hedge_ms is not None

    def last_error(self, role: str) -> BaseException | None:
        for attempt in reversed(self.attempts):
            if attempt.role == role and attempt.error is not None:
                return attempt.error
        return None


class GatewayFailed(Exception):
    def __init__(self, outcome: Outcome) -> None:
        super().__init__(f"model gateway: {outcome.kind}")
        self.outcome = outcome

    @property
    def kind(self) -> str:
        return self.outcome.kind


class GatewayDeadline(TimeoutError):
    """The deadline ended the request before a usable answer (a TimeoutError: callers that cut by time handle it as before)."""

    def __init__(self, outcome: Outcome) -> None:
        super().__init__("model gateway deadline")
        self.outcome = outcome


class Hooks:
    """Log lines of a gateway user (their formats are part of that user's contract). Every method is optional."""

    def attempt_started(self, attempt: Attempt) -> None: ...
    def attempt_ended(self, attempt: Attempt) -> None: ...
    def hedge_started(self, elapsed_ms: float, reason: str) -> None: ...
    def fallback_started(self, primary_reason: str) -> None: ...
    def retry_started(self, reason: str, remaining_ms: float) -> None: ...
    def finished(self, outcome: Outcome) -> None: ...
    def failed(self, outcome: Outcome) -> None: ...


class ModelGateway:
    def __init__(self, component: str, *, primary: Lane | None, fallback: Lane | None, policy: Policy,
                 classify: Callable[[BaseException], str], hooks: Hooks | None = None,
                 rule: Callable[[BaseException], str | None] | None = None) -> None:
        if primary is None and fallback is None:
            raise ValueError("At least one model lane is required.")
        self.component, self.primary, self.fallback, self.policy = component, primary, fallback, policy
        self.classify, self.hooks, self.rule = classify, hooks or Hooks(), rule

    # ------------------------------------------------------------------------------------------------------------ the request
    async def run(self) -> Outcome:
        return await _Run(self).go()


class _Run:
    """One request through the gateway: its tasks, its records and its decisions."""

    def __init__(self, gateway: ModelGateway) -> None:
        self.g, self.p = gateway, gateway.policy
        self.start = clock()
        own = None if self.p.deadline is None else self.start + self.p.deadline
        turn = budgets.deadline()
        self.deadline = turn if own is None else (own if turn is None else min(own, turn))
        self.tasks: dict[asyncio.Task, Attempt] = {}
        self.attempts: list[Attempt] = []
        self.primary_reason = "none" if gateway.primary is not None else "not_configured"
        self.fallback_reason = "not_started" if gateway.fallback is not None else "not_configured"
        self.fallback_started = False
        self.fallback_blocked = False
        self.fallback_used = 0
        self.substitute: tuple[Any] | None = None
        self.winner: tuple[str, Any] | None = None
        self.hedge_ms: float | None = None
        self.hedge_reason: str | None = None
        self.deadline_hit = False

    # ---- helpers
    def ms(self, at: float | None = None) -> float:
        return round(((clock() if at is None else at) - self.start) * 1000, 1)

    def left(self) -> float | None:
        return None if self.deadline is None else self.deadline - clock()

    def running(self, role: str | None = None) -> list[asyncio.Task]:
        return [t for t, a in self.tasks.items() if a.status == "running" and (role is None or a.role == role)]

    def lane(self, role: str) -> Lane | None:
        return self.g.primary if role == "primary" else self.g.fallback

    def trace(self, attempt: Attempt) -> None:
        error = attempt.error if attempt.status == "failed" else None   # 07C-3: what failed, by class name and HTTP status only
        llm_trace.record(self.g.component, role=attempt.role, model=attempt.model, status=attempt.status, reason=attempt.reason,
                         rule=attempt.rule, attempt=attempt.number, latency_ms=attempt.latency_ms, started_ms=attempt.started_ms,
                         error_type=type(error).__name__ if error is not None else None,
                         http_status=http_status(error) if error is not None else None)

    def skip(self, role: str, reason: str) -> None:
        lane = self.lane(role)
        attempt = Attempt(role, 0, lane.model if lane else role, self.ms(), status="skipped", reason=reason)
        attempt.ended_ms = attempt.started_ms
        self.attempts.append(attempt)
        llm_trace.record(self.g.component, role=role, model=attempt.model, status="skipped", reason=reason)

    def begin(self, role: str, number: int) -> bool:
        lane = self.lane(role)
        left = self.left()
        if left is not None and left <= max(self.p.min_start_seconds, 0.0):
            self.skip(role, "no_time_left")
            return False
        seconds = lane.timeout if left is None else (left if lane.timeout is None else min(lane.timeout, left))
        attempt = Attempt(role, number, lane.model, self.ms())
        if seconds is not None:
            cut = clock() + seconds + (BACKSTOP_SECONDS if lane.enforces_timeout else 0.0)
            attempt.cut_by_deadline = self.deadline is not None and cut >= self.deadline
            attempt.cut_at = min(cut, self.deadline) if self.deadline is not None else cut
        task = asyncio.ensure_future(lane.call(number, seconds))
        self.tasks[task] = attempt
        self.attempts.append(attempt)
        if role == "fallback":
            self.fallback_started, self.fallback_used = True, number
        self.g.hooks.attempt_started(attempt)
        return True

    def end(self, attempt: Attempt, status: str, reason: str | None = None) -> None:
        attempt.status, attempt.reason, attempt.ended_ms = status, reason, self.ms()
        self.trace(attempt)
        self.g.hooks.attempt_ended(attempt)

    async def cancel(self, task: asyncio.Task, reason: str) -> None:
        attempt = self.tasks[task]
        lane = self.lane(attempt.role)
        task.cancel()
        try:
            await task
        except BaseException:  # noqa: BLE001 - its result is not needed any more
            pass
        if reason in ("timeout", "deadline"):
            if reason == "timeout":
                lane.circuit.failed("timeout", attempt.number)
            else:
                lane.circuit.cancelled(lost_race=False)
            self.end(attempt, "failed", reason)
            self.set_reason(attempt.role, reason)
            return
        lost = reason == "lost_race"
        lane.circuit.cancelled(lost_race=lost)
        if lost and self.p.count_lost_races:
            lane.circuit.lost_race()
        self.end(attempt, "cancelled", reason)
        self.set_reason(attempt.role, "slow" if lost else "cancelled")

    def set_reason(self, role: str, reason: str) -> None:
        if role == "primary":
            self.primary_reason = reason
        else:
            self.fallback_reason = reason

    # ---- results
    def settle(self, task: asyncio.Task) -> None:
        attempt = self.tasks[task]
        lane = self.lane(attempt.role)
        try:
            value = task.result()
        except asyncio.CancelledError:
            lane.circuit.cancelled(lost_race=False)
            self.end(attempt, "cancelled", "cancelled")
            return
        except InvalidAnswer as answer:
            lane.circuit.invalid()
            attempt.rule = answer.rule
            self.end(attempt, "rejected", answer.reason)
            self.set_reason(attempt.role, answer.reason)
            if attempt.role == "fallback" and answer.has_substitute:
                self.substitute = (answer.substitute,)
            return
        except Exception as exc:  # noqa: BLE001 - every failure is a reason for the other lane
            reason = self.g.classify(exc)
            attempt.error = exc
            if reason in INVALID:
                lane.circuit.invalid()
                attempt.rule = self.g.rule(exc) if self.g.rule else None
                self.end(attempt, "rejected", reason)
            else:
                lane.circuit.failed(reason, attempt.number)
                self.end(attempt, "failed", reason)
            self.set_reason(attempt.role, reason)
            return
        lane.circuit.succeeded()
        if self.winner is None:
            self.winner = (attempt.role, value)
            self.end(attempt, "used")
            if attempt.role == "primary":
                self.primary_reason = "none"
        else:
            self.end(attempt, "answered")

    # ---- the next attempt of a lane
    def next_fallback(self, *, hedge: str | None = None) -> None:
        lane = self.g.fallback
        if lane is None or self.fallback_blocked or self.winner is not None or self.running("fallback"):
            return
        if self.fallback_started:
            # another attempt only after an unusable answer, while the policy allows more attempts
            if not self._fallback_was_invalid() or self.fallback_used >= max(1, self.p.fallback_attempts):
                return
        else:
            if not lane.circuit.allow():
                self.fallback_blocked = True
                self.fallback_reason = "circuit_open"
                self.skip("fallback", "fallback_circuit_open")
                return
            if hedge is not None:
                self.hedge_ms, self.hedge_reason = self.ms(), hedge
                llm_trace.record(self.g.component, role="fallback", model=lane.model, status="hedge_started", reason=hedge,
                                 started_ms=self.hedge_ms)
                self.g.hooks.hedge_started(self.hedge_ms, hedge)
            else:
                self.g.hooks.fallback_started(self.primary_reason)
        if not self.begin("fallback", self.fallback_used + 1):
            self.fallback_blocked = True

    def _fallback_was_invalid(self) -> bool:
        last = next((a for a in reversed(self.attempts) if a.role == "fallback" and a.number > 0), None)
        return last is not None and last.status == "rejected"

    def hedge_at(self) -> float | None:
        """When the hedge starts the fallback (clock() time), or None."""
        lane = self.g.fallback
        if lane is None or self.fallback_started or self.fallback_blocked or not self.running("primary"):
            return None
        at = None if self.p.hedge_delay is None else self.start + self.p.hedge_delay
        if self.p.fit_fallback and lane.timeout is not None and self.deadline is not None:
            latest = self.deadline - lane.timeout
            if at is None or latest < at:
                at = latest
        return at

    # ---- the loop
    async def drive(self) -> None:
        while self.winner is None:
            pending = self.running()
            if not pending:
                return
            now = clock()
            events = [a.cut_at for a in (self.tasks[t] for t in pending) if a.cut_at is not None]
            hedge = self.hedge_at()
            if hedge is not None:
                events.append(hedge)
            if self.deadline is not None:
                events.append(self.deadline)
            wait = None if not events else max(0.0, min(events) - now)
            done, _ = await asyncio.wait(pending, timeout=wait, return_when=asyncio.FIRST_COMPLETED)
            for task in sorted(done, key=lambda t: self.tasks[t].role != "primary"):         # the primary first when both ended
                self.settle(task)
            if self.winner is not None:
                role = self.winner[0]
                for task in self.running():
                    await self.cancel(task, "lost_race" if role == "fallback" else "winner_primary")
                return
            now = clock()
            for task in self.running():
                attempt = self.tasks[task]
                if attempt.cut_at is not None and now >= attempt.cut_at - 1e-4:
                    await self.cancel(task, "deadline" if attempt.cut_by_deadline else "timeout")
            if self.deadline is not None and clock() >= self.deadline - 1e-4:
                self.deadline_hit = True
                for task in self.running():
                    await self.cancel(task, "deadline")
                return
            if not self.running("primary") or self.fallback_started:
                # the primary ended without a usable answer (or was never asked), or the fallback answered unusably: its next attempt
                self.next_fallback()
            else:
                hedge = self.hedge_at()
                if hedge is not None and clock() >= hedge - 1e-4:
                    fitted = self.p.hedge_delay is None or hedge < self.start + self.p.hedge_delay - 1e-4
                    self.next_fallback(hedge="deadline_fit" if fitted else "primary_slow")

    async def go(self) -> Outcome:
        g = self.g
        try:
            if g.primary is not None:
                if g.primary.circuit.allow():
                    self.begin("primary", 1)
                else:
                    self.primary_reason = "circuit_open"
                    self.skip("primary", "primary_circuit_open")
            if not self.running("primary"):
                self.next_fallback()
            await self.drive()
            if (self.winner is None and not self.deadline_hit and self.p.primary_retry and g.primary is not None
                    and self.primary_reason in self.p.transient
                    and self.fallback_reason in self.p.transient | {"not_configured", "not_started"}):
                left = self.left()
                if (left is None or left >= self.p.retry_min_seconds) and g.primary.circuit.allow():
                    g.hooks.retry_started(self.primary_reason, (left or 0.0) * 1000)
                    if self.begin("primary", 2):
                        await self.drive()
        except asyncio.CancelledError:
            for task in self.running():
                await self.cancel(task, "caller")
            self.finish("cancelled")
            raise
        finally:
            for task in list(self.tasks):                              # nothing is left running, whatever happened
                if not task.done():
                    task.cancel()
                    try:
                        await task
                    except BaseException:  # noqa: BLE001
                        pass
        if self.winner is not None:
            return self.finish("answered")
        if self.substitute is not None:
            return self.finish("invalid", value=self.substitute[0], winner="fallback")
        left = self.left()
        ran_out = left is not None and left <= CLOCK_STEP_SECONDS and any(a.reason == "timeout" for a in self.attempts)
        if self.deadline_hit or ran_out or any(a.reason == "deadline" for a in self.attempts):
            kind = "deadline"
        elif any(a.status == "rejected" for a in self.attempts):
            kind = "invalid"                                           # a model answered: the message was read, the answer unusable
        else:
            kind = "unavailable"                                       # no model answered at all
        raise GatewayFailed(self.finish(kind))

    def finish(self, kind: str, *, value: Any = None, winner: str | None = None) -> Outcome:
        if kind == "answered":
            winner, value = self.winner
            reason = "answered" if winner == "primary" else ("hedge_won" if self.hedge_ms is not None else f"primary_{self.primary_reason}")
        elif kind == "invalid" and winner:
            reason = "fallback_unusable"
        else:
            reason = kind
        left = self.left()
        outcome = Outcome(value=value, winner=winner, kind=kind, reason=reason, attempts=list(self.attempts), total_ms=self.ms(),
                          hedge_ms=self.hedge_ms, remaining_ms=None if left is None else round(max(left, 0.0) * 1000, 1),
                          primary_reason=self.primary_reason, fallback_reason=self.fallback_reason, hedge_reason=self.hedge_reason)
        quiet = ("none", "not_started", "not_configured")               # a role that took no part is not named
        llm_trace.record(self.g.component, status="outcome", outcome=kind, winner=winner or "none", reason=reason,
                         primary_reason=None if self.primary_reason in quiet else self.primary_reason,
                         fallback_reason=None if self.fallback_reason in quiet else self.fallback_reason, latency_ms=outcome.total_ms,
                         hedge_ms=outcome.hedge_ms, remaining_ms=outcome.remaining_ms, count=sum(1 for a in self.attempts if a.number))
        if kind != "cancelled":                                        # a caller's cancel is in the trace; it is not a failure line
            (self.g.hooks.finished if kind == "answered" or winner else self.g.hooks.failed)(outcome)
        return outcome
