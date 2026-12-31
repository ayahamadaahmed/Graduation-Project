"""The one understanding pipeline of a provider turn.

  1. code reads what it can (fast_lane: confirmations, expected inputs, corrections, offered picks, plain intents) - no model
  2. the planner (planner.py: the one prompt, Qwen first, GPT as the fallback) reads the rest, inside one time budget
  3. a reference with nothing to refer to becomes a question

The result says what to run (``selected``), what to ask (``ambiguous``) or that there is no plan (``fallback_required``: ``cause_of`` tells an
open question from an outage). Nothing here executes a tool: workflows do, after the validator, the entity engine and the tenant policy.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Literal

from medmind.models import budget as budgets
from medmind.understanding.capabilities import CAPABILITY_BY_NAME
from medmind.understanding.capability_router import CapabilityMatch
from medmind.understanding.fast_lane import read_by_code
from medmind.understanding.reference_guard import needs_reference_clarification
from medmind.understanding.tool_planner import ToolPlan

logger = logging.getLogger("uvicorn.error")

UnderstandingStatus = Literal["selected", "ambiguous", "fallback_required"]
AmbiguityKind = Literal["needs_clarification", "candidate_miss"]

BACKSTOP_SECONDS = 0.05          # the gateway ends its calls at the deadline; this outer cut only catches a planner that does not
DEADLINE_REASON = "understanding_timeout"
UNAVAILABLE_REASON = "understanding_unavailable"
MODEL_UNUSABLE_REASON = "semantic_validation_failed"


@dataclass(frozen=True)
class UnderstandingResult:
    status: UnderstandingStatus
    capability: str | None
    arguments: dict[str, str]
    confirmation: Literal["yes", "no", "unknown"] = "unknown"
    correction_target: Literal["patient_name", "phone", "doctor", "schedule", "time", "national_id"] | None = None
    ambiguity_kind: AmbiguityKind | None = None
    reason: str = ""
    attempts: int = 1


def _result(plan: ToolPlan, attempts: int, *, message: str, context: dict[str, Any]) -> UnderstandingResult:
    if plan.status == "selected" and plan.capability:
        if needs_reference_clarification(message=message, result=plan, context=context):
            return UnderstandingResult("ambiguous", None, {}, ambiguity_kind="needs_clarification", reason="unresolved_reference", attempts=attempts)
        return UnderstandingResult("selected", plan.capability, dict(plan.arguments), plan.confirmation, plan.correction_target, None, plan.reason, attempts)
    if plan.ambiguity_kind == "needs_clarification":
        return UnderstandingResult("ambiguous", None, {}, ambiguity_kind="needs_clarification", reason=plan.reason or "needs_clarification", attempts=attempts)
    return UnderstandingResult("fallback_required", None, {}, ambiguity_kind=plan.ambiguity_kind, reason=plan.reason or "no_plan", attempts=attempts)


class UnderstandingOrchestrator:
    def __init__(self, *, planner: Any, total_timeout_seconds: float = 5.0, allowed_capabilities: set[str] | frozenset[str] | None = None) -> None:
        if total_timeout_seconds <= 0:
            raise ValueError("total_timeout_seconds must be greater than zero")
        unknown = set(allowed_capabilities or ()) - set(CAPABILITY_BY_NAME)
        if unknown:
            raise ValueError("Unknown allowed understanding capabilities: " + ", ".join(sorted(unknown)))
        self.allowed_capabilities = None if allowed_capabilities is None else frozenset(allowed_capabilities)
        self.planner, self.total_timeout_seconds = planner, total_timeout_seconds
        self.candidates = [CapabilityMatch(c.name, c.domain) for c in CAPABILITY_BY_NAME.values()
                           if self.allowed_capabilities is None or c.name in self.allowed_capabilities]

    async def understand(self, *, message: str, context: dict[str, Any] | None = None) -> UnderstandingResult:
        started = time.perf_counter()
        with budgets.scope("understanding", self.total_timeout_seconds, record=False) as scope:   # the turn times this stage itself
            result = await self._understand(message.strip(), context or {}, scope.deadline)
        logger.info("understanding_timing total_ms=%.2f status=%s reason=%s cause=%s capability=%s attempts=%s ambiguity_kind=%s",
                    (time.perf_counter() - started) * 1000, result.status, result.reason, cause_of(result), result.capability, result.attempts,
                    result.ambiguity_kind)
        return result

    async def _understand(self, text: str, context: dict[str, Any], deadline: float) -> UnderstandingResult:
        if not text:
            return UnderstandingResult("ambiguous", None, {}, ambiguity_kind="needs_clarification", reason="empty_message", attempts=0)
        lane = read_by_code(text, context, self.allowed_capabilities)
        if lane is not None:
            logger.info("understanding_fast_lane reason=%s capability=%s argument_keys=%s", lane.reason, lane.capability, sorted(lane.arguments))
            return _result(lane, 0, message=text, context=context)
        try:
            plan = await asyncio.wait_for(self.planner.plan(message=text, candidates=self.candidates, context=context),
                                          timeout=max(0.0, deadline - time.perf_counter()) + BACKSTOP_SECONDS)
        except asyncio.TimeoutError:
            return UnderstandingResult("fallback_required", None, {}, reason=DEADLINE_REASON)
        except Exception as exc:  # noqa: BLE001 - no model answered (or the planner broke): nothing to run, the patient is asked to send it again
            logger.warning("understanding_unavailable error=%s", type(exc).__name__)
            return UnderstandingResult("fallback_required", None, {}, reason=UNAVAILABLE_REASON)
        return _result(plan, 1, message=text, context=context)


def cause_of(result: UnderstandingResult) -> str:
    """Why a message was (not) understood, as one code - for the trace, the logs and the reply:
      understood           a capability was selected (``read_by_code`` when no model was needed)
      patient_ambiguity    the model answered and the patient's message needs a question (a genuine ambiguity)
      model_unusable       the models answered, but no answer could be used (the patient is asked; nothing is guessed)
      model_unavailable    no model answered (errors, open circuits)
      deadline             time ran out before a usable answer
      no_plan              the models found no plan (an open question: the read agent answers it)"""
    if result.status == "selected":
        return "read_by_code" if result.attempts == 0 else "understood"
    known = {DEADLINE_REASON: "deadline", UNAVAILABLE_REASON: "model_unavailable", MODEL_UNUSABLE_REASON: "model_unusable"}
    return known.get(result.reason) or ("patient_ambiguity" if result.status == "ambiguous" else "no_plan")
