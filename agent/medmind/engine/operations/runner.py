"""One step of a booking, cancellation or change at one place, with the rules that hold for every write.

``Operations`` is what a place offers the one conversation: its MCP session (its own credentials, its tools only), the store of the open
steps and the three workflows. It has no planner, no history and no replies of its own.

The rules, unchanged from the provider engine: one message of a step at a time (also across workers); everything a model may see goes
through the privacy filter; an unresolved write comes before anything else; a failed read leaves the step as it was, a turn in which a
write happened is never undone; an emergency raised meanwhile stops the step; every write is journaled before it is sent.
"""
from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass
from typing import Any

from medmind import privacy
from medmind.core.mcp_reconnect import MCPConnectionLostError
from medmind.core.tool_errors import MCPToolError
from medmind.core.tool_executor import MCPToolTimeoutError
from medmind.engine.language import resolve_conversation_language
from medmind.engine.operations.booking import BookingSteps
from medmind.engine.operations.reading import Reading, read_message
from medmind.understanding.expected_input import CONFIRMATION_STAGES, no_progress_help
from medmind.understanding.types import NLUResult
from medmind.workflows.base import confirmed
from medmind.workflows.cancel import CancelWorkflow
from medmind.workflows.patient_verification_gate import PatientVerificationGate, code_step_keeps_turn, delivery_note
from medmind.workflows.reschedule import RescheduleWorkflow, TimesUnavailable
from medmind.workflows.transaction import (CANCEL, RESCHEDULE, StateStoreJournal, awaiting_recovery, declines, reconcile_by_list,
                                           set_aside_reply, stop_workflow, unresolved)

logger = logging.getLogger("uvicorn.error")

STEP_WAIT_SECONDS = 40.0
KIND = {"book_appointment": "book", "cancel_appointment": "cancel", "reschedule_appointment": "reschedule"}
# the step is over: the conversation goes on without it
_DONE = {"booking_completed": "completed", "cancel_completed": "completed", "reschedule_completed": "completed",
         "booking_cancelled_before_create": "stopped", "cancel_declined": "stopped", "cancel_not_found": "stopped", "reschedule_declined": "stopped",
         "reschedule_not_found": "stopped", "reschedule_not_allowed": "stopped", "handoff_verified_hold": "held", "booking_refused": "refused",
         "booking_slot_unavailable": "slot_taken", "lab_slot_unavailable": "slot_taken",
         "lab_test_unavailable": "lab_refused", "lab_booking_unavailable": "lab_unavailable"}

# what a step asks, said again after a question beside it or a message that could not be read
_ASKS = {
    "awaiting_national_id": ("ممكن الرقم القومي للمريض؟ 14 رقم.", "Please send the patient's 14-digit national ID."),
    "awaiting_phone": ("ممكن رقم الموبايل؟ هنبعت عليه كود تأكيد.", "What is the mobile number? We will send a verification code to it."),
    "awaiting_phone_confirmation": ("رقم الموبايل اللي اتقال صح؟ أيوه ولا لأ؟", "Was the mobile number I read back correct, yes or no?"),
    "awaiting_verification_code": ("ممكن الكود اللي وصل على الموبايل؟", "What is the code that arrived on the mobile?"),
    "awaiting_patient_name": ("ممكن اسم المريض بالكامل؟", "What is the patient's full name?"),
    "awaiting_confirmation": ("نأكد الحجز؟", "Shall we confirm the booking?"),
    "awaiting_cancel_national_id": ("ممكن رقم الموبايل اللي اتحجز بيه؟", "What mobile number was the appointment booked with?"),
    "awaiting_reschedule_national_id": ("ممكن رقم الموبايل اللي اتحجز بيه؟", "What mobile number was the appointment booked with?"),
    "awaiting_cancel_booking_selection": ("أنهي حجز فيهم نلغيه؟", "Which of those appointments should I cancel?"),
    "awaiting_reschedule_booking_selection": ("أنهي حجز فيهم نغيره؟", "Which of those appointments should I change?"),
    "awaiting_cancel_identity": ("ممكن الرقم القومي لصاحب الحجز، أو رقم الحجز؟", "What is the patient's national ID, or the booking number?"),
    "awaiting_reschedule_identity": ("ممكن الرقم القومي لصاحب الحجز، أو رقم الحجز؟", "What is the patient's national ID, or the booking number?"),
    "awaiting_cancel_confirmation": ("أأكد إلغاء الحجز؟", "Would you like me to cancel the appointment?"),
    "awaiting_reschedule_confirmation": ("أأكد تغيير الميعاد؟", "Would you like me to confirm the change?"),
    "awaiting_reschedule_date": ("نغيره ليوم إيه؟", "Which day should I move it to?"),
    "awaiting_reschedule_time": ("نغيره للساعة كام؟", "What time should I move it to?"),
}


