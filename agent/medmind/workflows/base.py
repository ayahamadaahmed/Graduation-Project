"""What the booking, cancellation and reschedule workflows have in common (Folder 06).

``Workflow``         the tools, the phone-verification gate, the two-language message helper.
``ManagedWorkflow``  everything cancel and reschedule share: starting the operation, the phone and its one-time code, listing the patient's own
                     upcoming appointments, understanding which one is meant, and the stage dispatch. A subclass says what is different (its
                     name, its words, what happens once ONE appointment is chosen, and its own stages): ``_on_found``,
                     ``_handle_confirmation``, ``_reconfirm`` and ``_stages``.

Every appointment is reached through the verified PHONE (``list_my_bookings``); a reference alone, or a national ID, opens nothing.

A booking number the patient gives decides, at every step. When it is not one of this mobile's appointments here, that is said and nothing else is
offered in its place (``state.reference_unknown``): a corrected number, another place or mobile, or the list when the patient asks for it."""
from __future__ import annotations

import logging
import re
from typing import Any

from medmind.core.tool_executor import MCPToolExecutor
from medmind.entity_resolution import Entity, resolve
from medmind.state.context import remember_pending_operation_entities
from medmind.state.models import AppointmentSnapshot, SessionState
from medmind.understanding.types import NLUResult
from medmind.workflows.appointment_selection import (LAB, build_selection_prompt, find_my_booking, is_negative, narrow, pick_appointment,
                                                     search_patient_appointments)
from medmind.workflows.patient_verification_gate import STAGE as VERIFICATION_STAGE, PatientVerificationGate, normalize_phone_text
from medmind.engine.discovery.handoff.manage import is_stop, reference_in, same_reference
from medmind.resolvers.national_id import resolve_national_id
from medmind.workflows.transaction import awaiting_recovery, recovery_prompt, unresolved
from medmind.workflows.types import WorkflowResult


# "that is not the one": about the appointment shown, not about cancelling at all
NOT_THIS = re.compile(r"مش (?:ده|دا|دي|هو|هي|دول)|غلط|مش المقصود|حجز تاني|ميعاد تاني|واحد تاني|\b(?:not (?:this|that)|wrong|another one|other one|different (?:one|appointment|booking))\b|mesh (?:da|dah|howa)|ghalat", re.IGNORECASE)
SHOW_ALL = re.compile(r"مش (?:عارف|فاكر)|معرفش|(?:ا?عرض|ور[يّ]|ا?يه|قول|شوف)\S* .*(?:حجوز|مواعيد)|(?:حجوزاتي|مواعيدي)|\b(?:show|list|see) .*(?:appointments?|bookings?)|\b(?:don.?t (?:know|remember)|not sure)\b|my (?:appointments|bookings)", re.IGNORECASE)


logger = logging.getLogger("uvicorn.error")
MAX_IDENTITY_TRIES = 3


def identity_text(language: str, *, wrong: bool = False) -> str:
    """Asked for the same way whatever the reason is: the words do not say who else uses the mobile."""
    if wrong:
        return "That does not match an appointment on this mobile. What is the patient's national ID or the booking number?" if language == "en" else \
            "البيانات دي مش مطابقة لحجز على الموبايل ده. ممكن الرقم القومي لصاحب الحجز، أو رقم الحجز؟"
    return "To protect the privacy of everyone who uses this mobile, what is the national ID (14 digits) of the patient the appointment is for? The booking number works too." if language == "en" else \
        "عشان خصوصية كل اللي بيستخدموا الموبايل ده، ممكن الرقم القومي (14 رقم) لصاحب الحجز؟ أو رقم الحجز لو موجود."


def identity_over_text(language: str) -> str:
    return "I could not confirm whose appointment it is, so nothing was shown or changed. You can contact the place directly." if language == "en" else \
        "مقدرتش أتأكد من صاحب الحجز، فمفيش حاجة اتعرضت أو اتغيرت. ممكن التواصل مع المكان نفسه مباشرة."


