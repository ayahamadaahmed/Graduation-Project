"""Every model request of the booking agent (Component 2): Qwen on Groq first, GPT on OpenAI as the fallback, through the one gateway
(medmind.models.gateway). Users: the planner, the reply writer, the framing of the choice steps, the read agent, the voice wording and - as
before - the Medical Information Agent. They differ only in ``label`` (own circuit and log lines), time limits and token limit.

  complete(system, user, parse)   one text or JSON answer; ``parse`` validates it, and anything it raises counts as an unusable answer
  next_message(messages, tools)   the next message of a conversation that may call read-only tools

Planning ("planner") races: GPT starts while Qwen is still slow, inside one deadline, with one retry after fast transient failures. Every
other request is sequential: GPT is asked only after Qwen failed, was too slow or gave an unusable answer. Nothing here calls a tool,
reads patient data or writes: asking again on the other model repeats no side effect.

The output contract. Qwen is asked for a JSON object and the answer is validated in code (Groq enforces a strict schema only for some
models). GPT is held to a strict schema where the caller gives one (the planner). Both models pass the same ``parse``: an invalid answer is never used,
whichever model wrote it.

Settings (read at call time; a bad value means the default):
  GLOBAL_PLANNER_FALLBACK_TIMEOUT 8 (1-60 s)      GLOBAL_PLANNER_FALLBACK_ATTEMPTS 2 (1-3)     GLOBAL_PLANNER_DEADLINE_SECONDS 9 (2-30)
  GLOBAL_PLANNER_HEDGE_DELAY_SECONDS 2 (0.2-10)   GLOBAL_PLANNER_PRIMARY_GRACE_SECONDS 0.5 (0-2)  GLOBAL_PLANNER_TRANSIENT_RETRIES 1 (0-1)
  GLOBAL_PLANNER_PRIMARY_FAILURE_THRESHOLD 2 (1-10) and GLOBAL_PLANNER_PRIMARY_COOLDOWN_SECONDS 60 (5-3600): the circuit (models.circuit)

Logs name the model, the reason and the time; never a key, a message, a plan or patient data.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Callable, TypeVar

from pydantic import ValidationError

from medmind import llm_trace
from medmind.models.circuit import PrimaryCircuit, circuit_for, number_env
from medmind.models.gateway import (Attempt, Circuit, GatewayFailed, Hooks, InvalidOutput, Lane, ModelGateway, Outcome, Policy,
                                    classify_failure, http_status)
from medmind.models.parameters import model_parameters

logger = logging.getLogger("uvicorn.error")

T = TypeVar("T")

PRIMARY_MAX_TOKENS_DEFAULT = 240


class InvalidModelOutput(InvalidOutput):
    """The model answered, but not with a usable structured plan (a ValueError, as before)."""


class PlannerModelsFailed(RuntimeError):
    """Every available model failed. Carries only categories, never content."""

    def __init__(self, primary_reason: str, fallback_reason: str, kind: str = "failed") -> None:
        super().__init__("Global planner models are unavailable.")
        self.primary_reason = primary_reason
        self.fallback_reason = fallback_reason
        self.kind = kind                                 # "deadline": time ran out; else both models failed or answered badly


def invalid_rule(exc: BaseException) -> str | None:
    """What made an answer unusable, in words of this code only (never the model's text): for the trace."""
    if isinstance(exc, json.JSONDecodeError):
        return "not_json"                       # with finish_reason=length on the answered line: it was cut off
    if isinstance(exc, ValidationError):
        return "wrong_shape"
    if isinstance(exc, InvalidModelOutput):
        return str(exc)                         # fixed phrases: a grounding rule of the reply, or a missing reply object
    return None


# ------------------------------------------------------------------------------------------------ models
def _model_name(model: Any, default: str) -> str:
    for attribute in ("model_name", "model"):
        value = getattr(model, attribute, None)
        if isinstance(value, str) and value:
            return value[:80]
    return default


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # content blocks
        parts = [b.get("text", "") if isinstance(b, dict) else b for b in content]
        if parts and all(isinstance(p, str) for p in parts):
            return "".join(parts)
    raise InvalidModelOutput("Empty or invalid model response.")


def _as_invalid_answer(parse: Callable[[str], T]) -> Callable[[str], T]:
    """07C-3 final: what ``complete`` promises ("anything parse raises counts as an invalid answer"). A rule a caller's ``parse``
    applies with its own exception (the reply framing's ``FramingRejected``, a ValueError) was classified "error", like a broken
    provider: it counted toward opening the primary's circuit, was not retried, and a request whose two answers were both rejected
    was reported as "both models returned errors". The rejected answer is still never used; only its classification changes."""

    def checked(raw: str) -> T:
        try:
            return parse(raw)
        except (InvalidOutput, json.JSONDecodeError, ValidationError):
            raise
        except Exception as exc:  # noqa: BLE001 - every other rule broken by the answer
            name = type(exc).__name__
            # FramingRejected carries one of the framing module's fixed phrases (never the model's text); others: the class only
            raise InvalidModelOutput(f"framing: {exc}" if name == "FramingRejected" else f"rejected_by_{name}") from exc

    return checked


def _retry_content(parse: Callable[..., Any], user_content: str) -> str:
    """
    The content for a second attempt. A ``parse`` that remembers why the previous answer was rejected may offer ``retry_content``:
    it returns the content to send instead (the same facts plus a fixed note about what to avoid), or None for the original.
    """
    offer = getattr(parse, "retry_content", None)

    if offer is None:
        return user_content

    try:
        content = offer()
    except Exception:  # noqa: BLE001 - a note is an improvement, never a reason to fail
        return user_content

    return content if isinstance(content, str) and content else user_content


def _checked_message(message: Any, offered: dict[str, set[str]]) -> dict[str, Any]:
    """``offered``: the argument names of every tool the model was given. Anything else makes the answer unusable."""
    calls = []
    for call in getattr(message, "tool_calls", None) or ():
        name = getattr(call.function, "name", None)
        try:
            arguments = json.loads(call.function.arguments or "{}")
        except (TypeError, ValueError):
            raise InvalidModelOutput("unreadable tool arguments") from None
        if name not in offered or not isinstance(arguments, dict):
            raise InvalidModelOutput("a tool that was not offered")
        if not set(arguments) <= offered[name]:
            raise InvalidModelOutput("a tool argument that does not exist")
        calls.append({"id": str(call.id), "name": name, "arguments": arguments})
    content = getattr(message, "content", None)
    text = content.strip() if isinstance(content, str) else ""
    if not calls and not text:
        raise InvalidModelOutput("Empty or invalid model response.")
    return {"content": text, "tool_calls": calls}


class ModelPair:
    """Qwen (Groq) first, GPT (OpenAI) as the fallback, for one purpose (``label``): the ONLY way the booking agent asks a model."""

    def __init__(
        self,
        *,
        primary: Any = None,
        fallback: Any = None,
        max_tokens: int = PRIMARY_MAX_TOKENS_DEFAULT,
        label: str = "planner",
        temperature: float = 0,
        primary_timeout: float | None = None,
        fallback_timeout: float | None = None,
        fallback_attempts: int | None = None,
        answer: str = "json",
        schema: dict[str, Any] | None = None,
    ) -> None:
        # ``answer``: "json" (one JSON object) or "text" (one sentence). ``schema``: the strict JSON schema GPT is held to
        if primary is None and fallback is None:
            raise ValueError("At least one planner model is required.")
        self.primary = primary
        self.fallback = fallback
        self.max_tokens = max_tokens
        # "planner" (the plan) or "reply" (the patient-facing text): the log lines and the circuit are per purpose.
        self.label = label
        self.temperature = temperature
        self.primary_timeout = primary_timeout
        self.fallback_timeout = fallback_timeout
        self.fallback_attempts = fallback_attempts
        self.answer, self.schema = answer, schema
        self.circuit = circuit_for(primary, label) if primary is not None else PrimaryCircuit()

    # ---- the two calls
    def _primary_options(self) -> dict[str, Any]:
        # The same JSON and reasoning settings as the booking engine's Qwen planner (the prompts here ask for JSON).
        options: dict[str, Any] = {"response_format": {"type": "json_object"}} if self.answer == "json" else {}
        if "qwen" in str(self.primary.model).lower():
            options["reasoning_effort"] = "none"       # without it a reasoning preamble can use up max_tokens
        if getattr(self.primary, "service_tier", None) == "flex":
            options["service_tier"] = "flex"           # the operator's QWEN_SERVICE_TIER; "on_demand" is the provider's default
        return options

    async def _call_primary(self, system_prompt: str, user_content: str, timeout: float | None = None) -> str:
        started = time.perf_counter()
        response = await asyncio.wait_for(
            self.primary.client.chat.completions.create(
                model=self.primary.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                **self._primary_options(),
            ),
            timeout=timeout or self.primary_timeout or self.primary.timeout,
        )
        llm_trace.record(self._prefix, role="primary", model=_model_name(self.primary, "primary"), status="answered",
                         latency_ms=(time.perf_counter() - started) * 1000, **llm_trace.usage_of(response))
        return _text_of(response.choices[0].message.content)

    async def _call_fallback(self, system_prompt: str, user_content: str, timeout: float | None = None) -> str:
        model = self.fallback
        request_timeout = timeout
        timeout = timeout or self.fallback_timeout or number_env("GLOBAL_PLANNER_FALLBACK_TIMEOUT", 8.0, 1.0, 60.0)
        if hasattr(model, "bind"):
            options: dict[str, Any] = {"max_tokens": self.max_tokens}
            if self.answer == "json":
                options["response_format"] = {"type": "json_schema", "json_schema": self.schema} if self.schema else {"type": "json_object"}
            if self.temperature:
                options["temperature"] = self.temperature
            if request_timeout is not None:
                # p37: the request's own timeout, so the client's start-up timeout (GPT_PLANNER_TIMEOUT) does not cut it first
                options["timeout"] = request_timeout
            model = model.bind(**options)
        message = await asyncio.wait_for(
            model.ainvoke([("system", system_prompt), ("user", user_content)]),
            timeout=timeout,
        )
        return _text_of(message.content)

    # ---- the orchestration (Folder 07C-1: the shared gateway)
    async def complete(self, system_prompt: str, user_content: str, parse: Callable[[str], T]) -> T:
        """``parse`` turns the model's text into the validated plan; anything it raises counts as an invalid answer."""
        sequential = self.label != "planner"
        attempts = self.fallback_attempts or number_env("GLOBAL_PLANNER_FALLBACK_ATTEMPTS", 2, 1, 3, int)
        limit = self.fallback_timeout or number_env("GLOBAL_PLANNER_FALLBACK_TIMEOUT", 8.0, 1.0, 60.0)
        if sequential:
            primary_timeout = self.primary_timeout or getattr(self.primary, "timeout", None)
            policy = Policy(hedge_delay=None, fallback_attempts=attempts)
        else:
            primary_timeout = (self.primary_timeout or getattr(self.primary, "timeout", None) or 3.0) + \
                number_env("GLOBAL_PLANNER_PRIMARY_GRACE_SECONDS", 0.5, 0.0, 2.0)
            policy = Policy(hedge_delay=number_env("GLOBAL_PLANNER_HEDGE_DELAY_SECONDS", 2.0, 0.2, 10.0) if self.fallback is not None else None,
                            deadline=number_env("GLOBAL_PLANNER_DEADLINE_SECONDS", 9.0, 2.0, 30.0), fallback_attempts=attempts,
                            primary_retry=bool(number_env("GLOBAL_PLANNER_TRANSIENT_RETRIES", 1, 0, 1, int)),
                            retry_min_seconds=min(self.primary_timeout or getattr(self.primary, "timeout", None) or 3.0, 2.0),
                            min_start_seconds=0.2)

        judged = _as_invalid_answer(parse)

        async def primary(number: int, seconds: float | None) -> T:
            return judged(await self._call_primary(system_prompt, user_content, timeout=seconds))

        async def fallback(number: int, seconds: float | None) -> T:
            # the reply writer keeps the GPT client's own timeout unless the turn budget is shorter (as before 07C-1)
            timeout = seconds if (not sequential or (seconds is not None and seconds < limit)) else None
            return judged(await self._call_fallback(system_prompt, _retry_content(parse, user_content), timeout=timeout))

        return await self._run(primary, fallback, primary_timeout, limit, policy, sequential=sequential)

    # ---- one step of a conversation with read-only tools (core.agent)
    async def next_message(self, messages: list[dict], tools: list[dict], *, primary_timeout: float, fallback_timeout: float) -> dict[str, Any]:
        """The model's next message: ``{"content": str, "tool_calls": [{"id", "name", "arguments"}]}``. Both models get the same request; an
        answer with neither text nor a readable tool call is unusable, and the other model is asked."""
        offered = {tool["function"]["name"]: set((tool["function"].get("parameters") or {}).get("properties") or ()) for tool in tools}

        async def ask(client: Any, model: str, options: dict[str, Any], seconds: float | None, role: str) -> dict[str, Any]:
            started = time.perf_counter()
            response = await asyncio.wait_for(client.chat.completions.create(model=model, messages=messages, tools=tools, tool_choice="auto",
                                                                             **options), timeout=seconds)
            llm_trace.record(self._prefix, role=role, model=model, status="answered", latency_ms=(time.perf_counter() - started) * 1000,
                             **llm_trace.usage_of(response))
            return _checked_message(response.choices[0].message, offered)

        async def primary(_number: int, seconds: float | None) -> dict[str, Any]:
            options = {**self._primary_options(), "temperature": self.temperature, "max_tokens": self.max_tokens}
            options.pop("response_format", None)               # a tool call or plain text
            return await ask(self.primary.client, self.primary.model, options, seconds, "primary")

        async def fallback(_number: int, seconds: float | None) -> dict[str, Any]:
            name = _model_name(self.fallback, "gpt")
            options = {k: v for k, v in model_parameters(name, timeout=seconds or fallback_timeout).items() if k not in ("model", "timeout")}
            return await ask(self.fallback.root_async_client, name, {**options, "max_tokens": self.max_tokens}, seconds, "fallback")

        return await self._run(primary, fallback, primary_timeout, fallback_timeout, Policy())

    async def _run(self, primary, fallback, primary_timeout, fallback_timeout, policy: Policy, *, sequential: bool = True) -> Any:
        gateway = ModelGateway(
            self._prefix,
            primary=None if self.primary is None else Lane("primary", _model_name(self.primary, "primary"), primary,
                                                           _PrimaryCircuit(self.circuit), timeout=primary_timeout, enforces_timeout=True),
            fallback=None if self.fallback is None else Lane("fallback", _model_name(self.fallback, "fallback"), fallback,
                                                             timeout=fallback_timeout, enforces_timeout=True),
            policy=policy, classify=classify_failure, rule=invalid_rule, hooks=_Log(self, sequential))
        try:
            return (await gateway.run()).value
        except GatewayFailed as failed:
            outcome = failed.outcome
            raise PlannerModelsFailed(outcome.primary_reason if outcome.primary_reason != "none" else "not_configured",
                                      _fallback_reason(outcome), failed.kind) from None

    @property
    def _prefix(self) -> str:
        return f"global_{self.label}"


def _fallback_reason(outcome: Outcome) -> str:
    reason = outcome.fallback_reason
    return "not_configured" if reason in ("not_started",) else reason


class _PrimaryCircuit(Circuit):
    """The Global ``PrimaryCircuit`` as the gateway's circuit: only a request's FIRST attempt counts; an invalid answer and a cancelled
    call say nothing about the provider's health."""

    def __init__(self, circuit: PrimaryCircuit) -> None:
        self.circuit = circuit

    def allow(self) -> bool:
        return not self.circuit.is_open()

    def succeeded(self) -> None:
        self.circuit.record_success()

    def invalid(self) -> None:
        self.circuit.record_failure("invalid_output")

    def failed(self, reason: str, attempt: int) -> None:
        if attempt == 1:
            self.circuit.record_failure(reason)


class _Log(Hooks):
    """The log lines of every model request (the format of the planner and the reply writer, unchanged)."""

    def __init__(self, models: ModelPair, sequential: bool) -> None:
        self.models, self.sequential, self.prefix = models, sequential, models._prefix

    def attempt_ended(self, attempt: Attempt) -> None:
        prefix = self.prefix
        shown = f" attempt={attempt.number}" if (attempt.role == "fallback" or attempt.number > 1) else ""
        if attempt.status == "used" or attempt.status == "answered":
            logger.info(prefix + "_call role=%s model=%s status=success%s latency_ms=%.1f", attempt.role, attempt.model,
                        shown if attempt.role == "fallback" else (f" attempt={attempt.number}" if attempt.number > 1 else ""),
                        attempt.latency_ms or 0.0)
        elif attempt.status == "cancelled":
            logger.info(prefix + "_call role=%s model=%s status=cancelled attempt=%d latency_ms=%.1f", attempt.role, attempt.model,
                        attempt.number, attempt.latency_ms or 0.0)
        elif attempt.status in ("failed", "rejected"):
            error = attempt.error
            logger.warning(prefix + "_call role=%s model=%s status=failed reason=%s error_type=%s http_status=%s%s latency_ms=%.1f",
                           attempt.role, attempt.model, attempt.reason, type(error).__name__ if error is not None else attempt.reason,
                           http_status(error) if error is not None else None,
                           f" attempt={attempt.number}" if (attempt.role == "fallback" or not self.sequential) else "",
                           attempt.latency_ms or 0.0)

    def hedge_started(self, elapsed_ms: float, reason: str) -> None:
        logger.info(self.prefix + "_hedge primary_still_waiting_ms=%.1f fallback_model=%s reason=%s", elapsed_ms,
                    _model_name(self.models.fallback, "fallback"), reason)

    def fallback_started(self, primary_reason: str) -> None:
        logger.warning(self.prefix + "_fallback primary_reason=%s fallback_model=%s", primary_reason,
                       _model_name(self.models.fallback, "fallback"))

    def retry_started(self, reason: str, remaining_ms: float) -> None:
        logger.warning(self.prefix + "_retry role=primary reason=%s remaining_ms=%.1f", reason, remaining_ms)

    def finished(self, outcome: Outcome) -> None:
        role = outcome.winner
        model = _model_name(self.models.primary if role == "primary" else self.models.fallback, role or "none")
        primary_reason = "none" if role == "primary" else outcome.primary_reason
        if self.sequential:
            if role == "fallback":
                logger.info(self.prefix + "_result used=fallback model=%s primary_reason=%s total_ms=%.1f", model, primary_reason,
                            outcome.total_ms)
            return
        logger.info(self.prefix + "_result used=%s model=%s primary_reason=%s total_ms=%.1f hedged=%s", role, model, primary_reason,
                    outcome.total_ms, "yes" if outcome.hedged else "no")

    def failed(self, outcome: Outcome) -> None:
        if self.sequential and self.models.fallback is None:
            logger.warning(self.prefix + "_failed primary_reason=%s fallback_reason=not_configured", outcome.primary_reason)
            return
        logger.error(self.prefix + "_failed primary_reason=%s fallback_reason=%s total_ms=%.1f", outcome.primary_reason,
                     _fallback_reason(outcome), outcome.total_ms)
