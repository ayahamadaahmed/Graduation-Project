"""Changing or cancelling an appointment by its number, when this conversation did not make it (another session, a call, the reception).

    number -> mobile -> code -> the appointment

The Backend looks for ONE current appointment that has this number AND this mobile, at any place (``bridge.place_of_booking``); only its place comes back, to the
server. The code is then the place's own: its MCP session, its tenant credential, its verification service, for this one operation. Nothing of the
appointment is read before the code is right.

Nobody is told, before that, whether the number exists, where the appointment is or whose it is: a pair that fits and one that does not get the same words, the
same fields and about the same time, at every step, until a right code is given. So all replies up to there are written here, and the real step
(``ManageRequest.link``) stays on the server. What is typed here (a mobile, a code) is not kept in the conversation's history and goes to no model.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from datetime import date
from typing import Any

from medmind.engine.discovery.handoff import manage
from medmind.engine.discovery.turn.api import GlobalChatResponse
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.engine.discovery.turn.ports import handoff_bridge
from medmind.entity_resolution import to_ascii_digits

logger = logging.getLogger("uvicorn.error")

EVEN_SECONDS = 0.8                    # an answer comes after this long at the earliest, whether something was found or not
EVEN_AT_MOST = 4.0
_TOOK: deque[float] = deque(maxlen=20)  # how long the last real ones took here: on a slow server the others wait as long
MAX_CODES = 5                         # wrong codes for one mobile, as the Backend's own limit
CODE_STAGE = "awaiting_verification_code"


def say(language: str, ar: str, en: str) -> str:
    return en if language == "en" else ar


def _ask_mobile(kind: str, reference: str, language: str) -> str:
    return say(language, f"تمام، {'هنلغي' if kind == 'cancel' else 'هنغير ميعاد'} الحجز رقم {reference}. ممكن رقم الموبايل اللي اتحجز بيه؟",
                f"Sure, let's {'cancel' if kind == 'cancel' else 'reschedule'} appointment {reference}. What mobile number was it booked with?")


def _ask_code(language: str, console: bool) -> str:
    text = say(language, "لو رقم الحجز والموبايل مطابقين لحجز قائم، هيوصل كود تأكيد على الموبايل ده. ممكن الكود؟\nلو موصلش خلال دقيقة، نراجع رقم الحجز أو رقم الموبايل ونكتبه تاني.",
                "If the booking number and the mobile match a current appointment, a verification code will arrive on that mobile. What is the code?\n"
                "If it does not arrive within a minute, check the booking number or the mobile and send it again.")
    return text + console_note(language, console)


def console_note(language: str, console: bool) -> str:
    """Of this server, never of one number."""
    return (say(language, "\n(وضع اختبار: الأكواد بتظهر في شاشة السيرفر، ومش بتتبعت على واتساب.)", "\n(Test mode: codes are shown in the server window; they are not sent by WhatsApp.)") if console else "")


def wrong_code(language: str) -> str:
    return say(language, "الكود مش مظبوط أو انتهت صلاحيته. ممكن الكود تاني؟ ولكود جديد، نكتب رقم الموبايل تاني.",
                "That code is not correct or has expired. What is the code? For a new one, send the mobile number again.")


def too_many(language: str) -> str:
    return say(language, "الكود اتكتب غلط أكتر من مرة. ولكود جديد، ممكن رقم الموبايل تاني؟", "Too many wrong codes. For a new one, what is the mobile number?")


async def even(started: float, real: bool) -> None:
    """The answer does not come earlier when there was nothing to do. ``real``: something was found, and its time is what the others wait."""
    took = time.monotonic() - started
    if real:
        _TOOK.append(took)
    await asyncio.sleep(max(0.0, (min(EVEN_AT_MOST, max(EVEN_SECONDS, *_TOOK)) if _TOOK and EVEN_SECONDS else EVEN_SECONDS) - took))


async def by_reference_turn(*, kind: str, reference: str, pending: Any, message: str, payload: Any, request: Any, context: Any, version: int, store: Any, service: Any, language: str,
                            phone: str | None = None, when: tuple = (None, None)) -> tuple[Any, Any, int]:
    """(the answer, or None when the message is about something else; the context; its version). ``pending``: the ManageRequest of the message before, None for
    the first message. ``phone``: a mobile the patient already gave in this conversation for the same wish."""
    from medmind.workflows.patient_verification_gate import normalize_phone_text

    bridge, started = handoff_bridge(), time.monotonic()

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

    said = manage.without_reference(message)
    renewed = pending is None or manage.reference_in(message) is not None                      # the first message, or a corrected number
    phone = normalize_phone_text(said) or (phone if renewed else None)
    if not renewed and phone is None and manage.is_stop(message):
        return reply(manage.stopped_text(language), stage=None, active=False), context, await save(None)

    # ------------------------------------------------------------------------------------------------ the mobile: is there such an appointment?
    if phone is not None:
        link = await _begin(bridge, request, kind=kind, reference=reference, phone=phone, language=language, when=when)
        saved = await save(manage.ManageRequest(kind=kind, reference=reference, new_day=when[0], new_time=when[1], step="code", link=link))
        await even(started, link is not None)
        return reply(_ask_code(language, bridge.codes_in_the_console()), stage=CODE_STAGE), context, saved
    if renewed:
        return reply(_ask_mobile(kind, reference, language), stage=f"awaiting_{kind}_national_id"), context, \
            await save(manage.ManageRequest(kind=kind, reference=reference, new_day=when[0], new_time=when[1], step="phone"))

    # ------------------------------------------------------------------------------------------------ the code
    digits = re.sub(r"[\s\-]", "", to_ascii_digits(said))
    if pending.step == "code" and re.fullmatch(r"\d{4,8}", digits):
        if pending.link is not None:
            result = await _step(bridge, request, pending.link, digits, context=context, service=service)
            if result is not None:                                     # the code was right: from here it is the place's own step
                going_on = result.outcome == "open"
                saved = await save(None, pending.link if going_on else None)
                logger.info("global_reference_verified kind=%s stage=%s", kind, result.stage)
                return reply(result.reply or manage.stopped_text(language), stage=result.stage, active=going_on), context, saved
        await even(started, pending.link is not None)
        if pending.wrong + 1 >= MAX_CODES:
            return reply(too_many(language), stage=f"awaiting_{kind}_national_id"), context, await save(manage.ManageRequest(kind=kind, reference=reference, new_day=when[0], new_time=when[1], step="phone"))
        return reply(wrong_code(language), stage=CODE_STAGE), context, await save(pending.model_copy(update={"wrong": pending.wrong + 1}))

    # ------------------------------------------------------------------------------------------------ neither: asked once more, then the message is read as usual
    if any(ch.isdigit() for ch in digits) and len(said.split()) <= 4:
        text = say(language, "رقم الموبايل لازم يكون 11 رقم. ممكن الرقم تاني؟", "The mobile number must have 11 digits. What is it?") if pending.step == "phone" else wrong_code(language)
    elif pending.asked >= 2 or len(message.split()) > 6:
        return None, context, await save(None)
    else:
        text = _ask_mobile(kind, reference, language) if pending.step == "phone" else say(language, "ممكن كود التأكيد اللي وصل على الموبايل؟ أرقام بس.", "What is the verification code that arrived on the mobile? Digits only.")
    stage = f"awaiting_{kind}_national_id" if pending.step == "phone" else CODE_STAGE
    return reply(text, stage=stage), context, await save(pending.model_copy(update={"asked": min(3, pending.asked + 1)}))


async def _begin(bridge: Any, request: Any, *, kind: str, reference: str, phone: str, language: str, when: tuple = (None, None)) -> Any:
    """The place's step with its code sent, or None: no such appointment, another mobile, no code possible right now. The caller says the same for all of them."""
    try:
        place = await bridge.place_of_booking(request, reference=reference, phone=phone)
        if place is None:
            logger.info("global_reference_lookup found=no")
            return None
        link = await bridge.start_manage(request, place, kind, language, reference=reference, when=when)
        operations = await bridge.operations(request, link)
        begun = await operations.begin_manage(session_id=link.provider_session_id, phone=phone) if operations is not None else None
        logger.info("global_reference_lookup found=yes code=%s", "asked" if begun is not None else "not_possible_now")
        return link if begun is not None else None
    except TurnRefused:
        return None
    except Exception as exc:  # noqa: BLE001 - never said: an error only for numbers that exist would say that they exist
        logger.warning("global_reference_lookup_failed error_type=%s", type(exc).__name__)
        return None


async def _step(bridge: Any, request: Any, link: Any, code: str, *, context: Any, service: Any) -> Any:
    """The place's answer to the RIGHT code; None for every other outcome (wrong, expired, locked, no code sent, not reachable)."""
    async def lab_times(branch_id: str, day: str) -> list:
        return await service.lab_slots(provider_id=link.provider_id, branch_id=branch_id, slot_date=date.fromisoformat(day))

    try:
        operations = await bridge.operations(request, link)
        if operations is None:
            return None
        result = await operations.step(session_id=link.provider_session_id, message=code, context=context, models=None, lab_times=lab_times)
        state = await operations.state_store.get(link.provider_session_id)
        return result if state is not None and state.patient_credential else None         # the credential is what proves it, not a stage or a wording
    except TurnRefused:
        return None
    except Exception as exc:  # noqa: BLE001
        logger.warning("global_reference_step_failed error_type=%s", type(exc).__name__)
        return None
