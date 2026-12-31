"""Cancelling one of the patient's own upcoming appointments (doctor or laboratory), after an explicit yes.

The shared steps (the phone and its code, the list, which appointment) are in ``base.ManagedWorkflow``. This file is what is specific to
cancelling: the review of the chosen appointment, the confirmation, and the write (``cancel_my_booking``, through ``transaction.send_write``:
one idempotency key, and an unknown outcome is never reported as "nothing was cancelled")."""
from __future__ import annotations

from typing import Any

from medmind.state.models import SessionState
from medmind.understanding.types import NLUResult
from medmind.workflows.appointment_selection import LAB
from medmind.workflows.base import NOT_THIS, ManagedWorkflow, confirmed, denied
from medmind.workflows.transaction import CANCEL, Outcome, not_confirmed_reply, send_write, unresolved
from medmind.workflows.types import WorkflowResult
from medmind.workflows.when import clock_text, day_text


class CancelWorkflow(ManagedWorkflow):
    NAME = "cancel"
    OPERATION = "cancel_appointment"
    TERMINAL = frozenset({"cancel_completed", "cancel_declined", "cancel_not_found"})
    PENDING_ACTION = "cancel_booking"
    BY_WHEN = True
    TEXT = {"none_found": ("ملقتش عندك حجوزات حالية ينفع تتلغي.", "I couldn't find any active appointments to cancel."),
            "declined": ("تمام، مش هلغي أي حجز.", "Okay, I won't cancel any appointment.")}

    def _stages(self) -> dict[str, Any]:
        return {self.confirm_stage: self._handle_confirmation}

    async def _on_found(self, state: SessionState, nlu: NLUResult, booking: dict[str, Any]) -> WorkflowResult:
        state.stage = self.confirm_stage
        state.awaiting_confirmation = True
        state.pending_action = self.PENDING_ACTION
        return WorkflowResult(reply=self._review(state, booking), response_type="cancel_confirmation", data={"booking": booking})

    async def _reconfirm(self, state: SessionState, nlu: NLUResult) -> WorkflowResult:
        return await self._lookup(state, nlu)

    @staticmethod
    def _review_lines(state: SessionState, booking: dict[str, Any], en: bool) -> list[str]:
        if booking.get("appointment_kind") == LAB:
            tests = "، ".join(str(t) for t in booking.get("test_names") or []) or "-"
            first = [f"Laboratory: {booking.get('lab_name') or '-'}", f"Tests: {tests}"] if en else [f"المعمل: {booking.get('lab_name') or '-'}", f"التحاليل: {tests}"]
        else:
            first = ([f"Doctor: {booking.get('doctor_name') or '-'}", f"Service: {booking.get('service_name') or '-'}"] if en else
                     [f"الدكتور: {booking.get('doctor_name') or '-'}", f"الخدمة: {booking.get('service_name') or '-'}"])
        day, at = day_text(state, booking.get("scheduled_date")) or "-", clock_text(state, booking.get("start_time")) or "-"
        number = [f"Booking number: {state.appointment_reference}"] if en else [f"رقم الحجز: {state.appointment_reference}"]
        return first + ([f"Date: {day}", f"Time: {at}"] if en else [f"التاريخ: {day}", f"الساعة: {at}"]) + (number if state.appointment_reference and state.channel != "voice" else [])

    def _review(self, state: SessionState, booking: dict[str, Any]) -> str:
        en = state.language == "en"
        lines = "\n".join(self._review_lines(state, booking, en))
        return (f"Please review the appointment before cancellation:\n\n{lines}\n\nWould you like me to cancel it?" if en else
                f"دي بيانات الحجز قبل الإلغاء:\n\n{lines}\n\nأأكد إلغاء الحجز؟")

    async def _handle_confirmation(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        if NOT_THIS.search(user_message):
            return self._not_this_one(state)
        if denied(nlu):
            state.awaiting_confirmation = False
            state.pending_action = None
            state.candidate_appointments = []
            state.stage = "cancel_declined"
            return WorkflowResult(reply=self._say(state, "تمام، مش هلغي الحجز.", "Okay, I won't cancel the booking."), response_type="cancel_not_confirmed")
        if not confirmed(nlu):
            return WorkflowResult(reply=self._say(state, "أأكد إلغاء الحجز؟ الرد بـ «أيوه» أو «لأ».", "Would you like me to cancel the booking? Please answer yes or no."),
                                  response_type="ask_cancel_confirmation")
        if not state.awaiting_confirmation or state.pending_action != self.PENDING_ACTION:
            return WorkflowResult(reply=self._say(state, "مفيش إلغاء حجز جاهز للتأكيد حالياً.", "There is no cancellation ready for confirmation."), response_type="no_pending_cancellation")
        if not state.phone or not state.appointment_reference:
            return WorkflowResult(reply=self._say(state, "فيه بيانات ناقصة ومينفعش أنفذ الإلغاء.", "Some required information is missing, so cancellation cannot be executed."),
                                  response_type="cancel_data_incomplete")
        verification = await self._write_gate(state)
        if verification is not None:
            return verification
        write = await send_write(self.tools, state, kind=CANCEL, tool="cancel_my_booking", credential=state.patient_credential, journal=self.journal,
                                 arguments={"phone": state.phone, "appointment_reference": state.appointment_reference})
        if write.outcome is not Outcome.CONFIRMED:
            return await self._new_proof(state, write) or not_confirmed_reply(state, write, CANCEL, response_type="cancel_unconfirmed")
        state.awaiting_confirmation = False
        state.pending_action = None
        state.candidate_appointments = []
        state.stage = "cancel_completed"
        return WorkflowResult(reply=self._say(state, "تم إلغاء الحجز بنجاح.", "The booking was cancelled successfully."), response_type="booking_cancelled",
                              data={"appointment_reference": state.appointment_reference, "backend_result": write.data})
