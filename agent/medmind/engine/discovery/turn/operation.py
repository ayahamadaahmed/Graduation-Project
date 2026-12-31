"""A message while a booking, cancellation or change is open (Component 8): one conversation, one engine.

The step gets what answers it. Everything else is the conversation's own: a question is answered and the step asks again; another doctor,
place, day or time leaves the step, with nothing written, and the same message goes on as a search. A step that is over lets go of the
conversation at once (before, "شكرا" or a new search after a completed booking still went to the provider's agent).

What a patient types into a step can be a national ID or a code: such messages are never put in the conversation's history.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

from medmind.engine.discovery.handoff import manage as global_manage
from medmind.engine.discovery.planning.planner import DOCTOR_ORG_TYPES, GlobalDiscoveryPlan
from medmind.engine.discovery.turn.api import GlobalChatResponse
from medmind.engine.discovery.turn.common import chosen_provider_name
from medmind.engine.discovery.turn.handover import lab_handoff_stopped_turn, manage_turn
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.engine.discovery.turn.ports import handoff_bridge
from medmind.engine.operations.runner import ask_again

from medmind.understanding.expected_input import CONFIRMATION_STAGES, explicit_confirmation

logger = logging.getLogger("uvicorn.error")

_ENDED = ("الخطوة دي انتهى وقتها، ومفيش حاجة اتحجزت. ممكن نختار الميعاد تاني؟",
          "That step has timed out, and nothing was booked. Shall we pick the time again?")
_STOPPED = ("تمام، وقفنا الحجز هنا ومفيش حاجة اتحجزت. لو المقصود ميعاد محجوز قبل كده، ممكن نقول «عايز ألغي ميعادي».",
            "Okay, I stopped here and nothing was booked. If you meant an appointment you already have, say \"cancel my appointment\".")
_NOTHING_CHANGED = ("تمام، مفيش حاجة اتغيرت في الحجوزات.", "Okay, nothing was changed in your appointments.")
_NEXT = ("لو فيه ميعاد أو دكتور تاني أنسب، نشوفه سوا.", "If another time or doctor suits better, we can look for it.")
_PERSON = ("مش هقدر أوصل حضرتك بموظف من هنا. ممكن نتواصل مع المكان نفسه مباشرة، ونقدر نكمل هنا في أي وقت.",
           "I cannot connect you to a staff member from here. You can contact the place directly, and we can go on here at any time.")


_WRITES = CONFIRMATION_STAGES - {"awaiting_phone_confirmation"}


@dataclass
class After:
    """The step did not decide the turn: the conversation goes on with this. ``plan``: how the message was already read (no second model
    call). ``step``: the open step's question, asked again after the answer."""
    context: Any
    version: int
    plan: GlobalDiscoveryPlan | None = None
    step: tuple[str, str] | None = None


def _pick(pair: tuple[str, str], language: str) -> str:
    return pair[1] if language == "en" else pair[0]


async def _save(store, payload, context, version) -> int:
    try:
        return await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc


async def _step_of(operations: Any, link: Any) -> Any:
    """The open step as it was before this message (its appointment and doctor), or None."""
    try:
        state = await operations.state_store.get(link.provider_session_id) if operations is not None else None
        return state.model_copy(deep=True) if state is not None else None
    except Exception:  # noqa: BLE001 - only what is remembered about the booking is shorter
        return None


async def open_stage(store: Any, session_id: str, request: Any) -> str:
    """The step that is still open in this conversation, for a channel that has to know it after an answer beside the step (a phone call: which number is being
    collected, which review is waiting for its yes). "" when none is."""
    context, _ = await store.get_global_context(session_id=session_id)
    if context is not None and context.handoff is not None:
        state = await _step_of(await handoff_bridge().operations(request, context.handoff), context.handoff)
        return str(getattr(state, "stage", None) or "")
    managing = getattr(context, "manage", None)
    if managing is None:
        return ""
    return {"phone": f"awaiting_{managing.kind}_national_id", "code": "awaiting_verification_code", "identity": f"awaiting_{managing.kind}_identity",
            "choose": f"awaiting_{managing.kind}_booking_selection"}.get(managing.step, "")


def _when_of(state: Any) -> tuple[str | None, str | None]:
    """The new day and time asked for in the step that is left: the next place's step goes on with them."""
    said = getattr(state, "pending_operation_entities", None) or {}
    return said.get("date_text"), said.get("time_text")


async def _elsewhere(message: str, link: Any, context: Any, request: Any, state: Any) -> bool:
    """While a change or a cancellation is open: the message gives the number of this conversation's appointment at ANOTHER place (or one that was
    cancelled), or names another place."""
    from medmind.workflows.transaction import awaiting_recovery

    if state is None or awaiting_recovery(state) is not None:                # a write without a known outcome is settled first
        return False
    reference = global_manage.reference_in(message)
    known = global_manage.booked_as(reference, context.booked) if reference else None
    if known is not None:
        return known.status != "booked" or str(known.provider_id) != str(link.provider_id)
    if reference is not None and not state.patient_credential and not global_manage.same_reference(reference, state.appointment_reference):
        return len(await handoff_bridge().bookable_places(request)) > 1      # nothing is proven here yet: the number and the mobile find the place
    if len(message.split()) > 8 or any(ch.isdigit() for ch in message):
        return False
    named = global_manage.places_named(message, await handoff_bridge().bookable_places(request))
    return len(named) == 1 and str(named[0].id) != str(link.provider_id)


