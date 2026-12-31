"""The steps of a booking whose choice is already made: identity, phone and code, name, summary, the patient's yes, the write.

    awaiting_national_id -> awaiting_phone [-> awaiting_phone_confirmation on a call] -> the one-time code -> [awaiting_patient_name]
    -> awaiting_confirmation -> booking_completed

What is booked (doctor or tests, service, place, time) comes from the verified choice of the Global conversation and never changes here:
another day, doctor or place goes back to the search (operations/reading.py), with nothing written. The rules kept from the provider
engine's workflow: the phone is proven before anything about a patient is read, the national ID's own record is used only when the Backend
says it belongs to that phone, one explicit yes to a summary of exactly what is written, and the one write path (workflows/transaction.py).
"""
from __future__ import annotations

import logging
from typing import Any

from medmind.engine.discovery.replies.doctor import say_date, say_time
from medmind.entity_resolution import normalize as normalize_text
from medmind.resolvers.national_id import resolve_national_id
from medmind.state.models import SessionState
from medmind.understanding.expected_input import is_privacy_stand_in, name_is_from_message
from medmind.understanding.types import NLUResult
from medmind.workflows.base import Workflow, confirmed, denied
from medmind.workflows.display import shown_names
from medmind.workflows.patient_verification_gate import STAGE as CODE_STAGE
from medmind.workflows.patient_verification_gate import normalize_phone_text
from medmind.workflows.transaction import BOOK, Outcome, awaiting_recovery, not_confirmed_reply, recovery_prompt, send_write
from medmind.workflows.types import WorkflowResult

logger = logging.getLogger("uvicorn.error")

_DIGITS = dict(zip("0123456789", "صفر واحد اتنين تلاتة أربعة خمسة ستة سبعة تمانية تسعة".split()))
# "رقم الموبايل غلط": which value is wrong, without the new one -> the step that asks for it again
_ASK_AGAIN = {"provide_patient_name": "awaiting_patient_name", "provide_phone": "awaiting_phone", "provide_national_id": "awaiting_national_id"}


def spoken_phone(phone: str, language: str) -> str:
    """The number as it is read back on a call: 010, 234, 567, 89."""
    digits = "".join(c for c in phone if c.isdigit())
    groups = [g for g in (digits[:3], digits[3:6], digits[6:9], digits[9:11]) if g]
    if language == "en":
        return ", ".join(" ".join(g) for g in groups)
    return "، ".join(" ".join(_DIGITS[d] for d in g) for g in groups)


def is_full_name(value: str | None) -> bool:
    words = normalize_text(value).split() if value else []
    return 2 <= len(words) <= 6 and all(w.isalpha() and len(w) >= 2 for w in words)


