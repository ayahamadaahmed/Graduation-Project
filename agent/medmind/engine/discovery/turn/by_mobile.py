"""The patient's own appointments WITHOUT a booking number: seen, changed or cancelled, at whatever place they are.

    mobile -> code -> (whose appointments, when the mobile is shared) -> the list -> the one that is meant -> its place's own step

There is no code for "all places": a code and its credential belong to one provider, and that stays so. The code is sent by a place where the mobile has an
appointment (``bridge.place_that_can_ask``) and proves the mobile; the Backend then lists that mobile's appointments (MobileAppointmentsService checks the
credential again). A change is made by the appointment's OWN place, with a credential of that place for that operation: when the code was another place's,
that place sends its own. Every change still needs a yes to the appointment as it is shown.

Before the right code a mobile with appointments and one without get the same words, fields and time (as turn/by_reference.py). A code, a mobile and a national ID
typed here go to no model and are not kept in the conversation.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date
from typing import Any

from medmind.engine.discovery.handoff import manage
from medmind.engine.discovery.turn import by_reference as by_number
from medmind.engine.discovery.turn.api import GlobalChatResponse
from medmind.engine.discovery.turn.by_reference import CODE_STAGE, say as _say
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.engine.discovery.turn.ports import handoff_bridge
from medmind.entity_resolution import to_ascii_digits

logger = logging.getLogger("uvicorn.error")


def _phone_stage(kind: str) -> str:
    return f"awaiting_{kind}_national_id"                              # the engine's name for a mobile step


def _ask_mobile(kind: str, language: str) -> str:
    if kind == "view":
        return _say(language, "تمام. ممكن رقم الموبايل اللي اتعملت بيه الحجوزات؟", "Sure. What mobile number were the appointments booked with?")
    return _say(language, f"تمام، {'هنلغي حجز' if kind == 'cancel' else 'هنغير ميعاد حجز'}. ممكن رقم الموبايل اللي اتحجز بيه؟ ولو رقم الحجز موجود، يتكتب معاه.",
                f"Sure, let's {'cancel' if kind == 'cancel' else 'reschedule'} an appointment. What mobile number was it booked with? If you have the booking number, add it.")


def _ask_code(language: str, console: bool) -> str:
    return _say(language, "لو الموبايل ده عليه حجز قائم، هيوصل عليه كود تأكيد. ممكن الكود؟\nلو موصلش خلال دقيقة، نراجع رقم الموبايل ونكتبه تاني.",
                "If this mobile has a current appointment, a verification code will arrive on it. What is the code?\nIf it does not arrive within a minute, check the mobile number and send it again.") \
        + by_number.console_note(language, console)


def _listing(kind: str, language: str, rows: tuple, *, more: bool, lead: str = "", plain: bool = False) -> str:
    head = lead or _say(language, "دي الحجوزات الحالية:" if len(rows) > 1 else "ده الحجز الحالي:", "These are the current appointments:" if len(rows) > 1 else "This is the current appointment:")
    lines = [f"{i}. {manage.found_text(b, language, plain=plain)}" for i, b in enumerate(rows, 1)]
    note = [_say(language, f"دي أقرب {len(rows)} حجوزات.", f"These are the nearest {len(rows)}.")] if more else []
    end = {"view": _say(language, "للإلغاء أو تغيير ميعاد حجز منهم، يكفي مثلاً «الغي 1» أو «غير 1».", 'To cancel or move one of them, just say "cancel 1" or "move 1".'),
           "cancel": _say(language, "أنهي حجز فيهم نلغيه؟", "Which one should I cancel?"), "reschedule": _say(language, "أنهي حجز فيهم نغير ميعاده؟", "Which one should I reschedule?")}[kind]
    return "\n".join([head, *lines, *note, end])


async def by_mobile_turn(*, kind: str, pending: Any, message: str, payload: Any, request: Any, context: Any, version: int, store: Any, service: Any, language: str, places: list,
                         wanted: str | None = None, only: tuple = (), when: tuple = (None, None)) -> tuple[Any, Any, int]:
    """(the answer, or None when the message is about something else; the context; its version). ``pending``: the ManageRequest of the message before, None
    for the first message. ``only``: the places the patient named, when the list is to be of those."""
    from medmind.resolvers.national_id import resolve_national_id
    from medmind.workflows.appointment_selection import is_affirmative, is_negative
    from medmind.workflows.base import MAX_IDENTITY_TRIES, identity_over_text, identity_text
    from medmind.workflows.patient_verification_gate import normalize_phone_text

    bridge, started = handoff_bridge(), time.monotonic()
    wanted = wanted or (pending.wanted if pending is not None else None)
    only = tuple(only) or (pending.candidates if pending is not None else ())

    async def save(value: Any, handoff: Any = None) -> int:
        context.manage, context.handoff = value, handoff
        try:
            return await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
        except RuntimeError as exc:
            raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc

    def reply(text: str, *, stage: str | None, active: bool = True) -> GlobalChatResponse:
        request.state.global_reply_fixed = True
        request.state.global_channel_result = {"language": language, "stage": stage}
        return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=text, providers=[], applied_filters=[],
                                  pending_filters=["manage_booking"] if active else [], handoff={"active": active, "stage": stage})

    async def over(text: str, *, stage: str | None = None):
        return reply(text, stage=stage, active=False), context, await save(None)

    def asked(step: str, **more) -> manage.ManageRequest:
        return manage.ManageRequest(kind=kind, wanted=wanted, candidates=only, step=step, new_day=when[0], new_time=when[1], **more)

    async def list_them(link: Any, *, national_id: str | None = None, reference: str | None = None, tries: int = 0):
        """The mobile is proved: its appointments, or the question whose they are."""
        try:
            status, rows = await bridge.appointments_of_mobile(request, link, places=places, language=language, national_id=national_id, reference=reference)
        except TurnRefused:
            raise
        except Exception as exc:  # noqa: BLE001 - nothing is shown when it is not certain whose they are
            logger.warning("global_mobile_list_failed error_type=%s", type(exc).__name__)
            return await over(_say(language, "معلش، مقدرتش أجيب الحجوزات دلوقتي، ومفيش حاجة اتغيرت. ممكن نجرب تاني بعد شوية.", "Sorry, I could not read the appointments right now, and nothing was changed. Please try again shortly."))
        logger.info("global_mobile_list status=%s count=%s", status, len(rows))
        if status == "expired":
            return reply(_say(language, "الكود انتهت صلاحيته. ولكود جديد، ممكن رقم الموبايل تاني؟", "The code has expired. For a new one, what is the mobile number?"), stage=_phone_stage(kind)), context, await save(asked("phone"))
        if status == "identity":
            return reply(identity_text(language), stage="awaiting_national_id"), context, await save(asked("identity", link=link))
        if status == "wrong":
            if tries + 1 >= MAX_IDENTITY_TRIES:
                operations = await bridge.operations(request, link)
                if operations is not None:
                    await operations.forget_proof(session_id=link.provider_session_id)          # a new code is needed before it can be tried again
                return await over(identity_over_text(language))
            return reply(identity_text(language, wrong=True), stage="awaiting_national_id"), context, await save(asked("identity", link=link, wrong=tries + 1))
        if kind == "reschedule":
            rows = [r for r in rows if (r.status or "confirmed") == "confirmed"]
        lead = ""
        if named := [r for r in rows if str(r.provider_id) in {str(p) for p in only}]:
            rows = named
        elif only and rows:
            lead = _say(language, "ملقتش حجز في المكان ده على الموبايل ده. الحجوزات الحالية:", "I found no appointment at that place for this mobile. The current ones:")
        if wanted is not None and rows:
            if fitting := [r for r in rows if r.lab == (wanted == "lab")]:
                rows = fitting
            else:
                lead = _say(language, f"ملقتش حجز {'معمل' if wanted == 'lab' else 'دكتور'} على الموبايل ده. الحجوزات الحالية:",
                            f"I found no {'laboratory' if wanted == 'lab' else 'doctor'} appointment for this mobile. The current ones:")
        if not rows:
            return await over(_say(language, "ملقتش حجوزات حالية على الموبايل ده.", "I found no current appointments for this mobile."))
        shown = tuple(rows[:manage.MAX_FOUND])
        if kind != "view" and len(shown) == 1 and not lead:
            return await open_one(link, shown, 0, kind)
        text = _listing(kind, language, shown, more=len(rows) > len(shown), lead=lead, plain=bridge.channel_of(request) == "voice")
        stage = "bookings_listed" if kind == "view" else f"awaiting_{kind}_booking_selection"
        return reply(text, stage=stage, active=kind != "view"), context, await save(asked("choose", link=link, found=shown))

    async def open_one(link: Any, found: tuple, index: int, operation: str):
        """The place of the chosen appointment takes over, with the appointment read again by it. ``link``: the step that proved the mobile."""
        async def lab_times(branch_id: str, day: str) -> list:
            return await service.lab_slots(provider_id=link.provider_id, branch_id=branch_id, slot_date=date.fromisoformat(day))

        chosen = found[index]
        step, result, lead = link.model_copy(update={"operation": operation, "booking_type": "lab" if chosen.lab else "doctor"}), None, ""
        try:
            prover = await bridge.operations(request, link)
            if prover is not None and str(chosen.provider_id) == str(link.provider_id):
                result = await prover.open_chosen(session_id=link.provider_session_id, kind=operation, reference=chosen.reference, lab_times=lab_times, when=when)
            elif prover is not None:
                state = await prover.state_store.get(link.provider_session_id)
                proved = (state.verified_phone or state.phone) if state is not None else None        # after a restart only the mobile is left: its own code is needed anyway
                if proved:
                    step = await bridge.start_manage(request, chosen.provider_id, operation, language, reference=chosen.reference, when=when)
                    own = await bridge.operations(request, step)
                    result = await own.begin_manage(session_id=step.provider_session_id, phone=proved) if own is not None else None
                    lead = _say(language, f"الحجز ده في {chosen.place or 'مكان تاني'}، وكل مكان بيأكد التغيير بكود خاص بيه.\n", f"That appointment is at {chosen.place or 'another place'}, and each place confirms a change with its own code.\n")
        except TurnRefused:
            raise
        except Exception as exc:  # noqa: BLE001 - nothing was changed; the choice stays open
            logger.warning("global_mobile_open_failed error_type=%s", type(exc).__name__)
        logger.info("global_mobile_open kind=%s ok=%s", operation, result is not None)
        if result is None:
            again = manage.ManageRequest(kind=operation, wanted=wanted, step="choose", link=link, found=found, picked=index, new_day=when[0], new_time=when[1])
            return reply(_say(language, "مقدرتش أكمل على الحجز ده دلوقتي، ومفيش حاجة اتغيرت. نجرب تاني بعد دقيقة؟", "I could not go on with that appointment right now, and nothing was changed. Shall we try again in a minute?"),
                         stage=f"awaiting_{operation}_booking_selection"), context, await save(again)
        return reply(lead + (result.reply or ""), stage=result.stage), context, await save(None, step)

    text = manage.without_reference(message)
    phone = normalize_phone_text(text)
    if pending is not None and manage.is_stop(message):
        return await over(_say(language, "تمام.", "Okay.") if pending.kind == "view" else manage.stopped_text(language))

    # ------------------------------------------------------------------------------------------------ the mobile
    if phone is not None:
        link = await _begin(bridge, request, kind=kind, phone=phone, places=places, wanted=wanted, only=only, language=language)
        saved = await save(asked("code", link=link))
        await by_number.even(started, link is not None)
        return reply(_ask_code(language, bridge.codes_in_the_console()), stage=CODE_STAGE), context, saved
    if pending is None:
        return reply(_ask_mobile(kind, language), stage=_phone_stage(kind)), context, await save(asked("phone"))

    digits = re.sub(r"[\s\-]", "", to_ascii_digits(text))
    # ------------------------------------------------------------------------------------------------ the code
    if pending.step == "code" and re.fullmatch(r"\d{4,8}", digits):
        if pending.link is not None and await _prove(bridge, request, pending.link, digits):
            return await list_them(pending.link)
        await by_number.even(started, pending.link is not None)
        if pending.wrong + 1 >= by_number.MAX_CODES:
            return reply(by_number.too_many(language), stage=_phone_stage(kind)), context, await save(asked("phone"))
        return reply(by_number.wrong_code(language), stage=CODE_STAGE), context, await save(pending.model_copy(update={"wrong": pending.wrong + 1}))

    # ------------------------------------------------------------------------------------------------ whose appointments: the national ID, or the booking number
    if pending.step == "identity":
        reference, national_id = manage.reference_in(message), resolve_national_id(text)
        if reference or national_id:
            return await list_them(pending.link, national_id=None if reference else national_id, reference=reference, tries=pending.wrong)

    # ------------------------------------------------------------------------------------------------ which one
    if pending.step == "choose":
        operation = manage.operation_said(message)
        index = manage.pick_found(message, pending.found, places)
        if index is None and (len(pending.found) == 1 or pending.picked is not None) and (operation is not None or pending.kind != "view" and is_affirmative(message)):
            index = pending.picked or 0
        if index is None and is_negative(message):
            return await over(_say(language, "تمام.", "Okay.") if pending.kind == "view" else manage.stopped_text(language))
        operation = operation or (pending.kind if pending.kind != "view" else None)
        if index is not None and operation is not None:
            return await open_one(pending.link, pending.found, index, operation)
        if operation is not None and index is None and operation != pending.kind:                 # "الغي حجزي" while they are shown: which of them
            kind = operation
            return reply(_listing(kind, language, pending.found, more=False, plain=bridge.channel_of(request) == "voice"), stage=f"awaiting_{kind}_booking_selection"), context, \
                await save(pending.model_copy(update={"kind": kind, "asked": 1, "picked": None, "new_day": when[0], "new_time": when[1]}))
        if index is not None and len(message.split()) <= 4:
            return reply(_say(language, f"{manage.found_text(pending.found[index], language)}.\nنلغي الحجز ده ولا نغير ميعاده؟", f"{manage.found_text(pending.found[index], language)}.\nShould I cancel it or reschedule it?"),
                         stage="bookings_listed"), context, await save(pending.model_copy(update={"picked": index}))
        if operation is None:
            return None, context, await save(None)                                  # the list was the answer: the message is read as usual

    # ------------------------------------------------------------------------------------------------ none of it: asked again, then the message is read as usual
    if pending.asked >= 2 and not any(ch.isdigit() for ch in digits) or len(message.split()) > 6:
        return None, context, await save(None)
    stage = {"phone": _phone_stage(kind), "code": CODE_STAGE, "identity": "awaiting_national_id", "choose": f"awaiting_{kind}_booking_selection"}[pending.step]
    if pending.step == "phone":
        text = _say(language, "رقم الموبايل لازم يكون 11 رقم. ممكن الرقم تاني؟", "The mobile number must have 11 digits. What is it?") if any(ch.isdigit() for ch in digits) else _ask_mobile(kind, language)
    elif pending.step == "code":
        text = by_number.wrong_code(language) if any(ch.isdigit() for ch in digits) else _say(language, "ممكن كود التأكيد اللي وصل على الموبايل؟ أرقام بس.", "What is the verification code that arrived on the mobile? Digits only.")
    elif pending.step == "identity":
        text = _say(language, "الرقم القومي لازم يكون 14 رقم. ممكن الرقم تاني، أو رقم الحجز؟", "The national ID must have 14 digits. What is it, or what is the booking number?") if any(ch.isdigit() for ch in digits) else identity_text(language)
    else:
        text = _say(language, "أنهي حجز فيهم؟ يكفي رقمه في القايمة، مثلاً 1.", "Which one? Its number in the list is enough, for example 1.")
    return reply(text, stage=stage), context, await save(pending.model_copy(update={"asked": min(3, pending.asked + 1)}))


async def _begin(bridge: Any, request: Any, *, kind: str, phone: str, places: list, wanted: str | None, only: tuple, language: str) -> Any:
    """The step whose place sent the code, or None: no appointment on this mobile, or no code possible right now. The caller says the same for all of them."""
    try:
        place = None
        for allowed in ([p for p in places if p.id in only], places):                 # the named place first: then no second code is needed there
            place = place or (await bridge.place_that_can_ask(request, phone=phone, places=allowed, wanted=wanted) if allowed else None)
        if place is None:
            logger.info("global_mobile_lookup found=no")
            return None
        link = await bridge.start_manage(request, place, kind, language)
        operations = await bridge.operations(request, link)
        begun = operations is not None and await operations.begin_proof(session_id=link.provider_session_id, phone=phone)
        logger.info("global_mobile_lookup found=yes code=%s", "asked" if begun else "not_possible_now")
        return link if begun else None
    except TurnRefused:
        return None
    except Exception as exc:  # noqa: BLE001 - never said: an error only for mobiles that have appointments would say that they have
        logger.warning("global_mobile_lookup_failed error_type=%s", type(exc).__name__)
        return None


async def _prove(bridge: Any, request: Any, link: Any, code: str) -> bool:
    try:
        operations = await bridge.operations(request, link)
        return operations is not None and await operations.prove(session_id=link.provider_session_id, code=code)
    except TurnRefused:
        return False
    except Exception as exc:  # noqa: BLE001
        logger.warning("global_mobile_code_failed error_type=%s", type(exc).__name__)
        return False
