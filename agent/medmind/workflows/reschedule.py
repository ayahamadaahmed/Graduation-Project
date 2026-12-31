"""Moving one of the patient's own upcoming appointments (doctor or laboratory) to another time, after an explicit yes.

The shared steps are in ``base.ManagedWorkflow``. This file is what is specific to moving: the new day and time (always from the same
doctor), the confirmation, and the write (``reschedule_my_booking`` through ``transaction.send_write``).

A LABORATORY appointment is moved at the same laboratory branch, with the same tests: the Backend cancels it and books it again in one
transaction, so it gets a new reference number and, if the new time cannot be booked, stays exactly as it was. The patient is told about the new
number before the yes. Its free times come from ``lab_times`` (given by the conversation: the public laboratory times of that branch); without
it the patient is told that the change cannot be made from here."""
from __future__ import annotations

from typing import Any

from medmind.resolvers.date import resolve_date
from medmind.resolvers.time import resolve_time_candidates
from medmind.state.context import current_turn_scheduling_fields, invalidate_reschedule_from_field
from medmind.state.models import SessionState, SlotSnapshot
from medmind.state.updater import apply_tool_observation
from medmind.understanding.types import NLUResult
from medmind.visit_mode import note_stated_mode, stated_mode_differs, switched_text, with_mode_notes
from medmind.workflows.appointment_selection import LAB
from medmind.workflows.base import NOT_THIS, ManagedWorkflow, confirmed, denied
from medmind.workflows.transaction import RESCHEDULE, Outcome, awaiting_recovery, not_confirmed_reply, open_request_reply, send_write
from medmind.workflows.types import WorkflowResult
from medmind.workflows.when import clock_text, day_text, slot_text


class TimesUnavailable(RuntimeError):
    """The free times could not be read: the step stays as it was and the patient is told so, never that there are none."""


DATE_STAGE, TIME_STAGE = "awaiting_reschedule_date", "awaiting_reschedule_time"


