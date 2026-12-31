"""What was understood, in the form the booking, cancel and reschedule workflows take (types.NLUResult): one intent, the new values, a
confirmation. Replaces the legacy adapter (710 lines). It goes away with that form when the workflows move onto the shared state
(Component 10)."""
from __future__ import annotations

from typing import Any

from medmind.engine.routing import OPERATION_CAPABILITY, step_open
from medmind.understanding.orchestrator import UnderstandingResult
from medmind.understanding.types import NLUEntities, NLUResult

_OPERATION = {capability: operation for operation, capability in OPERATION_CAPABILITY.items()}
_READ = {"provider.search_doctors": "ask_doctor", "provider.get_services": "ask_service", "catalog.specialty.search": "ask_provider",
         "provider.get_slots": "ask_available_slots", "provider.get_policy": "ask_provider", "provider.get_working_hours": "ask_working_hours",
         "knowledge.search": "ask_provider", "human_support.transfer": "help"}
# the value that names the turn when several were given: the one the open step waits for, else the first of these
_VALUES = {"appointment_reference": "provide_appointment_reference", "national_id": "provide_national_id", "patient_name": "provide_patient_name",
           "phone": "provide_phone", "specialty_name": "provide_specialty", "doctor_name": "provide_doctor", "service_name": "provide_service",
           "date_text": "provide_date", "time_text": "provide_time"}
_STEP = (("specialty", "specialty_name"), ("doctor", "doctor_name"), ("service", "service_name"), ("date", "date_text"), ("time", "time_text"),
         ("patient_name", "patient_name"), ("phone", "phone"), ("national_id", "national_id"), ("reference", "appointment_reference"))
_WRONG = {"patient_name": "provide_patient_name", "phone": "provide_phone", "doctor": "provide_doctor", "schedule": "provide_date",
          "time": "provide_time", "national_id": "provide_national_id"}


def _named_value(given: dict[str, str], stage: str) -> str | None:
    waited_for = next((name for word, name in _STEP if word in stage.lower() and name in given), None)
    name = waited_for or next((name for name in _VALUES if name in given), None)
    return _VALUES[name] if name else None


def message_for_workflows(*, result: UnderstandingResult, state: Any) -> NLUResult:
    if result.status != "selected" or not result.capability:
        raise ValueError(f"Only a selected capability can be passed on, not {result.status!r}.")
    given = {name: str(value).strip() for name, value in (result.arguments or {}).items() if name in _VALUES and str(value or "").strip()}

    def said(intent: str, operation: str | None = None, confirmation: str = "unknown") -> NLUResult:
        return NLUResult(intent=intent, operation_type=operation, entities=NLUEntities(**given), confirmation=confirmation, confidence=1.0)

    operation = _OPERATION.get(result.capability)
    if operation is None:
        if result.capability == "appointment.search":
            kind = "lookup_appointment" if "appointment_reference" in given else "search_appointments"
            return said(kind, kind)
        return said(_READ[result.capability])
    if state.operation_type != operation or not step_open(state):
        return said(operation, operation)                        # it starts, or the patient switched to it
    if result.correction_target:
        return said(_WRONG[result.correction_target])            # "رقم الموبايل غلط": which value, without the new one
    value = _named_value(given, state.stage or "")
    if value:
        return said(value)
    if result.confirmation in ("yes", "no"):
        return said("confirm_action" if result.confirmation == "yes" else "deny_action", confirmation=result.confirmation)
    return said("unknown")                                       # the operation goes on; it is not started again