def _with_the_number_of_now(payload: Any, context: Any) -> Any:
    """An appointment that was moved here is known by its new number too."""
    reference = global_manage.reference_in(payload.message)
    known = global_manage.booked_as(reference, context.booked) if reference else None
    if known is None or global_manage.same_reference(reference, known.reference):
        return payload
    return payload.model_copy(update={"message": f"{global_manage.without_reference(payload.message)} {known.reference}".strip()})


def _noted(context: Any, link: Any, result: Any, before: Any) -> Any:
    """What was booked, moved or cancelled in this conversation, so that the next change finds the right appointment and place."""
    booked = global_manage.after_operation(context.booked, operation=result.operation, provider_id=link.provider_id, kind=link.booking_type, reference=str(result.reference or "") or None,
                                           before=getattr(before, "appointment_reference", None), doctor=getattr(before, "doctor_name", None))
    return context.model_copy(update={"booked": booked})


async def operation_turn(*, payload, request, context, version, store, service) -> GlobalChatResponse | After:
    bridge, link = handoff_bridge(), context.handoff
    language = context.conversation_language or "ar"

    def said(reply: str, *, stage: str | None = None, active: bool = False, pending=()) -> GlobalChatResponse:
        request.state.global_reply_fixed = True
        return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=["provider_id"] if active else [],
                                  pending_filters=list(pending), handoff={"active": active, "stage": stage})

    async def let_go(*, used: bool = False):
        """The conversation is free again. ``used``: the chosen time was booked or is gone, so it is no longer a choice."""
        updated = context.model_copy(deep=True)
        updated.handoff, updated.pending_question = None, None
        if used:
            updated.selected_option_id = updated.displayed_slots = updated.kept_time = updated.kept_day = None
            updated.last_list = None
        return updated, await _save(store, payload, updated, version)

    async def lab_times(branch_id: str, day: str) -> list:
        """A laboratory appointment's new times: the public times of ITS laboratory (the link's place) at its branch."""
        return await service.lab_slots(provider_id=link.provider_id, branch_id=branch_id, slot_date=date.fromisoformat(day))

    before_step = None
    try:
        operations = await bridge.operations(request, link)
        before_step = await _step_of(operations, link)
        if context.explained_beside:
            context = context.model_copy(update={"explained_beside": False})
            version = await _save(store, payload, context, version)
            stage = getattr(before_step, "stage", None)
            if stage in _WRITES and explicit_confirmation(payload.message, None) == "yes":        # "تمام" to the explanation books, moves and cancels nothing
                logger.info("global_operation_asked_again stage=%s", stage)
                request.state.global_channel_result = {"language": language, "stage": stage}
                return said(ask_again(before_step), stage=stage, active=True, pending=["manage_booking"] if link.operation != "book" else ["handoff_booking"])
        if link.operation != "book" and await _elsewhere(payload.message, link, context, request, before_step):
            updated, saved = await let_go()                                  # nothing was written: the same wish at the place of that number
            updated = updated.model_copy(update={"manage": global_manage.ManageRequest(kind=link.operation, reference=getattr(before_step, "asked_reference", None),
                                                                                       wanted=getattr(before_step, "wanted_kind", None))})
            answered, updated, saved = await manage_turn(intent=None, payload=payload, request=request, context=updated, version=saved, store=store, service=service,
                                                         phone=getattr(before_step, "phone", None), when=_when_of(before_step))
            return answered if answered is not None else After(updated, saved)
        payload = _with_the_number_of_now(payload, context)
        number = global_manage.reference_in(payload.message)
        result = None if operations is None else await operations.step(session_id=link.provider_session_id, message=payload.message, context=context,
                                                                       models=service.planner.models, lab_times=lab_times, review_heard=getattr(request.state, "global_review_heard", True))
    except TurnRefused:
        raise
    except Exception as exc:
        logger.exception("global_operation_failed")
        raise TurnRefused(status_code=503, detail="The booking assistant could not process this message right now. Please try again.") from exc

    if link.operation != "book" and number and result is not None and str(result.response_type or "").endswith("_reference_not_found"):
        updated, saved = await let_go()                                      # not one of this mobile's appointments here: looked for everywhere, as a number given first
        updated = updated.model_copy(update={"manage": global_manage.ManageRequest(kind=link.operation)})
        answered, updated, saved = await manage_turn(intent=None, payload=payload, request=request, context=updated, version=saved, store=store, service=service,
                                                     phone=getattr(before_step, "verified_phone", None) or getattr(before_step, "phone", None), when=_when_of(before_step))
        return answered if answered is not None else After(updated, saved)
    if result is None:                                                       # the step is lost (expired, restarted) or the place may not take it
        await let_go()
        logger.info("global_operation_ended reason=no_step kind=%s", link.operation)
        return said(_pick(_NOTHING_CHANGED if link.operation != "book" else _ENDED, language))
    language, managing = result.language, result.operation != "book"
    request.state.global_channel_result = {"language": language, "stage": result.stage, "response_type": result.response_type,
                                           "provider_tenant_id": operations.tenant_id,
                                           **({"appointment_reference": str(result.reference)} if result.reference else {})}
    logger.info("global_operation_step kind=%s outcome=%s stage=%s type=%s", result.operation, result.outcome, result.stage, result.response_type)

    if result.outcome == "open":
        reading = result.reading
        if reading is not None and reading.kind == "question":
            return After(context, version, plan=reading.plan, step=(result.stage, language))
        if reading is not None and reading.kind == "person":
            state = type("Step", (), {"stage": result.stage, "language": language})
            return said("\n".join(filter(None, (_pick(_PERSON, language), ask_again(state)))), stage=result.stage, active=True)
        return said(result.reply, stage=result.stage, active=True, pending=["manage_booking"] if managing else ["handoff_booking"])

    if result.outcome == "leave":
        updated, saved = await let_go()
        await bridge.keep_patient(request, payload.session_id, link)
        if result.reading.kind == "search":
            request.state.global_channel_result = {"language": language, "stage": None}
            return After(updated, saved, plan=result.reading.plan)
        if result.reading.kind == "stop":
            return said(_pick(_STOPPED, language))
        answered, updated, saved = await manage_turn(intent=global_manage.Intent(result.reading.manage, True), payload=payload, request=request,
                                                     context=updated, version=saved, store=store, service=service)
        return answered if answered is not None else After(updated, saved)

    if result.outcome == "refused":                                          # nothing was booked; what was chosen stays, and the place can go on with it
        await let_go()
        place = chosen_provider_name(context, language)
        request.state.global_booking_asked = True                            # "نكمل الحجز" starts again, with other details
        direct = "" if not place else f" Please book it with {place} directly." if language == "en" else f" ممكن يتم مع {place} مباشرة."
        return said(result.reply + direct, stage=result.stage, pending=["booking_not_available"])
    if result.outcome in ("slot_taken", "lab_refused", "lab_unavailable") and link.booking_type == "lab":
        await bridge.keep_patient(request, payload.session_id, link)
        return await lab_handoff_stopped_turn(out={"reply": result.reply, "stage": result.stage}, payload=payload, request=request, context=context,
                                              version=version, store=store, service=service, language=language)
    if result.outcome == "slot_taken":                                       # that day is read again; the patient's details are kept
        day = next((e.slot_date for e in getattr(context.displayed_slots, "entries", ()) if e.option_id == context.selected_option_id), None) \
            or context.criteria.target_date
        updated, saved = await let_go(used=True)
        await bridge.keep_patient(request, payload.session_id, link)
        request.state.global_operation_note = result.reply
        return After(updated, saved, plan=GlobalDiscoveryPlan(action="search", booking_type="doctor", org_types=list(DOCTOR_ORG_TYPES),
                                                              date_text=str(day) if day else None))
    if result.outcome == "completed":
        context = _noted(context, link, result, before_step)
    await let_go(used=result.outcome == "completed")
    if result.outcome == "completed" and not managing:                       # another booking here asks for nothing that was proved a moment ago
        await bridge.keep_patient(request, payload.session_id, link)
    if result.outcome == "stopped" and not managing:
        await bridge.keep_patient(request, payload.session_id, link)
        reply = "\n".join(filter(None, (result.reply or _pick(_ENDED, language), _pick(_NEXT, language) if result.reply else None)))
        return said(reply, stage=result.stage)
    return said(result.reply or _pick(_NOTHING_CHANGED, language), stage=result.stage,
                pending=["booking_not_available"] if result.outcome == "held" else ())


async def explained_beside_a_step(store: Any, session_id: str) -> None:
    """A medical explanation was read while a booking step is open. It ends with its own last word, not with the step's question; the step stays as it is, and
    ``operation_turn`` knows that a bare "تمام" now may be about the explanation."""
    try:
        context, version = await store.get_global_context(session_id=session_id)
        if context is not None and context.handoff is not None and not context.explained_beside:
            await store.save_global_context(session_id=session_id, context=context.model_copy(update={"explained_beside": True}), expected_version=version)
    except Exception as exc:  # noqa: BLE001 - said by the caller's own answer; the step then only asks as usual
        logger.warning("explained_beside_not_kept error_type=%s", type(exc).__name__)


def with_step(response: GlobalChatResponse, step: tuple[str, str]) -> GlobalChatResponse:
    """The answer to a question beside the step, then the step's own question again."""
    stage, language = step
    asks = ask_again(type("Step", (), {"stage": stage, "language": language}))
    lead = "And to go on with what we were doing: " if language == "en" else "ونكمل اللي كنا فيه: "
    return response.model_copy(update={"reply": response.reply + ("\n" + lead + asks if asks else ""), "handoff": {"active": True, "stage": stage}})