def ask_again(state: Any) -> str | None:
    text = _ASKS.get(state.stage)
    return None if text is None else text[1] if state.language == "en" else text[0]


@dataclass
class StepResult:
    """``outcome``: open (the step goes on) | completed | stopped | refused (nothing booked, the choice kept) | slot_taken | lab_refused | lab_unavailable | leave (see ``reading``)."""
    outcome: str
    reply: str | None
    response_type: str | None
    stage: str
    operation: str
    language: str
    reference: str | None = None
    reading: Reading | None = None


def _with_delivery(state: Any, code_before: str | None, result: StepResult) -> StepResult:
    """When this message started a new code: how it is delivered, if that is not a message to the mobile."""
    note = delivery_note(state) if state.verification_challenge_id and state.verification_challenge_id != code_before else ""
    if note and result.reply:
        result.reply = f"{result.reply}\n{note}"
    return result


class Operations:
    def __init__(self, *, tenant_id: str, tools: Any, state_store: Any, whose: Any = None) -> None:
        self.tenant_id, self.tools, self.state_store = tenant_id, tools, state_store
        journal = StateStoreJournal(state_store)
        self.workflows = {"book_appointment": BookingSteps(tools=tools, journal=journal), "cancel_appointment": CancelWorkflow(tools=tools, journal=journal),
                          "reschedule_appointment": RescheduleWorkflow(tools=tools, journal=journal)}
        for name in ("cancel_appointment", "reschedule_appointment"):
            self.workflows[name].whose = whose

    async def step(self, *, session_id: str, message: str, context: Any, models: Any, lab_times: Any = None, review_heard: bool = True) -> StepResult | None:
        """The patient's next message to the open step. None: there is no such step (any more) for this place. ``review_heard`` False: a phone call in which the
        whole review was not played yet, so nothing in this message counts as the yes to it, however it is read."""
        self.workflows["reschedule_appointment"].lab_times = lab_times
        async with self.state_store.turn(session_id, timeout=STEP_WAIT_SECONDS) as owned:
            state = await self.state_store.get(session_id)
            if state is None or state.tenant_id != self.tenant_id or state.handoff_source != "global" or state.booking_writes_allowed \
                    or state.operation_type not in self.workflows:
                return None
            if not owned:
                return self._result(state, "open", self._say(state, "لسه بشتغل على الرسالة اللي فاتت. ممكن الرسالة تاني بعد ثواني؟",
                                                             "I am still working on your previous message. Please wait a few seconds and send it again."),
                                    "previous_message_in_progress")
            with privacy.turn():
                privacy.remember_fields(state.model_dump(mode="json"))
                if state.stage.startswith("awaiting_patient_name"):
                    privacy.remember("name", message)
                async with self._kept_on_failure(state) as failure:
                    code_before = state.verification_challenge_id
                    result = _with_delivery(state, code_before, await self._step(state, message, context, models, review_heard))
                if failure:
                    result = failure[0]
                await self.state_store.save(state)
                return result

    async def resume(self, *, session_id: str) -> StepResult | None:
        """A booking just opened, with the patient of the one before it (same conversation, same place): its first message, or None when the
        ordinary first question is right."""
        async with self.state_store.turn(session_id, timeout=STEP_WAIT_SECONDS) as owned:
            state = await self.state_store.get(session_id) if owned else None
            if state is None or state.operation_type != "book_appointment" or unresolved(state) is not None:
                return None
            before = state.model_copy(deep=True)
            with privacy.turn():
                privacy.remember_fields(state.model_dump(mode="json"))
                try:
                    result = await self.workflows["book_appointment"].resume(state)
                except Exception as exc:  # noqa: BLE001 - then it starts with its first question
                    logger.warning("operation_resume_failed error_type=%s", type(exc).__name__)
                    return None
                if result is None:
                    await self.state_store.save(before)
                    return None
                await self.state_store.save(state)
                return _with_delivery(state, before.verification_challenge_id, self._result(state, "open", result.reply, result.response_type))

    async def begin_manage(self, *, session_id: str, phone: str) -> StepResult | None:
        """A cancellation or change just opened, for a mobile this conversation proved at this place: the code for managing goes to it at once
        (the credential of a booking opens no appointment). None: the mobile is asked for as usual."""
        async with self.state_store.turn(session_id, timeout=STEP_WAIT_SECONDS) as owned:
            state = await self.state_store.get(session_id) if owned else None
            if state is None or state.operation_type not in ("cancel_appointment", "reschedule_appointment"):
                return None
            workflow = self.workflows[state.operation_type]
            with privacy.turn():
                privacy.remember("number", phone)
                asked = await workflow.start_with(state, phone)
                if asked is None:
                    return None
                await self.state_store.save(state)
                return _with_delivery(state, None, self._result(state, "open", asked.reply, asked.response_type))

    # ---------------------------------------------------------------- the mobile first, the appointment after it (turn/by_mobile.py)
    async def begin_proof(self, *, session_id: str, phone: str) -> bool:
        """This place's code for the mobile was asked for. What it was asked for decides what it opens: viewing and the one operation, or managing."""
        async with self._mine(session_id) as state:
            if state is None:
                return False
            state.phone = phone
            await PatientVerificationGate(self.tools).ensure_verified(state, phone=phone, intent="manage", return_stage=state.stage)
            return bool(state.verification_challenge_id)

    async def prove(self, *, session_id: str, code: str) -> bool:
        """The right code, and only that: a credential was given for this mobile."""
        async with self._mine(session_id) as state:
            if state is None or not state.verification_challenge_id:
                return False
            return await PatientVerificationGate(self.tools).handle_code_turn(state, code) is None and bool(state.patient_credential)

    async def forget_proof(self, *, session_id: str) -> None:
        async with self._mine(session_id) as state:
            if state is not None:
                PatientVerificationGate.forget(state)

    async def open_chosen(self, *, session_id: str, kind: str, reference: str, lab_times: Any = None, when: tuple[str | None, str | None] = (None, None)) -> StepResult | None:
        """The appointment that was chosen from the mobile's list, read again from this place itself. When its credential does not allow this operation
        (or is over) a code for it goes to the same mobile; None when that is not possible now."""
        async with self._mine(session_id) as state:
            if state is None or not state.phone:
                return None
            self.workflows["reschedule_appointment"].lab_times = lab_times
            workflow = self.workflows[f"{kind}_appointment"]
            state.operation_type, state.appointment_reference, state.wanted_kind = workflow.OPERATION, reference, None
            if kind == "reschedule":
                state.pending_operation_entities.update({name: value for name, value in zip(("date_text", "time_text"), when) if value})
            if PatientVerificationGate(self.tools).is_verified(state, phone=state.phone, intent="manage"):
                result = workflow._finish(state, await workflow._lookup(state, NLUResult(intent=workflow.OPERATION, confidence=1.0)))         # a time kept from the first message can already be the review: an online one is said there
            else:
                state.stage = workflow.phone_stage
                result = await workflow.start_with(state, state.phone)
                if result is None:
                    return None
            return _with_delivery(state, None, self._result(state, "open", result.reply, result.response_type))

    @contextlib.asynccontextmanager
    async def _mine(self, session_id: str):
        """The step's own state, saved afterwards; None when it is not this place's, or another message has it."""
        async with self.state_store.turn(session_id, timeout=STEP_WAIT_SECONDS) as owned:
            state = await self.state_store.get(session_id) if owned else None
            if state is None or state.tenant_id != self.tenant_id or state.handoff_source != "global" or state.booking_writes_allowed:
                yield None
                return
            with privacy.turn():
                privacy.remember_fields(state.model_dump(mode="json"))
                yield state
            await self.state_store.save(state)

    async def _step(self, state: Any, message: str, context: Any, models: Any, review_heard: bool = True) -> StepResult:
        if not code_step_keeps_turn(state):
            state.language = resolve_conversation_language(text=message, previous_language=state.language, first_turn=False,
                                                           expects_name=state.stage.startswith("awaiting_patient_name"))
            settled = await self._unresolved_write(state, message)
            if settled is not None:
                return settled
        reading = await read_message(message, state=state, context=context, models=models)
        if reading.kind in ("search", "manage", "stop"):
            pending = awaiting_recovery(state)
            if pending is not None:                       # a write without a known outcome: nothing else starts before it is settled
                return self._result(state, "open", self._say(
                    state, "قبل أي حاجة تانية: لسه مقدرتش أتأكد إذا كان الطلب اللي فات اتنفذ ولا لأ. للتأكد بنفس الطلب (من غير ما يتكرر) الرد بـ «أيوه»، ولو لأ الرد بـ «لأ».",
                    'Before anything else: I still could not confirm whether your last request went through. Reply "yes" and I will check with the same '
                    'request (it will not be done twice), or "no" to leave it.'), "write_outcome_open")
            return self._result(state, "leave", None, None, reading)
        if reading.kind in ("question", "person"):
            return self._result(state, "open", None, None, reading)
        if reading.kind == "unread":
            return self._stalled(state, ask_again(state) or self._say(state, "ممكن توضيح أكتر؟", "Could you say that another way?"), "clarification")
        if not review_heard and state.stage in CONFIRMATION_STAGES and confirmed(reading.nlu):
            return self._result(state, "open", ask_again(state), "review_not_heard")
        result = await self.workflows[state.operation_type].handle(state=state, nlu=reading.nlu, user_message=message)
        if not result.handled:
            return self._result(state, "stopped", None, result.response_type)
        done = _DONE.get(state.stage)
        if done is None and state.operation_type is None:                    # set aside, or nothing left to do
            done = "stopped"
        if done is None:
            return self._stalled(state, result.reply, result.response_type)
        return self._result(state, done, result.reply, result.response_type, reading)

    def _stalled(self, state: Any, reply: str, response_type: str | None) -> StepResult:
        """The same step with the same answer again: also say how to move on."""
        key = f"{state.stage}|{reply}"
        if key == state.stall_key:
            state.stalled_turns += 1
            reply = f"{reply} {no_progress_help(state.language)}"
        else:
            state.stalled_turns = 0
        state.stall_key = key
        return self._result(state, "open", reply, response_type)

    async def _unresolved_write(self, state: Any, message: str) -> StepResult | None:
        """An earlier write with an unknown outcome is looked at first; "no" then never means that nothing was done."""
        pending = unresolved(state)
        if pending is None or pending.status == "set_aside":
            return None
        if pending.kind in (CANCEL, RESCHEDULE) and PatientVerificationGate(self.tools).is_verified(state, phone=state.phone, intent="manage") \
                and await reconcile_by_list(self.tools, state, credential=state.patient_credential):
            cancelled = pending.kind == CANCEL
            state.reset_operation(preserve_patient=True)
            state.stage = "cancel_completed" if cancelled else "reschedule_completed"
            state.confirmed_writes += 1
            return self._result(state, "completed", self._say(state, "اتأكدت من قائمة الحجوزات: " + ("تم إلغاء الحجز." if cancelled else "تم تغيير ميعاد الحجز."),
                                                              "I checked your bookings: " + ("the booking was cancelled." if cancelled else
                                                                                              "the appointment was moved.")), "write_reconciliation",
                                operation="cancel" if cancelled else "reschedule")
        if declines(message):
            operation = KIND.get(state.operation_type, "book")
            return self._result(state, "stopped", set_aside_reply(state, pending).reply, "write_reconciliation", operation=operation)
        return None

    @contextlib.asynccontextmanager
    async def _kept_on_failure(self, state: Any):
        before, failure = state.model_copy(deep=True), []
        try:
            yield failure
        except (MCPToolError, MCPToolTimeoutError, MCPConnectionLostError, TimesUnavailable) as exc:
            logger.warning("operation_step_unavailable error_type=%s", type(exc).__name__)
            if state.confirmed_writes == before.confirmed_writes:            # never undo a turn in which a write happened
                pending, stopping = state.pending_write, state.safety_stop
                state.__dict__.update(before.__dict__)
                state.pending_write, state.safety_stop = pending, stopping
            failure.append(self._result(state, "open", self._say(state, "معلش، فيه عطل مؤقت عندنا. ممكن نجرب تاني بعد شوية؟",
                                                                 "Sorry, we have a temporary problem. Could we try again shortly?"),
                                        "service_unavailable"))
        finally:
            if state.safety_stop:
                state.safety_stop = False
                stop_workflow(state)
                await self.state_store.save(state)

    @staticmethod
    def _say(state: Any, ar: str, en: str) -> str:
        return en if state.language == "en" else ar

    @staticmethod
    def _result(state: Any, outcome: str, reply: str | None, response_type: str | None, reading: Reading | None = None,
                operation: str | None = None) -> StepResult:
        return StepResult(outcome=outcome, reply=reply, response_type=response_type, stage=state.stage, operation=operation or KIND.get(state.operation_type, "book"),
                          language=state.language, reference=state.appointment_reference, reading=reading)
