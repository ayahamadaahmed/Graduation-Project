"""The plan the provider agent's step works with, and the checks every plan passes, whether code (fast_lane) or a model wrote it. The model is
asked in understanding/planner.py."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .capabilities import get_capability
from .capability_router import CapabilityMatch

MAX_ARGUMENT_CHARS = 200


class ToolPlan(BaseModel):
    status: Literal["selected", "ambiguous"]
    capability: str | None = None
    arguments: dict[str, str] = Field(default_factory=dict)
    confirmation: Literal["yes", "no", "unknown"] = "unknown"
    ambiguity_kind: Literal["needs_clarification", "candidate_miss"] | None = None
    correction_target: Literal["patient_name", "phone", "doctor", "schedule", "time", "national_id"] | None = None
    reason: str = ""


class InvalidPlannerOutput(RuntimeError):
    """A model answered, but not with a usable plan. It says nothing about the provider's health."""


def ambiguous(kind: str, reason: str) -> ToolPlan:
    return ToolPlan(status="ambiguous", capability=None, arguments={}, ambiguity_kind=kind, reason=reason)


def finalize_plan(plan: Any, candidates: list[CapabilityMatch]) -> ToolPlan:
    """The guards every plan passes, whichever model wrote it. Raises InvalidPlannerOutput for a plan that must not be used."""
    if not isinstance(plan, ToolPlan):
        raise InvalidPlannerOutput("not a ToolPlan")
    if plan.status != "selected":
        return plan.model_copy(update={"capability": None, "arguments": {}})
    capability = get_capability(plan.capability) if plan.capability else None
    if capability is None or plan.capability not in {c.name for c in candidates}:
        raise InvalidPlannerOutput("capability outside the candidates")
    arguments = {k: v.strip() for k, v in plan.arguments.items()
                 if k in capability.arguments and isinstance(v, str) and v.strip() and len(v.strip()) <= MAX_ARGUMENT_CHARS}
    return plan.model_copy(update={"arguments": arguments})