class Workflow:
    def __init__(self, *, tools: MCPToolExecutor, journal: Any = None) -> None:
        self.tools = tools
        self.journal = journal          # transaction.StateStoreJournal, bound by the service; without one no write is sent

    def _verification_gate(self) -> PatientVerificationGate:
        return PatientVerificationGate(self.tools)

    @staticmethod
    def _message(language: str, *, ar: str, en: str) -> str:
        return en if language == "en" else ar


def pick(query: str | None, rows: list[Any], *, kind: str, names: Any, ident: Any, tenant_id: str | None) -> Any | None:
    """The ONE catalog row the patient's words name ("قلب", "Dr Mohamad", "SKIN_CONSULT"), by the shared entity engine; None when none or several
    fit, or when the match is only approximate (an approximate match may inform an answer, never choose a booking). The rows are the tenant's own
    (the tools that produced them are tenant-bound), so they are stamped with the tenant."""
    entities = [Entity(kind=kind, id=str(ident(row)), names=tuple(str(n) for n in names(row) if n), data=row, tenant_id=tenant_id)
                for row in rows if ident(row) is not None]
    found = resolve(query or "", entities, kind=kind, tenant_id=tenant_id).selectable if entities and query else None
    return found.data if found is not None else None


def confirmed(nlu: NLUResult) -> bool:
    return nlu.intent == "confirm_action" or nlu.confirmation == "yes"


def denied(nlu: NLUResult) -> bool:
    return nlu.intent == "deny_action" or nlu.confirmation == "no"