class RescheduleWorkflow(ManagedWorkflow):
    NAME = "reschedule"
    OPERATION = "reschedule_appointment"
    PENDING_ACTION = "reschedule_booking"
    TERMINAL = frozenset({"reschedule_completed", "reschedule_declined", "reschedule_not_found", "reschedule_not_allowed"})
    TEXT = {"none_found": ("ملقتش عندك حجوزات مؤكدة ينفع نغيّر ميعادها.", "I couldn't find any confirmed appointments to reschedule."),
            "declined": ("تمام، مش هغيّر ميعاد أي حجز.", "Okay, I won't reschedule any appointment.")}

    lab_times: Any = None        # async (branch_id, day) -> the free times of that branch of this laboratory

    def _stages(self) -> dict[str, Any]:
        return {DATE_STAGE: self._handle_date, TIME_STAGE: self._handle_time, self.confirm_stage: self._handle_confirmation}

    def _finish(self, state: SessionState, result: WorkflowResult) -> WorkflowResult:
        return with_mode_notes(state, result, slot_id=state.new_slot_id)

    @staticmethod
    def _wanted(state: SessionState, nlu: NLUResult, field: str) -> str | None:
        return getattr(nlu.entities, field) or state.pending_operation_entities.get(field)

    async def _load_times(self, state: SessionState, day: str) -> None:
        """That day's free times with the same doctor, or at the same branch of the same laboratory, into ``state.recent_slots``."""
        if state.booking_kind != "lab":
            slots = await self.tools.call("list_available_slots", doctor_id=state.doctor_id, slot_date=day, limit=100)
            if isinstance(slots, str):                                   # an error answered as text is not a list of times
                raise TimesUnavailable("doctor")
            apply_tool_observation(state=state, tool_name="list_available_slots", data=slots)
            return
        try:
            rows = await self.lab_times(state.lab_branch_id, day)
        except Exception as exc:  # noqa: BLE001 - whatever the reason, it is not "no times"
            raise TimesUnavailable(type(exc).__name__) from exc
        state.recent_slots = [SlotSnapshot(id=str(r["slot_id"]), doctor_id="", branch_id=str(r["branch_id"]), slot_date=str(r["slot_date"])[:10],
                                           start_time=str(r["start_time"]), end_time=str(r["end_time"]), status="available") for r in rows
                              if str(r["slot_id"]) != state.slot_id]

    def _whom(self, state: SessionState) -> str:
        """"مع د. ..." or "في معمل ..."."""
        if state.booking_kind == "lab":
            return self._say(state, f"في {state.lab_place_name}", f"at {state.lab_place_name}")
        return self._say(state, f"مع {state.doctor_name}", f"with {state.doctor_name}")

    # ---------------------------------------------------------------------------------------------------------------- mid-turn changes
    async def _before(self, state: SessionState, nlu: NLUResult, user_message: str) -> WorkflowResult | None:
        """The patient changed between in person and online after choosing a new time: that time is dropped and the day's times are shown again. Another day
        for a day that had nothing free: the hour that was asked for is meant for it too."""
        if state.stage == DATE_STAGE and nlu.entities.date_text and not nlu.entities.time_text:
            nlu.entities.time_text = state.pending_operation_entities.get("time_text")
        if state.booking_kind == "lab":                              # a laboratory visit has no online form
            return None
        open_request = awaiting_recovery(state)
        if open_request is not None and state.new_slot_id and stated_mode_differs(state, user_message):
            return open_request_reply(state, open_request)            # 07C-3 final: the open move's new time is kept
        if not (note_stated_mode(state, user_message) and state.new_slot_id and state.doctor_id and state.new_slot_date):
            return None
        state.new_slot_id = state.new_slot_time = state.slot_consultation_mode = state.pending_action = None
        state.awaiting_confirmation = False
        remembered = dict(state.pending_operation_entities or {})          # 07C-3 final: the dropped time's words are dropped too
        if remembered.pop("time_text", None) is not None:
            state.pending_operation_entities = remembered
        slots = await self.tools.call("list_available_slots", doctor_id=state.doctor_id, slot_date=state.new_slot_date, limit=100)
        apply_tool_observation(state=state, tool_name="list_available_slots", data=slots)
        times = [slot_text(state, slot) for slot in state.recent_slots]
        state.stage = TIME_STAGE if times else DATE_STAGE
        return WorkflowResult(reply=switched_text(state, times), response_type="ask_reschedule_time" if times else "ask_reschedule_date",
                              data={"date": state.new_slot_date, "available_times": times})

    async def _reconcile(self, state: SessionState, nlu: NLUResult) -> WorkflowResult | None:
        """A new day or time said while another is being asked or confirmed ("actually Thursday", "make it 5 PM instead") replaces the target."""
        if state.stage not in {DATE_STAGE, TIME_STAGE, self.confirm_stage}:
            return None
        supplied = current_turn_scheduling_fields(nlu)
        if "date_text" in supplied:
            field, stage, handler = "date_text", DATE_STAGE, self._handle_date
        elif "time_text" in supplied and (state.new_slot_date or state.pending_operation_entities.get("date_text")):
            field, stage, handler = "time_text", TIME_STAGE, self._handle_time
        else:
            return None
        invalidate_reschedule_from_field(state=state, field_name=field)
        state.awaiting_confirmation = False
        state.pending_action = None
        state.stage = stage
        return await handler(state, nlu)

    # ---------------------------------------------------------------------------------------------------------------- the chosen appointment
    async def _on_found(self, state: SessionState, nlu: NLUResult, booking: dict[str, Any]) -> WorkflowResult:
        status = str(booking.get("status") or "").strip().lower()
        lab = booking.get("appointment_kind") == LAB
        if status != "confirmed" or lab and self.lab_times is None:
            state.awaiting_confirmation = False
            state.pending_action = None
            state.stage = "reschedule_not_allowed"
            if status == "confirmed":                                     # a laboratory appointment
                return WorkflowResult(reply=self._say(state, "تغيير ميعاد حجز المعمل مش متاح من هنا. ممكن نلغي الحجز ده ونحجز ميعاد جديد.",
                                                      "A laboratory appointment cannot be moved from here. You can cancel it and book a new time if you like."),
                                      response_type="reschedule_lab_unsupported")
            return WorkflowResult(reply=self._say(state, "الحجز ده مش في حالة تسمح بتغيير الميعاد.", "This booking is not in a state that can be rescheduled."),
                                  response_type="reschedule_not_allowed", data={"booking_status": status})
        if not (booking.get("lab_slot_id") and booking.get("branch_id") if lab else booking.get("doctor_id") and booking.get("slot_id")):
            return WorkflowResult(reply=self._say(state, "بيانات الحجز ناقصة ومش قادر أحدد الميعاد الحالي.", "The booking data is incomplete, so I can't determine the current appointment slot."),
                                  response_type="reschedule_booking_data_incomplete")
        state.booking_kind = "lab" if lab else "doctor"
        state.lab_branch_id = str(booking["branch_id"]) if lab else None
        state.lab_place_name, state.lab_branch_name = (booking.get("lab_name") or self._say(state, "المعمل", "the laboratory"), booking.get("branch_name")) if lab else (None, None)
        state.lab_test_names = [str(name) for name in booking.get("test_names") or []][:5] if lab else []
        state.doctor_id = None if lab else str(booking["doctor_id"])
        state.doctor_name = None if lab else booking.get("doctor_name")
        state.service_id = str(booking["service_id"]) if booking.get("service_id") else None
        state.service_name = booking.get("service_name")
        state.slot_id = str(booking["lab_slot_id" if lab else "slot_id"])
        state.slot_date = str(booking["scheduled_date"]) if booking.get("scheduled_date") else None
        state.slot_time = str(booking["start_time"])[:5] if booking.get("start_time") else None
        state.new_slot_id = state.new_slot_date = state.new_slot_time = state.pending_action = None
        state.recent_slots = []
        state.awaiting_confirmation = False
        self._only_describes_it(state, nlu)
        if self._wanted(state, nlu, "date_text"):
            return await self._handle_date(state, nlu)
        if self._wanted(state, nlu, "time_text") and state.slot_date:                 # "غير ميعادي للساعة 5": the same day, shown for the yes like any other
            state.pending_operation_entities["date_text"] = state.slot_date[:10]
            return await self._handle_date(state, nlu)
        state.stage = DATE_STAGE
        return WorkflowResult(reply=self._say(state, f"الميعاد الحالي {self._whom(state)} يوم {day_text(state, state.slot_date)} الساعة {clock_text(state, state.slot_time)}. الميعاد الجديد يوم إيه؟",
                                              f"The current appointment {self._whom(state)} is on {day_text(state, state.slot_date)} at {clock_text(state, state.slot_time)}. What new date would you like?"),
                              response_type="ask_reschedule_date",
                              data={"appointment_reference": state.appointment_reference, "doctor_id": state.doctor_id, "old_slot_id": state.slot_id,
                                    "old_date": state.slot_date, "old_time": state.slot_time})

    @staticmethod
    def _only_describes_it(state: SessionState, nlu: NLUResult) -> None:
        """"غير ميعاد بكرة" about an appointment that IS tomorrow says which one, not where to: then the new day is still asked for."""
        kept = state.pending_operation_entities
        day, clock = kept.get("date_text"), kept.get("time_text")
        if nlu.entities.date_text or nlu.entities.time_text or not day or not state.slot_date:
            return
        found = resolve_date(day)
        if found is not None and found.isoformat() == state.slot_date[:10] and (not clock or state.slot_time in resolve_time_candidates(clock)):
            kept.pop("date_text", None)
            kept.pop("time_text", None)

    # ---------------------------------------------------------------------------------------------------------------- the new day and time
    async def _handle_date(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        def ask(ar: str, en: str, response_type: str) -> WorkflowResult:
            state.stage = DATE_STAGE
            return WorkflowResult(reply=self._say(state, ar, en), response_type=response_type)

        text = self._wanted(state, nlu, "date_text")
        if not text:
            return ask("أنهي يوم أو تاريخ جديد يناسب حضرتك؟", "Please tell me the new date you prefer.", "ask_reschedule_date")
        day = resolve_date(text)
        if day is None:
            return ask("مش قادر أحدد التاريخ ده. ممكن مثلاً بكرة، بعد بكرة، أو تاريخ زي 20/8.",
                       "I couldn't understand that date. You can say tomorrow, the day after tomorrow, or a date such as 20/8.", "invalid_reschedule_date")
        if state.booking_kind != "lab" and not state.doctor_id:
            return WorkflowResult(reply=self._say(state, "مش قادر أحدد الدكتور المرتبط بالحجز.", "I can't determine the doctor associated with the booking."),
                                  response_type="reschedule_doctor_missing")
        await self._load_times(state, day.isoformat())
        state.new_slot_date, said = day.isoformat(), day_text(state, day.isoformat())
        if state.recent_slots and self._wanted(state, nlu, "time_text"):
            return await self._handle_time(state, nlu)
        state.new_slot_id = state.new_slot_time = None
        if not state.recent_slots:                                       # the time that was asked for stays for the next day; this day does not
            state.pending_operation_entities.pop("date_text", None)
            return ask(f"مفيش مواعيد متاحة {self._whom(state)} يوم {said}. نشوف يوم تاني؟",
                       f"There are no available times {self._whom(state)} on {said}. Would you like another date?", "no_reschedule_slots")
        times = [slot_text(state, slot) for slot in state.recent_slots]
        state.stage = TIME_STAGE
        return WorkflowResult(reply=self._say(state, f"المواعيد المتاحة يوم {said}: " + "، ".join(times) + ". أنهي ساعة تناسب حضرتك؟",
                                              f"Available times on {said}: " + ", ".join(times) + ". Which time would you like?"),
                              response_type="ask_reschedule_time", data={"new_date": state.new_slot_date, "available_times": times})

    async def _handle_time(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        def ask(ar: str, en: str, response_type: str, stage: str = TIME_STAGE) -> WorkflowResult:
            state.stage = stage
            return WorkflowResult(reply=self._say(state, ar, en), response_type=response_type)

        text = self._wanted(state, nlu, "time_text")
        if not text:
            return ask("أنهي ساعة من المواعيد المتاحة؟", "Please choose one of the available times.", "ask_reschedule_time")
        if not state.recent_slots:
            return ask("محتاجين نختار التاريخ الجديد الأول.", "We need to choose the new date first.", "reschedule_date_required", DATE_STAGE)
        wanted = resolve_time_candidates(text)
        if not wanted:
            return ask("مش قادر أحدد الساعة دي. أنهي وقت من المواعيد المتاحة؟", "I couldn't understand that time. Please choose one of the available times.", "invalid_reschedule_time")
        matches = [slot for slot in state.recent_slots if slot.start_time[:5] in wanted]
        if not matches:
            offered = [slot_text(state, slot) for slot in state.recent_slots]
            said = day_text(state, state.new_slot_date) if state.new_slot_date else None
            state.pending_operation_entities.pop("time_text", None)
            return ask(f"الساعة دي مش متاحة{f' يوم {said}' if said else ''}. المواعيد المتاحة هي: " + "، ".join(offered) + ". أنهي ميعاد يناسب حضرتك؟",
                       f"That time isn't available{f' on {said}' if said else ''}. Available times are: " + ", ".join(offered) + ". Which one would you like?", "reschedule_time_not_available")
        if len(matches) > 1:
            both = [slot_text(state, slot) for slot in matches]
            return ask("لقيت أكتر من ميعاد ممكن يقصدهم الوقت ده: " + "، ".join(both) + ". تقصد أنهي واحد؟",
                       "I found more than one matching time: " + ", ".join(both) + ". Which one do you mean?", "ambiguous_reschedule_time")
        chosen = matches[0]
        if str(chosen.id) == state.slot_id:
            return ask("ده نفس ميعاد الحجز الحالي. محتاجين ميعاد مختلف.", "That is already your current appointment time. Please choose a different slot.", "same_reschedule_slot")
        state.new_slot_id, state.new_slot_date, state.new_slot_time = str(chosen.id), chosen.slot_date, chosen.start_time[:5]
        state.pending_operation_entities.pop("date_text", None)
        state.pending_operation_entities.pop("time_text", None)
        return self._prepare_confirmation(state)

    def _prepare_confirmation(self, state: SessionState) -> WorkflowResult:
        needed = {"appointment_reference": state.appointment_reference, "phone": state.phone, "with": state.doctor_id or state.lab_branch_id, "old_slot_id": state.slot_id,
                  "old_date": state.slot_date, "old_time": state.slot_time, "new_slot_id": state.new_slot_id, "new_date": state.new_slot_date,
                  "new_time": state.new_slot_time}
        missing = [key for key, value in needed.items() if not value]
        if missing:
            return WorkflowResult(reply=self._say(state, "فيه بيانات ناقصة قبل تأكيد تغيير الميعاد.", "Some information is missing before confirming the reschedule."),
                                  response_type="reschedule_data_incomplete", data={"missing": missing})
        state.stage = self.confirm_stage
        state.awaiting_confirmation = True
        state.pending_action = self.PENDING_ACTION
        reply = self._say(
            state,
            f"ده تغيير الميعاد:\n\n{self._what(state)}\nالميعاد الحالي: {day_text(state, state.slot_date)} الساعة {clock_text(state, state.slot_time)}\n\nالميعاد الجديد: {day_text(state, state.new_slot_date)} الساعة {clock_text(state, state.new_slot_time)}{self._new_number(state)}\n\nأأكد تغيير الميعاد؟",
            f"Please review the appointment change:\n\n{self._what(state)}\nCurrent date: {day_text(state, state.slot_date)}\nCurrent time: {clock_text(state, state.slot_time)}\n\nNew date: {day_text(state, state.new_slot_date)}\nNew time: {clock_text(state, state.new_slot_time)}{self._new_number(state)}\n\nWould you like me to confirm the change?")
        return WorkflowResult(reply=reply, response_type="reschedule_confirmation",
                              data={"appointment_reference": state.appointment_reference, "old_slot_id": state.slot_id, "old_date": state.slot_date,
                                    "old_time": state.slot_time, "new_slot_id": state.new_slot_id, "new_date": state.new_slot_date, "new_time": state.new_slot_time})

    def _what(self, state: SessionState) -> str:
        if state.booking_kind != "lab":
            return self._say(state, f"الدكتور: {state.doctor_name}", f"Doctor: {state.doctor_name}")
        tests = "، ".join(state.lab_test_names) if state.language != "en" else ", ".join(state.lab_test_names)
        return self._say(state, f"المعمل: {state.lab_place_name}", f"Laboratory: {state.lab_place_name}") + (
            self._say(state, f"\nالتحاليل: {tests}", f"\nTests: {tests}") if tests else "")

    def _new_number(self, state: SessionState) -> str:
        """Said before the yes: a laboratory appointment is cancelled and booked again."""
        return "" if state.booking_kind != "lab" else self._say(state, "\n\nالحجز هياخد رقم جديد بدل الرقم الحالي. ولو الميعاد الجديد ما اتحجزش، الحالي هيفضل زي ما هو.",
                                                                "\n\nThe booking will get a new number. If the new time cannot be booked, the current appointment stays as it is.")

    async def _reconfirm(self, state: SessionState, nlu: NLUResult) -> WorkflowResult:
        return self._prepare_confirmation(state)

    # ---------------------------------------------------------------------------------------------------------------- the write
    async def _handle_confirmation(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        if NOT_THIS.search(user_message):
            return self._not_this_one(state)
        if denied(nlu):
            state.awaiting_confirmation = False
            state.pending_action = None
            state.stage = "reschedule_declined"
            state.new_slot_id = state.new_slot_date = state.new_slot_time = None
            state.recent_slots = []
            return WorkflowResult(reply=self._say(state, "تمام، مش هغير ميعاد الحجز.", "Okay, I won't change the appointment time."), response_type="reschedule_not_confirmed")
        if not confirmed(nlu):
            return WorkflowResult(reply=self._say(state, "أأكد تغيير الميعاد؟ الرد بـ «أيوه» أو «لأ».", "Would you like me to confirm the reschedule? Please answer yes or no."),
                                  response_type="ask_reschedule_confirmation")
        if not state.awaiting_confirmation or state.pending_action != self.PENDING_ACTION:
            return WorkflowResult(reply=self._say(state, "مفيش تغيير ميعاد جاهز للتأكيد حالياً.", "There is no reschedule ready for confirmation."), response_type="no_pending_reschedule")
        missing = [key for key, value in {"phone": state.phone, "appointment_reference": state.appointment_reference, "new_slot_id": state.new_slot_id}.items() if not value]
        if missing:
            return WorkflowResult(reply=self._say(state, "فيه بيانات ناقصة ومينفعش أنفذ تغيير الميعاد.", "Some required information is missing, so the appointment cannot be rescheduled."),
                                  response_type="reschedule_data_incomplete", data={"missing": missing})
        verification = await self._write_gate(state)
        if verification is not None:
            return verification
        old = {"old_slot_id": state.slot_id, "old_date": state.slot_date, "old_time": state.slot_time}
        write = await send_write(self.tools, state, kind=RESCHEDULE, tool="reschedule_my_booking", credential=state.patient_credential, journal=self.journal,
                                 arguments={"phone": state.phone, "appointment_reference": state.appointment_reference, "new_slot_id": state.new_slot_id})
        if write.outcome is not Outcome.CONFIRMED:
            from medmind.workflows.slot_refusal import reschedule_slot_refused, slot_gone

            if slot_gone(write, RESCHEDULE):              # 07C-3: the new time was refused: other times of that day, and a new "yes"
                return await reschedule_slot_refused(self._load_times, state, write, time_stage=TIME_STAGE, date_stage=DATE_STAGE)
            renewed = await self._new_proof(state, write)
            if renewed is not None:
                return renewed
            return not_confirmed_reply(state, write, RESCHEDULE, response_type="reschedule_slot_mismatch" if write.code == "SLOT_MISMATCH" else "reschedule_unconfirmed")
        result = write.data
        state.appointment_reference = str(result.get("appointment_reference"))
        state.slot_id = str(result.get("new_slot_id"))
        state.slot_date = str(result.get("scheduled_date") or state.new_slot_date)
        state.slot_time = str(result.get("start_time") or state.new_slot_time or "")[:5]
        state.new_slot_id = state.new_slot_date = state.new_slot_time = state.pending_action = None
        state.awaiting_confirmation = False
        state.candidate_appointments = []
        state.recent_slots = []
        state.stage = "reschedule_completed"
        return WorkflowResult(reply=self._say(state, f"تم تغيير ميعاد الحجز بنجاح. الميعاد الجديد: {day_text(state, state.slot_date)} الساعة {clock_text(state, state.slot_time)}.",
                                              f"The appointment was rescheduled successfully. New appointment: {day_text(state, state.slot_date)} at {clock_text(state, state.slot_time)}.")
                              + (self._say(state, f" رقم الحجز الجديد: {state.appointment_reference}", f" New booking reference: {state.appointment_reference}")
                                 if state.booking_kind == "lab" else ""),
                              response_type="booking_rescheduled",
                              data={"appointment_reference": state.appointment_reference, **old, "new_slot_id": state.slot_id, "new_date": state.slot_date,
                                    "new_time": state.slot_time, "backend_result": result})
