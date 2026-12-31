"""One provider's booking agent on the ONE planner (Component 7).

The message is read by the same prompt, the same two models and the same checks as in the Global chat (engine/discovery/planning/planner.py).
This module only says what that reading means for the agent's step: which operation goes on or starts, with which values, or which
question is asked beside it. Component 10 joins the two engines; this translation then goes away.

What a model wrote is used only when it fits the step: an identifier that is not in the message, an option that was not offered, an
operation the patient said NOT to do or a "yes" the message does not say make the answer unusable, and the other model is asked. When
neither answer is usable the patient is asked; when no model answered at all, ``PlannerUnavailable`` is raised.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Literal

from pydantic import Field, field_validator

from medmind.engine.discovery.planning.grounding import asks_for_times, ground_plan
from medmind.engine.discovery.planning.planner import DOCTOR_ORG_TYPES, GlobalDiscoveryPlan, normalize_plan_shape, planner_models
from medmind.models.requests import InvalidModelOutput, PlannerModelsFailed
from medmind.prompts.planner import CORRECTIONS, PLANNER_PROMPT, TOPICS
from medmind.understanding.capability_router import CapabilityMatch
from medmind.understanding.context_compressor import compress_understanding_context
from medmind.understanding.tool_plan_normalizer import normalize_tool_plan
from medmind.understanding.tool_plan_validator import ToolPlanValidator
from medmind.understanding.tool_planner import InvalidPlannerOutput, ToolPlan, ambiguous, finalize_plan

logger = logging.getLogger("uvicorn.error")

BOOK, CANCEL, MOVE, OWN = "appointment.create", "appointment.cancel", "appointment.reschedule", "appointment.search"
WRITES = (BOOK, CANCEL, MOVE)
_MANAGE = {"cancel": CANCEL, "reschedule": MOVE, "view": OWN}
_QUESTION = {"specialties": "catalog.specialty.search", "doctors": "provider.search_doctors", "services": "provider.get_services",
             "lab_tests": "provider.get_services", "prices": "provider.get_services", "times": "provider.get_slots",
             "working_hours": "provider.get_working_hours", "policy": "provider.get_policy", "insurance": "provider.get_policy",
             "locations": "provider.get_policy", "contact": "provider.get_policy", "expertise": "knowledge.search",
             "preparation": "provider.get_services", "duration": "provider.get_services", "description": "knowledge.search"}
_ARGUMENTS = {"specialty": "specialty_name", "doctor_name": "doctor_name", "service_query": "service_name", "date_text": "date_text",
              "time_text": "time_text", "patient_name": "patient_name", "phone": "phone", "national_id": "national_id",
              "appointment_reference": "appointment_reference"}
OPERATION = {BOOK: "booking", CANCEL: "cancellation", MOVE: "change of an appointment"}


class PlannerUnavailable(RuntimeError):
    """Neither model answered (errors or open circuits): nothing was understood, and nothing is wrong with the message."""


def _known(value: Any, known) -> str | None:
    value = value.strip().lower() if isinstance(value, str) else None
    return value if value in known else None


class PatientMessage(GlobalDiscoveryPlan):
    """Everything the prompt can say, also what only a booking in progress uses."""

    info_topic: Literal["locations", "specialties", "doctors", "services", "lab_tests", "working_hours", "contact", "prices", "insurance", "times",
                        "policy", "expertise", "preparation", "description", "duration"] | None = None
    manage: Literal["cancel", "reschedule", "view"] | None = None
    confirmation: Literal["yes", "no"] | None = None
    correction: Literal["patient_name", "phone", "doctor", "schedule", "time", "national_id"] | None = None
    patient_name: str | None = Field(default=None, max_length=160)
    phone: str | None = Field(default=None, max_length=40)
    national_id: str | None = Field(default=None, max_length=40)
    appointment_reference: str | None = Field(default=None, max_length=60)
    wants_person: bool | None = None
    off_topic: bool | None = None

    # an unknown value means "not stated", as in the plan this one extends (the first two replace its narrower rules)
    @field_validator("manage", mode="before")
    @classmethod
    def clean_manage(cls, value):
        return _known(value, _MANAGE)

    @field_validator("info_topic", "info_target", mode="before")
    @classmethod
    def clean_info(cls, value):
        return _known(value, (*TOPICS, "listed", "current"))

    @field_validator("confirmation", "correction", mode="before")
    @classmethod
    def clean_answer(cls, value):
        return _known(value, ("yes", "no", *CORRECTIONS))


def read_plan(raw: str, message: str = "") -> PatientMessage:
    data, _ = normalize_plan_shape(json.loads(raw), PatientMessage.model_fields)
    if message:
        data, _ = ground_plan(data, message)
    if isinstance(data, dict):
        # one place is known here: its kind is not searched for
        data["org_types"] = list(DOCTOR_ORG_TYPES) if data.get("action") == "search" else []
    return PatientMessage.model_validate(data)


def capability_of(said: PatientMessage, active: str | None) -> str | None:
    """What the message asks of the agent, given the step it is in; None when it asks nothing the agent does."""
    if said.manage:
        return _MANAGE[said.manage]
    if said.wants_person:
        return "human_support.transfer"
    if said.info_topic:
        return _QUESTION[said.info_topic]
    if said.off_topic:
        return None
    values = any(getattr(said, name) for name in _ARGUMENTS)
    if active in WRITES and (values or said.confirmation or said.correction or said.action == "search"):
        return active                                             # an answer to the open step
    if active and values and said.booking_type is None:
        return active                                             # "وبكرة؟" after a question: the same question
    if said.action == "search" or said.booking_type or values:
        return BOOK
    return None


def tool_plan(said: PatientMessage, *, candidates: list[CapabilityMatch], context: dict[str, Any] | None, message: str = "") -> ToolPlan:
    active = (context or {}).get("active_capability")
    capability = capability_of(said, active)
    if capability == BOOK and active not in WRITES and asks_for_times(message):
        capability = _QUESTION["times"]                            # "عندكم مواعيد بكرة؟" is answered; it opens no booking
    if capability is None:
        return ambiguous("candidate_miss", "off_topic") if said.off_topic else ambiguous("needs_clarification", "nothing_asked")
    if capability not in {c.name for c in candidates}:
        return ambiguous("candidate_miss", "not_offered_here")    # this provider does not do it (tenant policy)
    arguments = {argument: str(getattr(said, name)) for name, argument in _ARGUMENTS.items() if getattr(said, name)}
    return ToolPlan(status="selected", capability=capability, arguments=arguments, confirmation=said.confirmation or "unknown",
                    correction_target=said.correction)


class ProviderPlanner:
    """``plan`` is what the understanding pipeline calls. ``primary`` and ``fallback`` are the application's two model connections."""

    def __init__(self, *, primary: Any, fallback: Any = None) -> None:
        self.primary, self.fallback = primary, fallback
        self.models = planner_models(primary, fallback)
        self.validator = ToolPlanValidator()

    async def plan(self, *, message: str, candidates: list[CapabilityMatch], context: dict[str, Any] | None = None) -> ToolPlan:
        known = compress_understanding_context(context)
        operation = OPERATION.get(known.pop("active_capability", None))
        content = json.dumps({"current_message": message, "in_progress": {**({"operation": operation} if operation else {}), **known}},
                             ensure_ascii=False, separators=(",", ":"), default=str)

        def usable(raw: str) -> ToolPlan:
            try:
                plan = finalize_plan(tool_plan(read_plan(raw, message), candidates=candidates, context=context, message=message), candidates)
            except InvalidPlannerOutput as exc:
                raise InvalidModelOutput(str(exc)) from exc
            plan = normalize_tool_plan(plan, context=context, message=message)
            verdict = self.validator.validate(message=message, result=plan, context=context)
            if not verdict.valid:
                raise InvalidModelOutput(verdict.reason)
            return plan

        try:
            return await self.models.complete(PLANNER_PROMPT, content, usable)
        except PlannerModelsFailed as failed:
            if failed.kind == "deadline":
                raise TimeoutError("planner deadline") from failed
            if "invalid_output" in (failed.primary_reason, failed.fallback_reason):       # a model answered: the patient is asked, nothing is guessed
                return ambiguous("needs_clarification", "semantic_validation_failed")
            raise PlannerUnavailable("no model answered") from failed