class BookingSteps(Workflow):
    def _say(self, state: SessionState, response_type: str, ar: str, en: str, stage: str | None = None, **data: Any) -> WorkflowResult:
        if stage is not None:
            state.stage = stage
            state.awaiting_confirmation, state.pending_action = False, None
        return WorkflowResult(reply=self._message(state.language, ar=ar, en=en), response_type=response_type, data=data or {})

    async def handle(self, *, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        if state.stage == CODE_STAGE:
            return await self._code(state, user_message)
        step = {"awaiting_national_id": self._national_id, "awaiting_phone": self._phone, "awaiting_phone_confirmation": self._phone_read_back,
                "awaiting_patient_name": self._name, "awaiting_confirmation": self._confirmation}.get(state.stage)
        if step is None:
            return WorkflowResult(handled=False, reply="", response_type="no_open_step")
        return await step(state, nlu, user_message)

    async def resume(self, state: SessionState) -> WorkflowResult | None:
        """A new time for a patient who gave and proved everything for the last one (it was taken, or left for another): the summary at once.
        A proof that has expired meanwhile: a new code first. None: something is missing, so the booking starts with its first question."""
        if not all((state.national_id, state.patient_id, state.patient_name, state.phone)):
            return None
        asked = await self._verification_gate().ensure_verified(state, phone=state.phone, intent="book", return_stage="awaiting_confirmation")
        if asked is not None:
            return asked if state.stage == CODE_STAGE else None
        if state.booking_kind == "lab":
            from medmind.workflows.lab_handoff_booking import load_lab_catalog

            refused = await load_lab_catalog(self.tools, state)
            if refused is not None:
                return None
        return self._summary(state)

    # ------------------------------------------------------------------------------------------------ who the booking is for
    async def _national_id(self, state: SessionState, nlu: NLUResult, _message: str) -> WorkflowResult:
        said = nlu.entities.national_id
        if not said:
            return self._say(state, "ask_national_id", "ممكن الرقم القومي للمريض؟ 14 رقم.", "Please send the patient's 14-digit national ID.")
        number = resolve_national_id(said)
        if number is None:
            return self._say(state, "invalid_national_id", "الرقم القومي لازم يكون 14 رقم. ممكن الرقم تاني؟",
                             "The national ID must have 14 digits. Please check it and send it again.")
        if number != state.national_id:                                       # another patient: nothing known about the first one stays
            state.patient_id = state.patient_name = None
            state.pending_patient_profile_updates.clear()
        state.national_id = number
        if state.phone and self._verification_gate().is_verified(state, phone=state.phone, intent="book"):
            return await self._after_verification(state)                      # the number of this conversation is proven already
        state.phone, state.phone_confirmed = None, False
        return self._say(state, "ask_phone", "شكرًا. ورقم الموبايل؟ هنبعت عليه كود تأكيد.",
                         "Thanks. And the mobile number? We will send a verification code to it.", stage="awaiting_phone")

    async def _phone(self, state: SessionState, nlu: NLUResult, _message: str) -> WorkflowResult:
        said = nlu.entities.phone
        if not said:
            return self._say(state, "ask_phone", "ممكن رقم الموبايل؟ هنبعت عليه كود تأكيد.",
                             "What is the mobile number? We will send a verification code to it.")
        number = normalize_phone_text(said)
        if number is None:
            return self._say(state, "invalid_phone", "رقم الموبايل لازم يكون 11 رقم ويبدأ بـ 010 أو 011 أو 012 أو 015. ممكن الرقم تاني؟",
                             "The Egyptian mobile number must have 11 digits and start with 010, 011, 012 or 015. Please send it again.")
        state.phone, state.phone_confirmed = number, False
        if state.channel == "voice":                                          # heard, not typed: read back before a code is sent to it
            return self._read_back(state)
        return await self._prove_phone(state)

    def _read_back(self, state: SessionState) -> WorkflowResult:
        shown = spoken_phone(state.phone, state.language)
        return self._say(state, "phone_confirmation", f"رقم الموبايل اللي هنبعت عليه الكود هو: {shown}. صح؟",
                         f"The mobile number I will send the code to is {shown}. Is that correct?", stage="awaiting_phone_confirmation")

    async def _phone_read_back(self, state: SessionState, nlu: NLUResult, message: str) -> WorkflowResult:
        if nlu.entities.phone:
            return await self._phone(state, nlu, message)
        if denied(nlu) or nlu.intent == "provide_phone":
            state.phone = None
            return self._say(state, "ask_phone_again", "تمام، ممكن رقم الموبايل الصح من البداية؟",
                             "Okay. Please say the correct mobile number from the beginning.", stage="awaiting_phone")
        return await self._prove_phone(state) if confirmed(nlu) else self._read_back(state)

    async def _prove_phone(self, state: SessionState) -> WorkflowResult:
        if state.booking_kind == "lab":                                       # before a code is asked for: can this service book a test at all?
            from medmind.workflows.lab_handoff_booking import lab_booking_unavailable, lab_tool_ready

            if not await lab_tool_ready(self.tools):
                return lab_booking_unavailable(state)
        state.phone_confirmed = True
        asked = await self._verification_gate().ensure_verified(state, phone=state.phone, intent="book", return_stage="awaiting_phone")
        return asked if asked is not None else await self._after_verification(state)

    async def _code(self, state: SessionState, message: str) -> WorkflowResult:
        asked = await self._verification_gate().handle_code_turn(state, message)
        if asked is not None:
            return asked
        pending = awaiting_recovery(state)
        if pending is not None:                                               # an earlier write has no known outcome: a code is not a yes
            return recovery_prompt(state, pending, stage="awaiting_confirmation", pending_action="create_booking")
        if state.verification_return_stage == "awaiting_confirmation" and state.patient_id and state.patient_name:
            return self._summary(state)                                       # the proof had expired: the same summary, a new yes
        return await self._after_verification(state)

    async def _after_verification(self, state: SessionState) -> WorkflowResult:
        """The number is proven. The patient's own record is used only when the Backend says it has THIS number; in every other case, and on
        any failure, the name is asked in the same words, so nothing tells the cases apart."""
        try:
            found = await self.tools.call("get_verified_patient_profile", _patient_credential=state.patient_credential, phone=state.phone,
                                          national_id=state.national_id)
        except Exception as exc:  # noqa: BLE001 - not used then: the name is asked
            logger.info("booking_profile_unavailable error=%s", type(exc).__name__)
            found = None
        name = found.get("display_name") if isinstance(found, dict) and found.get("match") is True else None
        if isinstance(name, str) and name.strip():
            language = found.get("preferred_language")
            state.patient_name = name.strip()
            state.verified_profile_language = language if language in ("ar", "en") else None
            summary = await self._resolve_patient(state)
            summary.reply = self._message(state.language, ar="تمام، الرقم اتأكد وملف المريض موجود عندنا.\n",
                                          en="Thanks, the mobile number is verified and we found the patient's file.\n") + summary.reply
            return summary
        state.patient_name = state.verified_profile_language = None
        return self._say(state, "ask_patient_name", "تمام، الرقم اتأكد. ممكن اسم المريض بالكامل؟",
                         "Thanks, the mobile number is verified. What is the patient's full name?", stage="awaiting_patient_name")

    async def _name(self, state: SessionState, nlu: NLUResult, message: str) -> WorkflowResult:
        said = (nlu.entities.patient_name or "").strip()
        if not is_full_name(said) or not name_is_from_message(said, message):
            return self._say(state, "ask_patient_name", "محتاجين اسم المريض بالكامل بالحروف، مثال: منى أحمد علي.",
                             "Please type the patient's full name in letters, for example: Mona Ahmed Ali.")
        if state.patient_id:                                                  # a correction: saved with the patient's yes, not before
            if said != state.patient_name:
                state.pending_patient_profile_updates["patient_name"] = said
            state.patient_name = said
            return self._summary(state)
        state.patient_name = said
        return await self._resolve_patient(state)

    async def _resolve_patient(self, state: SessionState) -> WorkflowResult:
        result = await self.tools.call("resolve_patient", national_id=state.national_id, patient_name=state.patient_name, phone=state.phone,
                                       preferred_language="en" if state.language == "en" else "ar", channel=state.channel)
        patient = result.get("patient") if isinstance(result, dict) else None
        ident = (patient.get("id") or patient.get("patient_id")) if isinstance(patient, dict) else None
        if not ident:
            state.stage = "awaiting_patient_name"
            return self._say(state, "patient_resolve_error", "مقدرتش أسجل بيانات المريض دلوقتي. ممكن نجرب تاني بكتابة الاسم بالكامل.",
                             "I could not register the patient's details right now. Please send the full name again to retry.")
        state.patient_id = ident
        names = ("full_name_en", "full_name_ar") if state.language == "en" else ("full_name_ar", "full_name_en")
        state.patient_name = next((patient[k] for k in (*names, "display_name") if patient.get(k)), state.patient_name)
        state.phone = patient.get("phone") or state.phone
        if state.booking_kind == "lab":
            from medmind.workflows.lab_handoff_booking import load_lab_catalog

            refused = await load_lab_catalog(self.tools, state)
            if refused is not None:
                return refused
        return self._summary(state)

    # ------------------------------------------------------------------------------------------------ the summary and the yes
    def _summary(self, state: SessionState) -> WorkflowResult:
        if is_privacy_stand_in(state.patient_name, ""):                       # a masked name is never shown or booked
            state.patient_name = None
            return self._say(state, "ask_patient_name", "ممكن اسم المريض بالكامل؟", "Please tell me the patient's full name.",
                             stage="awaiting_patient_name")
        if state.booking_kind == "lab":
            from medmind.workflows.lab_handoff_booking import prepare_lab_confirmation

            return prepare_lab_confirmation(state)
        missing = [n for n in ("doctor_id", "service_id", "slot_id", "slot_date", "slot_time", "national_id", "patient_id") if not getattr(state, n)]
        if missing:
            return self._say(state, "booking_data_incomplete", "فيه بيانات ناقصة قبل تأكيد الحجز.", "Some information is missing before confirmation.",
                             missing=missing)
        state.stage, state.awaiting_confirmation, state.pending_action = "awaiting_confirmation", True, "create_booking"
        doctor, service = shown_names(state)
        day, clock = say_date(state.slot_date, state.language), say_time(str(state.slot_time)[:5], state.language)
        online = str(state.slot_consultation_mode or "") == "online"
        where_ar, where_en = (" أونلاين", " online") if online else (f" في {state.visit_place_name}", f" at {state.visit_place_name}") if state.visit_place_name else ("", "")
        if state.channel == "voice":                                          # heard, not read: the same facts in one sentence
            ar = f"تمام، نراجع الحجز: {service} مع {doctor}{where_ar}، يوم {day} الساعة {clock}، باسم {state.patient_name}. نأكد الحجز؟"
            en = f"Okay, let's review the booking: {service} with {doctor}{where_en}, on {day} at {clock}, for {state.patient_name}. Shall we confirm it?"
        else:
            ar = f"مراجعة سريعة قبل التأكيد:\n{service} مع {doctor}{where_ar}\n{day} الساعة {clock}\nباسم {state.patient_name}\nنأكد الحجز؟"
            en = f"A quick check before we confirm:\n{service} with {doctor}{where_en}\n{day} at {clock}\nfor {state.patient_name}\nShall we confirm the booking?"
        return WorkflowResult(reply=self._message(state.language, ar=ar, en=en), response_type="booking_confirmation",
                              data={"doctor_name": state.doctor_name, "service_name": state.service_name, "slot_date": state.slot_date,
                                    "slot_time": state.slot_time, "patient_name": state.patient_name})

    async def _correction(self, state: SessionState, nlu: NLUResult, message: str) -> WorkflowResult | None:
        """A patient detail that is wrong, with its new value or without. None: the message corrects nothing."""
        said = nlu.entities
        if said.national_id:
            return await self._national_id(state, nlu, message)
        if said.phone:
            return await self._phone(state, nlu, message)
        if said.patient_name:
            state.stage, state.awaiting_confirmation, state.pending_action = "awaiting_patient_name", False, None
            return await self._name(state, nlu, message)
        stage = _ASK_AGAIN.get(nlu.intent)
        if stage is None:
            return None
        return self._say(state, "ask_correction", *{"awaiting_patient_name": ("تمام، ممكن اسم المريض الصح بالكامل؟", "Okay. What is the correct full name?"),
                                                    "awaiting_phone": ("تمام، ممكن رقم الموبايل الصح؟", "Okay. What is the correct mobile number?"),
                                                    "awaiting_national_id": ("تمام، ممكن الرقم القومي الصح؟ 14 رقم.",
                                                                             "Okay. What is the correct 14-digit national ID?")}[stage], stage=stage)

    async def _confirmation(self, state: SessionState, nlu: NLUResult, message: str) -> WorkflowResult:
        corrected = await self._correction(state, nlu, message)
        if corrected is not None:
            return corrected
        if denied(nlu):
            return self._say(state, "booking_not_confirmed", "تمام، مش هنأكده، ومفيش حاجة اتحجزت.", "Okay, we won't confirm it, and nothing was booked.",
                             stage="booking_cancelled_before_create")
        if not confirmed(nlu):
            return self._say(state, "ask_confirmation", "البيانات كده صح ونأكد الحجز، ولا فيه حاجة تتغير؟",
                             "Is everything right and shall we confirm, or should something change?")
        if not state.awaiting_confirmation or state.pending_action != "create_booking":
            return self._summary(state)                                       # a yes counts only for a summary that was shown
        missing = [n for n in ("national_id", "slot_id", "service_id", "patient_id") if not getattr(state, n)]
        if missing:
            return self._say(state, "booking_data_incomplete", "فيه بيانات ناقصة ومينفعش أنفذ الحجز.",
                             "Some required information is missing, so the booking cannot be created.", missing=missing)
        if state.channel == "voice" and not state.phone_confirmed:
            return self._read_back(state)
        asked = await self._verification_gate().ensure_verified(state, phone=state.phone, intent="book", return_stage="awaiting_confirmation")
        if asked is not None:
            return asked
        failed = await self._save_corrections(state)
        if failed is not None:
            return failed
        if not (state.booking_writes_allowed or state.handoff_source == "global" and state.global_booking_allowed):
            return self._say(state, "booking_write_blocked",
                             "معلش، الحجز من هنا مش شغال دلوقتي، فالميعاد ما اتحجزش. ممكن يتم مع المكان مباشرة.",
                             "Sorry, booking from here is not available right now, so the time was not booked. Please book it with the place directly.",
                             stage="handoff_verified_hold")
        if state.booking_kind == "lab":
            from medmind.workflows.lab_handoff_booking import create_lab_booking

            return await create_lab_booking(self.tools, state, journal=self.journal)
        return await self._write(state)

    async def _save_corrections(self, state: SessionState) -> WorkflowResult | None:
        """The corrected name, saved before the booking is made; None when there is nothing to save or it was saved."""
        updates = state.pending_patient_profile_updates
        if not state.patient_id or not updates:
            return None
        result = await self.tools.call("update_patient_profile", patient_id=str(state.patient_id), patient_name=updates.get("patient_name"),
                                       phone=updates.get("phone"), language="en" if state.language == "en" else "ar", channel=state.channel)
        if not isinstance(result, dict) or result.get("patient_id") and str(result["patient_id"]) != str(state.patient_id):
            return self._say(state, "patient_profile_update_error", "حصلت مشكلة وأنا بحفظ تعديل بيانات المريض. ممكن نجرب تاني.",
                             "There was a problem saving the patient's changes. Please try again.")
        state.patient_name = result.get("display_name") or state.patient_name
        updates.clear()
        return None

    async def _write(self, state: SessionState) -> WorkflowResult:
        write = await send_write(
            self.tools, state, kind=BOOK, tool="confirm_patient_booking", credential=state.patient_credential, journal=self.journal,
            arguments={"national_id": state.national_id, "patient_name": state.patient_name, "phone": state.phone,
                       "preferred_language": state.verified_profile_language or ("en" if state.language == "en" else "ar"),
                       "slot_id": state.slot_id, "service_id": state.service_id, "channel": state.channel},
            expected={"slot_date": state.slot_date, "slot_time": state.slot_time})
        if write.outcome is not Outcome.CONFIRMED:
            from medmind.workflows.booking_refusal import after_refusal
            from medmind.workflows.slot_refusal import NOT_FOR_THIS_TIME, OVERLAP, earlier_request_outcome, forget_time, slot_gone

            if write.outcome is Outcome.REJECTED and write.code in NOT_FOR_THIS_TIME:
                forget_time(state)
                return self._say(state, "booking_slot_unavailable", "الخدمة دي مينفعش تتحجز في الميعاد ده، فالحجز ما اتعملش.",
                                 "This service can't be booked at that time, so the booking was not made.", stage="booking_slot_unavailable")
            if slot_gone(write, BOOK):                                        # another patient was faster: the search offers that day again
                earlier = await earlier_request_outcome(self.tools, state, write, kind=BOOK, slot_id=state.slot_id)
                if earlier is not None:
                    return earlier
                forget_time(state)
                if write.code == OVERLAP:
                    return self._say(state, "booking_slot_unavailable", "فيه ميعاد تاني مع دكتور في نفس الوقت، ومفيش حاجة جديدة اتحجزت.",
                                     "You already have another doctor's appointment at that time, so nothing new was booked.",
                                     stage="booking_slot_unavailable")
                taken = write.code in ("SLOT_UNAVAILABLE", "SLOT_NOT_AVAILABLE")
                return self._say(state, "booking_slot_unavailable", f"معلش، الميعاد ده {'اتحجز حالًا' if taken else 'مبقاش متاح'}، فالحجز ما اتعملش.",
                                 f"Sorry, that time {'has just been taken' if taken else 'is no longer available'}, so the booking was not made.",
                                 stage="booking_slot_unavailable")
            refused = await after_refusal(self.tools, state, write)
            if refused is not None:
                return refused
            return not_confirmed_reply(state, write, BOOK, response_type="booking_create_error" if write.outcome is Outcome.REJECTED
                                       else "booking_create_unconfirmed")
        reference = state.appointment_reference = write.data["appointment_reference"]
        state.recent_slots = []
        doctor, _service = shown_names(state)                                 # said only here: the Backend answered with the reference
        day, clock = say_date(state.slot_date, state.language), say_time(str(state.slot_time)[:5], state.language)
        ar = f"تم الحجز. معاد حضرتك {day} الساعة {clock} مع {doctor}.\nرقم الحجز: {reference}"
        en = f"Your booking is confirmed: {day} at {clock} with {doctor}.\nBooking reference: {reference}"
        if state.channel == "voice":                                          # no promise of a WhatsApp message: whether it arrives is not known here
            ar, en = f"تمام، الحجز اتأكد: يوم {day} الساعة {clock} مع {doctor}.", f"Your booking is confirmed: {day} at {clock} with {doctor}."
        return self._say(state, "booking_created", ar, en, stage="booking_completed", appointment_reference=reference, backend_result=write.data)
