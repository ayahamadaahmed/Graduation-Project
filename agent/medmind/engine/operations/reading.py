"""What a message means while a booking, cancellation or change is open. One reading for all three, and one model call at most.

  step      it answers the step (a number, a code, a name, "yes", a wrong detail, the new day of a change): the workflow gets it
  question  it asks something beside the step ("العنوان فين؟"): the conversation answers it, then the step's question is asked again
  search    it wants another doctor, place, day or time, or anything else to look for: the step is left with nothing written, and the
            conversation goes on with the plan read here
  manage    an appointment the patient already has is to be cancelled or moved
  stop      this booking is not wanted any more
  person    a human employee is asked for
  unread    none of it, or nothing could be read: the step's question is asked again

Code reads first (understanding/fast_lane.py): numbers, codes, names and a plain yes or no never go to a model. The rest is read by the ONE
planner prompt with the step as context; a value that is not in the message, or a yes it does not say, makes the answer unusable and the
other model is asked.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Literal

from medmind.engine.discovery.handoff import manage
from medmind.engine.discovery.planning.grounding import ground_plan
from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan, active_booking, keep_stated_place, normalize_plan_shape, repair_plan_data
from medmind.engine.discovery.search.catalog_questions import read as asks_the_catalog
from medmind.engine.discovery.session.adapter import GlobalTurnContext
from medmind.engine.routing import understanding_context
from medmind.models.requests import InvalidModelOutput, PlannerModelsFailed
from medmind.prompts.planner import PLANNER_PROMPT
from medmind.understanding.capabilities import CAPABILITY_BY_NAME
from medmind.understanding.capability_router import CapabilityMatch
from medmind.understanding.context_compressor import compress_understanding_context
from medmind.understanding.expected_input import guard_model_values
from medmind.understanding.fast_lane import read_by_code
from medmind.understanding.orchestrator import UnderstandingResult
from medmind.understanding.planner import OPERATION, PatientMessage, tool_plan
from medmind.understanding.tool_plan_normalizer import normalize_tool_plan
from medmind.understanding.tool_plan_validator import ToolPlanValidator
from medmind.understanding.tool_planner import InvalidPlannerOutput, ToolPlan, finalize_plan
from medmind.understanding.types import NLUResult
from medmind.understanding.workflow_message import message_for_workflows
from medmind.workflows.appointment_selection import is_affirmative, is_negative
from medmind.workflows.base import NOT_THIS, SHOW_ALL
from medmind.workflows.patient_verification_gate import normalize_phone_text

logger = logging.getLogger("uvicorn.error")

Kind = Literal["step", "question", "search", "manage", "stop", "person", "unread"]
_ALL = [CapabilityMatch(name, c.domain) for name, c in CAPABILITY_BY_NAME.items()]
_PATIENT = ("patient_name", "phone", "national_id", "appointment_reference")
_WANTED = ("specialty", "doctor_name", "service_query", "lab_tests", "location", "sector_type", "consultation_mode", "provider_reference",
           "date_text", "time_text", "clear_filters", "booking_type")
_STOP_WORDS = frozenset(manage.normalize(w) for w in (
    "الغي", "الغاء", "الغيه", "سيبها", "سيبه", "بلاش", "خلاص", "مش عايز", "مش عايزة", "مش عايز احجز", "مش عايزة احجز", "مش عايز اكمل", "مش عايزة اكمل",
    "وقف", "وقف الحجز", "الغي الحجز", "الغي الميعاد", "بلاش الحجز", "cancel", "cancel it", "cancel the booking", "stop", "stop the booking", "never mind", "forget it",
    "mesh 3ayez", "mesh 3ayza", "khalas"))


_PHONE_STEPS = ("awaiting_phone", "awaiting_cancel_national_id", "awaiting_reschedule_national_id")       # the last two: the engine's names


@dataclass
class Reading:
    kind: Kind
    nlu: NLUResult | None = None
    plan: GlobalDiscoveryPlan | None = None
    manage: Literal["cancel", "reschedule"] | None = None
    by: Literal["code", "model"] = "code"


def _nlu(plan: ToolPlan, state: Any, message: str) -> NLUResult:
    result = UnderstandingResult("selected", plan.capability, dict(plan.arguments), plan.confirmation, plan.correction_target)
    nlu, _removed = guard_model_values(message_for_workflows(result=result, state=state), message=message, stage=state.stage)
    return nlu


def _only_a_number(message: str) -> bool:
    """The number with a few words about it ("لا، رقم APT-..."), not a new day or a question with it: those are read by the model too."""
    return len(manage.without_reference(message).split()) <= 6


def read_without_model(message: str, state: Any, context: dict[str, Any], turn: GlobalTurnContext) -> Reading | None:
    booking = state.operation_type == "book_appointment"
    confirming = state.stage == "awaiting_confirmation"
    if not booking and (reference := manage.reference_in(message)) is not None and _only_a_number(message):
        return Reading("step", nlu=NLUResult(intent="provide_appointment_reference", confidence=1.0,
                                             entities={"appointment_reference": reference, "phone": normalize_phone_text(manage.without_reference(message))}))
    if not booking and state.stage.endswith("_identity") and (any(ch.isdigit() for ch in message) or manage.is_stop(message) or len(message.split()) <= 3):
        return Reading("step", nlu=NLUResult(intent="provide_national_id", confidence=1.0))              # the step reads the number itself: it goes to no model
    if not booking and state.stage.endswith(("_booking_selection", "_confirmation")) and NOT_THIS.search(message):        # "لا مش ده": the appointment shown is not it
        return Reading("step", nlu=NLUResult(intent="deny_action", confirmation="no", confidence=1.0))
    if not booking and state.reference_unknown and not state.candidate_appointments:                      # "which number, or which place?"
        if manage.is_stop(message) or is_negative(message):
            return Reading("step", nlu=NLUResult(intent="deny_action", confirmation="no", confidence=1.0))
        if is_affirmative(message):                                                     # a yes to nothing that was offered: asked again
            return Reading("step", nlu=NLUResult(intent="confirm_action", confirmation="yes", confidence=1.0))
        if SHOW_ALL.search(message):
            return Reading("step", nlu=NLUResult(intent="search_appointments", confidence=1.0))
    if booking and not confirming and manage.normalize(message) in _STOP_WORDS:     # at the summary "لا" / "cancel" already answers it
        return Reading("stop")
    wanted = manage.manage_intent(message)
    if wanted is not None and wanted.explicit and f"{wanted.kind}_appointment" != state.operation_type:
        return Reading("manage", manage=wanted.kind)
    if booking and wanted is not None and wanted.kind == "cancel":                  # "الغي الحجز" now: the one being made, nothing is booked yet
        return Reading("stop")
    if state.stage.endswith("_booking_selection") and len(state.candidate_appointments) == 1:       # "is this the one?"
        answer = "yes" if is_affirmative(message) else "no" if is_negative(message) else None
        if answer:
            return Reading("step", nlu=NLUResult(intent="confirm_action" if answer == "yes" else "deny_action", confirmation=answer, confidence=1.0))
    if state.stage in _PHONE_STEPS and state.phone and state.verification_phone == state.phone and is_affirmative(message):       # "نجرب بعد دقيقة؟"
        return Reading("step", nlu=NLUResult(intent="provide_phone", confidence=1.0, entities={"phone": state.phone}))
    if asks_the_catalog(message) is not None:                                        # "الكشف بكام؟" beside the step: answered, then the step asks again
        return Reading("question")
    plan = read_by_code(message, context)
    if plan is None or plan.status != "selected" or plan.capability != context.get("active_capability"):
        return None
    when = {name: plan.arguments[name] for name in ("date_text", "time_text") if plan.arguments.get(name)}
    if booking and when:                                                            # "لا خليها الخميس": another time is chosen in the search
        return Reading("search", plan=GlobalDiscoveryPlan.model_validate(repair_plan_data({"action": "search", "org_types": [], **when}, turn)))
    return Reading("step", nlu=_nlu(plan, state, message))


def kind_of(said: PatientMessage, state: Any) -> Kind:
    booking = state.operation_type == "book_appointment"
    if said.wants_person:
        return "person"
    if said.manage in ("cancel", "reschedule"):
        if f"{said.manage}_appointment" != state.operation_type:
            return "manage"
        return "step"
    if any(getattr(said, name) for name in _PATIENT) or said.correction in ("patient_name", "phone", "national_id"):
        return "step"
    if said.info_topic:
        return "question"
    wanted = [name for name in _WANTED if getattr(said, name)]
    if booking:
        if said.correction or wanted:                                               # another doctor, day or time is chosen in the search
            return "search"
        return "step" if said.confirmation else "unread"
    if said.booking_type or said.search_scope == "new":
        return "search"
    if said.confirmation or {"date_text", "time_text", "specialty", "doctor_name", "service_query", "consultation_mode"} & set(wanted):
        return "step"                                                               # the new day or time, or which appointment is meant
    return "search" if wanted else "unread"


async def read_message(message: str, *, state: Any, context: Any, models: Any) -> Reading:
    """``models``: the planner's ModelPair. ``context``: the conversation (its search conditions tell the model what "الخميس" changes)."""
    known = understanding_context(state)
    turn = GlobalTurnContext(message=message, criteria=context.criteria.model_dump(mode="json"), revision=context.revision, last_assistant_reply=None)
    read = read_without_model(message, state, known, turn)
    if read is not None:
        return read
    step = compress_understanding_context(known)
    operation = OPERATION.get(step.pop("active_capability", None))
    content = json.dumps({"current_message": message, "active_booking": active_booking(turn), "in_progress": {"operation": operation, **step}},
                         ensure_ascii=False, separators=(",", ":"), default=str)

    def usable(raw: str) -> Reading:
        data, _ = normalize_plan_shape(json.loads(raw), PatientMessage.model_fields)
        data, _ = ground_plan(data, message, turn.criteria)
        said = PatientMessage.model_validate(repair_plan_data(data, turn) if isinstance(data, dict) else data)
        kind = kind_of(said, state)
        if kind == "manage":
            return Reading(kind, manage=said.manage, by="model")
        if kind in ("search", "question"):
            fields = {name: getattr(said, name) for name in GlobalDiscoveryPlan.model_fields}
            if kind == "search":
                fields.update(info_topic=None, info_target=None, manage=None)
            return Reading(kind, plan=keep_stated_place(GlobalDiscoveryPlan.model_validate(fields), message), by="model")
        if kind != "step":
            return Reading(kind, by="model")
        try:
            plan = normalize_tool_plan(finalize_plan(tool_plan(said, candidates=_ALL, context=known), _ALL), context=known, message=message)
        except InvalidPlannerOutput as exc:
            raise InvalidModelOutput(str(exc)) from exc
        verdict = ToolPlanValidator().validate(message=message, result=plan, context=known)
        if not verdict.valid:
            raise InvalidModelOutput(verdict.reason)
        return Reading("step", nlu=_nlu(plan, state, message), by="model") if plan.status == "selected" else Reading("unread", by="model")

    try:
        reading = await models.complete(PLANNER_PROMPT, content, usable)
    except PlannerModelsFailed as failed:
        logger.warning("operation_step_unread reason=%s/%s", failed.primary_reason, failed.fallback_reason)
        return Reading("unread", by="model")                                        # the step stays open and asks again: nothing is guessed
    logger.info("operation_step_read kind=%s operation=%s stage=%s", reading.kind, state.operation_type, state.stage)
    return reading
