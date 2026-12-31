"""What the reader of an open booking, move or cancellation step may know (``understanding_context``): pure functions of the step's state."""
from __future__ import annotations

WRITE_OPERATIONS = ("book_appointment", "cancel_appointment", "reschedule_appointment")
ACTIVE_WRITE_OPERATIONS = frozenset(WRITE_OPERATIONS)
OPERATION_CAPABILITY = {"book_appointment": "appointment.create", "cancel_appointment": "appointment.cancel",
                        "reschedule_appointment": "appointment.reschedule"}

def step_open(state) -> bool:
    return bool(state.awaiting_confirmation or state.stage == "new" or state.stage.startswith("awaiting_"))

def has_active_write_workflow(state) -> bool:
    return state.operation_type in ACTIVE_WRITE_OPERATIONS and step_open(state)

def active_capability(state) -> str | None:
    if step_open(state) and state.operation_type in OPERATION_CAPABILITY:
        return OPERATION_CAPABILITY[state.operation_type]
    return state.conversation_focus_capability

def understanding_context(state) -> dict:
    """What the understanding step may know: the safe state summary, what is being collected, and what was just offered (names and times)."""
    context = dict(state.safe_llm_context())
    pending = state.pending_operation_entities if state.operation_type in ACTIVE_WRITE_OPERATIONS and step_open(state) else {}
    if state.operation_type == "reschedule_appointment":
        date_text, time_text = state.new_slot_date or pending.get("date_text"), state.new_slot_time or pending.get("time_text")
    else:
        date_text, time_text = pending.get("date_text") or state.slot_date, pending.get("time_text") or state.slot_time
        if not date_text and state.conversation_focus_capability in {"provider.get_slots", "provider.get_working_hours"}:
            date_text = state.conversation_date_text
    collected = {"specialty_name": pending.get("specialty_name") or state.specialty_name or state.conversation_specialty_name,
                 "doctor_name": pending.get("doctor_name") or state.doctor_name or state.conversation_doctor_name,
                 "service_name": pending.get("service_name") or state.service_name or state.conversation_service_name,
                 "date_text": date_text, "time_text": time_text, "appointment_reference": state.appointment_reference}
    context.update({
        "active_capability": active_capability(state),
        "pending_confirmation": state.awaiting_confirmation,
        "collected_arguments": {k: v for k, v in collected.items() if v is not None},
        "offered_doctors": [n for n in (d.full_name_ar or d.full_name_en for d in state.recent_doctors) if n],
        "offered_services": [n for n in (s.name_ar or s.name_en for s in state.recent_services) if n],
        "offered_specialties": [n for n in (s.name_ar or s.name_en for s in state.recent_specialties) if n],
        "offered_slots": [s.start_time[:5] for s in state.recent_slots if s.start_time],
        "switchable_slot_mode": switchable_slot_mode(state),
    })
    return context


def switchable_slot_mode(state) -> str | None:
    """07C-3 final: the visit mode of the time already chosen, where the workflow switches the mode when the patient changes it
    (reschedule: RescheduleWorkflow._before). None elsewhere: nothing is read by code then."""
    if not step_open(state) or not state.slot_consultation_mode:
        return None
    if state.operation_type == "book_appointment" and state.slot_id and state.doctor_id and state.slot_date and \
            state.booking_kind != "lab" and state.handoff_source != "global" and state.stage != "booking_completed":
        return state.slot_consultation_mode
    if state.operation_type == "reschedule_appointment" and state.new_slot_id and state.doctor_id and state.new_slot_date:
        return state.slot_consultation_mode
    return None


