"""What one provider's booking agent can be asked for, and which values each request may carry. What a message means is the planner's
prompt (medmind.prompts.planner); how a request is allowed is the tenant policy."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CapabilityDefinition:
    name: str
    arguments: frozenset[str] = frozenset()

    @property
    def domain(self) -> str:
        return self.name.split(".")[0]


def _of(name: str, arguments: str = "") -> CapabilityDefinition:
    return CapabilityDefinition(name, frozenset(arguments.split()))


CAPABILITIES: tuple[CapabilityDefinition, ...] = (
    _of("appointment.create", "specialty_name doctor_name service_name date_text time_text patient_name phone national_id"),
    _of("appointment.cancel", "appointment_reference national_id doctor_name specialty_name service_name date_text time_text"),
    _of("appointment.reschedule", "appointment_reference national_id date_text time_text doctor_name"),
    _of("appointment.search", "appointment_reference"),
    _of("catalog.specialty.search"),
    _of("provider.search_doctors", "specialty_name"),
    _of("provider.get_services", "doctor_name specialty_name service_name"),
    _of("provider.get_slots", "doctor_name specialty_name date_text time_text"),
    _of("provider.get_policy", "query"),
    _of("provider.get_working_hours", "doctor_name specialty_name branch_name date_text"),
    _of("knowledge.search", "query"),
    _of("human_support.transfer"),
)
CAPABILITY_BY_NAME = {capability.name: capability for capability in CAPABILITIES}

# Questions answered in the middle of a booking without leaving its step.
READ_ONLY_SIDE_QUESTION_CAPABILITIES = frozenset({
    "provider.get_slots", "provider.get_working_hours", "provider.search_doctors", "provider.get_services", "catalog.specialty.search",
    "provider.get_policy", "knowledge.search"})


def get_capability(name: str) -> CapabilityDefinition | None:
    return CAPABILITY_BY_NAME.get(name)