class ManagedWorkflow(Workflow):
    NAME = ""                  # "cancel" | "reschedule": the stage and response-type names are built from it
    OPERATION = ""             # the operation_type it owns
    TERMINAL: frozenset[str] = frozenset()      # stages in which the operation is over
    PENDING_ACTION = ""        # the pending_action of its confirmation step
    BY_WHEN = False            # a day or time the patient names points at the EXISTING appointment (cancel); for a reschedule it is the new one
    whose: Any = None          # async (state, national_id=None) -> (status, numbers): whose the mobile's appointments are (the Backend decides); None: not asked
    TEXT: dict[str, tuple[str, str]] = {}       # (ar, en) wording that differs between the operations: none_found, declined, no_match

    # ---------------------------------------------------------------------------------------------------------------- names
    @property
    def phone_stage(self) -> str:
        return f"awaiting_{self.NAME}_national_id"

    @property
    def selection_stage(self) -> str:
        return f"awaiting_{self.NAME}_booking_selection"

    @property
    def identity_stage(self) -> str:
        return f"awaiting_{self.NAME}_identity"

    @property
    def confirm_stage(self) -> str:
        return f"awaiting_{self.NAME}_confirmation"

    def _say(self, state: SessionState, ar: str, en: str) -> str:
        return self._message(state.language, ar=ar, en=en)

    def _text(self, state: SessionState, key: str) -> str:
        return self._message(state.language, ar=self.TEXT[key][0], en=self.TEXT[key][1])

    def _manage_verified(self, state: SessionState) -> bool:
        return bool(state.phone and self._verification_gate().is_verified(state, phone=state.phone, intent="manage"))

    def _ask_phone(self, state: SessionState, *, ar: str, en: str, response_type: str | None = None) -> WorkflowResult:
        state.stage = self.phone_stage
        return WorkflowResult(reply=self._say(state, ar, en), response_type=response_type or f"ask_{self.NAME}_national_id")

    # ---------------------------------------------------------------------------------------------------------------- the turn
    async def handle(self, *, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        return self._finish(state, await self._handle_turn(state=state, nlu=nlu, user_message=user_message))

    def _finish(self, state: SessionState, result: WorkflowResult) -> WorkflowResult:
        return result

    async def _before(self, state: SessionState, nlu: NLUResult, user_message: str) -> WorkflowResult | None:
        """A subclass step that runs before the turn's entities are remembered."""
        return None

    async def _reconcile(self, state: SessionState, nlu: NLUResult) -> WorkflowResult | None:
        """A subclass step for what the patient changed in this very message (after the entities are remembered)."""
        return None

    def _stages(self) -> dict[str, Any]:
        """The subclass's own stages: stage name -> ``async def (state, nlu, user_message)``."""
        return {}

    async def _handle_turn(self, *, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        asked = self.OPERATION in (nlu.intent, nlu.operation_type)
        other = state.operation_type != self.OPERATION
        again = nlu.intent == self.OPERATION and state.stage in self.TERMINAL       # a new request after the operation was over (a "yes" is not one)
        if asked and (other or again):
            previous = nlu.entities.appointment_reference or (state.appointment_reference if other else None)
            state.reset_operation(preserve_patient=True)
            state.operation_type = self.OPERATION
            state.stage = "new"
            if previous:
                state.appointment_reference = previous.strip().upper()
        if state.operation_type != self.OPERATION:
            return WorkflowResult(handled=False, reply="", response_type=f"not_{self.NAME}")
        if state.stage in self.TERMINAL:                       # over: a stray "yes" or "thanks" is for the general agent, not a new step
            return WorkflowResult(handled=False, reply="", response_type=f"{self.NAME}_finished")
        early = await self._another_reference(state, nlu, user_message)
        if early is not None:
            return early
        early = await self._before(state, nlu, user_message)
        if early is not None:
            return early
        remember_pending_operation_entities(state=state, nlu=nlu)
        early = await self._reconcile(state, nlu)
        if early is not None:
            return early
        gate = self._verification_gate()
        if state.patient_credential and state.stage not in {"new", self.phone_stage, VERIFICATION_STAGE} and not gate.is_verified(state):
            return await gate.reverify(state)
        handlers = {VERIFICATION_STAGE: self._handle_verification_code, "new": self._handle_new, self.phone_stage: self._handle_phone,
                    self.selection_stage: self._handle_selection, self.identity_stage: self._handle_identity, **self._stages()}
        handler = handlers.get(state.stage)
        if handler is None:                                    # a stage this workflow does not know (never set by it): start the operation again
            state.stage = "new"
            handler = self._handle_new
        return await handler(state, nlu, user_message)

    # ---------------------------------------------------------------------------------------------------------------- the number the patient gives
    async def _another_reference(self, state: SessionState, nlu: NLUResult, user_message: str) -> WorkflowResult | None:
        """A booking number written at any step replaces the appointment being talked about; it never counts as a code, a mobile or a "no"."""
        said = nlu.entities.appointment_reference or reference_in(user_message)
        if not said or awaiting_recovery(state) is not None:                     # an unknown write keeps its own appointment until it is settled
            return None
        said = said.strip().upper()
        same = same_reference(said, state.appointment_reference)
        if same and state.stage != self.selection_stage:
            return None if state.stage != VERIFICATION_STAGE else self._still_the_code(state)
        state.appointment_reference, state.reference_unknown = said, False
        state.candidate_appointments = []
        state.awaiting_confirmation, state.pending_action = False, None
        state.new_slot_id = state.new_slot_date = state.new_slot_time = None
        if state.stage == VERIFICATION_STAGE:
            return self._still_the_code(state)
        if self._manage_verified(state):
            return await self._lookup(state, nlu)
        if nlu.entities.phone or normalize_phone_text(user_message):
            nlu.entities.phone = nlu.entities.phone or normalize_phone_text(user_message)
            return await self._handle_phone(state, nlu, user_message)
        return self._ask_phone(state, ar=f"تمام، الحجز رقم {said}. ممكن رقم الموبايل اللي اتحجز بيه؟", en=f"Okay, appointment {said}. What mobile number was it booked with?")

    def _still_the_code(self, state: SessionState) -> WorkflowResult:
        return WorkflowResult(reply=self._say(state, f"تمام، الحجز رقم {state.appointment_reference}. ممكن كود التأكيد اللي وصل؟", f"Okay, appointment {state.appointment_reference}. What is the verification code you received?"),
                              response_type="ask_verification_code")

    def _ask_reference(self, state: SessionState, lead: tuple[str, str], response_type: str) -> WorkflowResult:
        """Which appointment is meant, without offering another one."""
        state.appointment_reference, state.reference_unknown = None, True
        state.candidate_appointments = []
        state.awaiting_confirmation, state.pending_action = False, None
        state.stage = self.selection_stage
        return WorkflowResult(reply=self._say(state, lead[0] + " ممكن رقم الحجز الصح، أو اسم المكان لو كان في مكان تاني؟", lead[1] + " Could you send the right booking number, or the name of the place if it was somewhere else?"),
                              response_type=response_type)

    def _not_this_one(self, state: SessionState) -> WorkflowResult:
        return self._ask_reference(state, ("تمام، الحجز ده زي ما هو.", "Okay, that appointment stays as it is."), f"{self.NAME}_another_appointment")

    # ---------------------------------------------------------------------------------------------------------------- the phone
    async def _handle_new(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        if not self._manage_verified(state):
            if nlu.entities.phone:
                return await self._handle_phone(state, nlu)
            return self._ask_phone(state, ar="تمام. ممكن رقم الموبايل عشان أجيب حجوزاتك؟", en="Sure. Please provide the mobile number so I can find your appointments.")
        return await self._open(state, nlu)

    async def _handle_verification_code(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        result = await self._verification_gate().handle_code_turn(state, user_message)
        if result is not None:
            return result
        returned, state.verification_return_stage = state.verification_return_stage, None
        pending = awaiting_recovery(state)
        if returned == self.confirm_stage and pending is not None:            # re-verified while a write is unknown: ask before the same key is replayed
            return recovery_prompt(state, pending, stage=self.confirm_stage, pending_action=self.PENDING_ACTION)
        if returned == self.confirm_stage and state.appointment_reference:      # the code was asked for before a write: the patient confirms again
            return await self._reconfirm(state, nlu)
        state.stage = self.phone_stage
        return await self._handle_phone(state, nlu)

    async def start_with(self, state: SessionState, phone: str) -> WorkflowResult | None:
        """The code step for a mobile that is known already; None when no code could be sent (the mobile is then asked for)."""
        before = state.model_copy(deep=True)
        state.phone = phone
        try:
            asked = await self._verification_gate().ensure_verified(state, phone=phone, intent="manage", return_stage=self.phone_stage)
        except Exception:  # noqa: BLE001 - then it is asked as usual
            asked = None
        if asked is None or state.stage != VERIFICATION_STAGE:
            state.__dict__.update(before.__dict__)
            return None
        asked.reply = self._say(state, "بعتنا كود تأكيد على نفس الموبايل. ممكن الكود؟", "We sent a verification code to the same mobile. What is the code?")
        return asked

    async def _handle_phone(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        said = nlu.entities.phone or (state.phone if self._manage_verified(state) else None)
        if not said:
            return self._ask_phone(state, ar="ممكن تديني رقم الموبايل المكوّن من 11 رقم؟", en="Please provide the 11-digit mobile number.")
        phone = normalize_phone_text(said)
        if phone is None:
            return self._ask_phone(state, ar="رقم الموبايل لازم يكون 11 رقم. ممكن الرقم تاني؟", en="The mobile number must contain 11 digits. Please check it and send it again.",
                                   response_type="invalid_national_id")
        state.phone = phone
        verification = await self._verification_gate().ensure_verified(state, phone=phone, intent="manage", return_stage=self.phone_stage)
        if verification is not None:
            return verification
        return await self._open(state, nlu)

    async def _open(self, state: SessionState, nlu: NLUResult) -> WorkflowResult:
        """Verified: the appointment the patient already named, else the list to choose from."""
        reference = nlu.entities.appointment_reference or state.appointment_reference
        if reference:
            state.appointment_reference = reference.strip().upper()
            return await self._lookup(state, nlu)
        return await self._load_candidates(state, nlu)

    # ---------------------------------------------------------------------------------------------------------------- choosing
    async def _load_candidates(self, state: SessionState, nlu: NLUResult) -> WorkflowResult:
        if not self._manage_verified(state):
            return self._ask_phone(state, ar="ممكن رقم الموبايل عشان أجيب حجوزاتك؟", en="Please provide the mobile number so I can find your appointments.")
        state.appointment_reference = None
        try:
            appointments = await search_patient_appointments(tools=self.tools, phone=state.phone, action=self.NAME, limit=5, credential=state.patient_credential, language=state.language)
        except RuntimeError:
            state.candidate_appointments = []
            state.stage = self.selection_stage
            return WorkflowResult(reply=self._say(state, "مقدرتش أجيب الحجوزات دلوقتي. ممكن نجرب تاني بعد شوية.", "I couldn't retrieve your appointments right now. Please try again shortly."),
                                  response_type=f"{self.NAME}_search_failed")
        if appointments and self.whose is not None:                          # a shared mobile: a list is shown only of the person who is asking
            if state.own_of != state.phone:
                try:
                    status, own = await self.whose(state)
                except Exception as exc:  # noqa: BLE001 - not certain whose they are: nothing is shown
                    logger.warning("appointment_owner_not_read error_type=%s", type(exc).__name__)
                    state.stage = self.selection_stage
                    return WorkflowResult(reply=self._say(state, "مقدرتش أجيب الحجوزات دلوقتي. ممكن نجرب تاني بعد شوية.", "I couldn't retrieve your appointments right now. Please try again shortly."),
                                          response_type=f"{self.NAME}_search_failed")
                if status != "ok":
                    return self._ask_identity(state)
            else:
                own = state.own_references
            appointments = [a for a in appointments if a.appointment_reference in own]
        if state.wanted_kind is not None:                                    # "حجز المعمل": a doctor's appointment is not it
            of_kind = [a for a in appointments if (a.kind == LAB) == (state.wanted_kind == "lab")]
            if appointments and not of_kind:
                kind, state.wanted_kind = state.wanted_kind, None
                return self._ask_reference(state, ("ملقتش حجز معمل على الموبايل ده هنا.", "I couldn't find a laboratory appointment for this mobile here.") if kind == "lab" else
                                           ("ملقتش حجز دكتور على الموبايل ده هنا.", "I couldn't find a doctor's appointment for this mobile here."), f"{self.NAME}_reference_not_found")
            appointments = of_kind
        state.candidate_appointments = appointments
        if not appointments:
            state.stage = f"{self.NAME}_not_found"
            return WorkflowResult(reply=self._text(state, "none_found"), response_type=f"{self.NAME}_no_active_bookings")
        asked = self._asked_details(state)
        if asked:
            appointments = narrow(appointments, **asked)
            if not appointments:
                state.stage = self.selection_stage
                return WorkflowResult(reply=self._say(state, "ملقتش حجز مطابق للتفاصيل دي. ممكن اليوم أو الدكتور تاني؟", "I couldn't find an appointment matching those details. Please tell me the day or doctor again."),
                                      response_type=f"{self.NAME}_context_no_match")
            state.candidate_appointments = appointments
            if len(appointments) == 1:
                return await self._select(state, nlu, appointments[0])
        return self._ask_which(state, appointments)

    # ---------------------------------------------------------------------------------------------------------------- whose appointments
    def _ask_identity(self, state: SessionState, *, wrong: bool = False) -> WorkflowResult:
        state.stage = self.identity_stage
        return WorkflowResult(reply=identity_text(state.language, wrong=wrong), response_type=f"ask_{self.NAME}_identity")

    async def _handle_identity(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        """The national ID of the patient whose appointment it is; a booking number is taken before this (``_another_reference``)."""
        if is_stop(user_message) or is_negative(user_message):
            return self._over(state, self._text(state, "declined"), f"{self.NAME}_selection_declined")
        given = resolve_national_id(user_message)
        if given is None:
            return self._ask_identity(state)
        try:
            status, own = await self.whose(state, given) if self.whose is not None else ("wrong", [])
        except Exception as exc:  # noqa: BLE001 - not a wrong answer of the patient: the same question again
            logger.warning("appointment_owner_not_read error_type=%s", type(exc).__name__)
            return self._ask_identity(state)
        if status != "ok" or not own:
            state.identity_tries += 1
            if state.identity_tries < MAX_IDENTITY_TRIES:
                return self._ask_identity(state, wrong=True)
            self._verification_gate().forget(state)                        # a new code is needed before it can be tried again
            return self._over(state, identity_over_text(state.language), f"{self.NAME}_identity_refused")
        state.own_references, state.own_of, state.identity_tries = own, state.phone, 0
        return await self._load_candidates(state, nlu)

    def _over(self, state: SessionState, reply: str, response_type: str) -> WorkflowResult:
        state.candidate_appointments, state.appointment_reference, state.pending_action = [], None, None
        state.awaiting_confirmation = state.reference_unknown = False
        state.stage = f"{self.NAME}_declined"
        return WorkflowResult(reply=reply, response_type=response_type)

    def _asked_details(self, state: SessionState | None = None, nlu: NLUResult | None = None) -> dict[str, str]:
        """What the patient said about WHICH appointment: remembered from earlier turns, or just now."""
        said = state.pending_operation_entities if nlu is None else {k: getattr(nlu.entities, k, None) for k in
                                                                  ("doctor_name", "specialty_name", "service_name", "date_text", "time_text")}
        found = {"doctor": said.get("doctor_name"), "specialty": said.get("specialty_name"), "service": said.get("service_name")}
        if self.BY_WHEN:
            found.update(date_text=said.get("date_text"), time_text=said.get("time_text"))
        return {k: v for k, v in found.items() if v}

    def _ask_which(self, state: SessionState, appointments: list[AppointmentSnapshot]) -> WorkflowResult:
        state.stage = self.selection_stage
        return WorkflowResult(reply=build_selection_prompt(appointments, language=state.language, action=self.NAME, plain=state.channel == "voice"), response_type=f"ask_{self.NAME}_booking_selection",
                              data={"appointment_count": len(appointments)})

    async def _select(self, state: SessionState, nlu: NLUResult, appointment: AppointmentSnapshot) -> WorkflowResult:
        state.appointment_reference = appointment.appointment_reference.strip().upper()
        state.candidate_appointments = []
        return await self._lookup(state, nlu)

    async def _handle_selection(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        if nlu.entities.appointment_reference:
            state.appointment_reference = nlu.entities.appointment_reference.strip().upper()
            state.candidate_appointments = []
            return await self._lookup(state, nlu)
        candidates = list(state.candidate_appointments)
        if state.reference_unknown and not candidates:
            if SHOW_ALL.search(user_message):
                state.reference_unknown = False
                return await self._load_candidates(state, nlu)
            if not (denied(nlu) or is_negative(user_message) or is_stop(user_message)):
                return self._ask_reference(state, ("", ""), f"{self.NAME}_reference_not_found")
        elif not candidates:
            return await self._load_candidates(state, nlu)
        if candidates and (NOT_THIS.search(user_message) or len(candidates) == 1 and (denied(nlu) or is_negative(user_message))):
            return self._not_this_one(state)
        asked = self._asked_details(nlu=nlu)
        if asked:
            matching = narrow(candidates, **asked)
            if len(matching) == 1:
                return await self._select(state, nlu, matching[0])
            if len(matching) > 1:
                state.candidate_appointments = matching
                return self._ask_which(state, matching)
        if denied(nlu) or is_negative(user_message):
            state.candidate_appointments = []
            state.appointment_reference = None
            state.awaiting_confirmation = state.reference_unknown = False
            state.pending_action = None
            state.stage = f"{self.NAME}_declined"
            return WorkflowResult(reply=self._text(state, "declined"), response_type=f"{self.NAME}_selection_declined")
        index = 0 if len(candidates) == 1 and confirmed(nlu) else pick_appointment(user_message, candidates, tenant_id=state.tenant_id)
        if index is None:
            state.stage = self.selection_stage
            return WorkflowResult(reply=self._say(state, "أنهي حجز؟ مثلاً الأول أو التاني.", "Please tell me which appointment you mean, for example first or second."),
                                  response_type=f"ask_{self.NAME}_booking_selection")
        return await self._select(state, nlu, candidates[index])

    async def _lookup(self, state: SessionState, nlu: NLUResult) -> WorkflowResult:
        """The chosen appointment, read from the patient's own list (a reference that is not on it is simply not found)."""
        if not self._manage_verified(state):
            state.appointment_reference = None
            state.candidate_appointments = []
            return self._ask_phone(state, ar="ممكن رقم الموبايل عشان أجيب حجوزاتك؟", en="Please provide the mobile number so I can find your appointments.")
        if not state.appointment_reference:
            return await self._load_candidates(state, nlu)
        booking = await find_my_booking(self.tools, phone=state.phone, credential=state.patient_credential, reference=state.appointment_reference, language=state.language)
        if booking is None:                                                   # never another appointment instead of the one asked for
            number = state.asked_reference = state.appointment_reference
            return self._ask_reference(state, (f"ملقتش حجز حالي رقم {number} على الموبايل ده هنا، ومفيش حاجة اتغيرت.", f"I couldn't find a current appointment {number} for this mobile here, and nothing was changed."),
                                       f"{self.NAME}_reference_not_found")
        state.reference_unknown = False
        state.appointment_reference = str(booking["appointment_reference"]).strip().upper()
        state.candidate_appointments = []
        return await self._on_found(state, nlu, booking)

    # ---------------------------------------------------------------------------------------------------------------- what a subclass adds
    async def _on_found(self, state: SessionState, nlu: NLUResult, booking: dict[str, Any]) -> WorkflowResult:
        raise NotImplementedError

    async def _handle_confirmation(self, state: SessionState, nlu: NLUResult, user_message: str = "") -> WorkflowResult:
        raise NotImplementedError

    async def _reconfirm(self, state: SessionState, nlu: NLUResult) -> WorkflowResult:
        """After a new verification code, put the confirmation question again (nothing is sent until the patient says yes again)."""
        raise NotImplementedError

    async def _new_proof(self, state: SessionState, write: Any) -> WorkflowResult | None:
        """The Backend no longer accepts the credential: a new code to the same mobile, then the same question again. None: another reason, or
        too often (then the caller's own words)."""
        from medmind.workflows.booking_refusal import CREDENTIAL, MAX_RENEWALS

        if write.code not in CREDENTIAL or state.credential_renewals >= MAX_RENEWALS:
            return None
        state.credential_renewals += 1
        gate, phone = self._verification_gate(), state.phone
        gate.forget(state)
        state.awaiting_confirmation = False
        asked = await gate.ensure_verified(state, phone=phone, intent="manage", return_stage=self.confirm_stage)
        if asked is not None and state.stage == VERIFICATION_STAGE:
            asked.reply = self._say(state, "تأكيد الموبايل انتهى وقته، فبعتنا كود جديد. ممكن الكود؟", "The mobile verification has expired, so I sent a new code. What is it?")
        return asked

    async def _write_gate(self, state: SessionState) -> WorkflowResult | None:
        """A write that is not yet resolved is re-sent only under a live verification: None when verified, else the reply asking for the code."""
        if unresolved(state) is None:
            return None
        return await self._verification_gate().ensure_verified(state, phone=state.phone, intent="manage", return_stage=self.confirm_stage)
