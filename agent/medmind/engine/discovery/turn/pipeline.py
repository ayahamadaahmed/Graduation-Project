"""
One Global turn, in order: safety first, the turn itself (global_chat_turn), then the steps after it (finish_chat_turn). The
entry point is run_turn.

Folder 07B-2: moved here unchanged from app/api/routers/global_ai.py (see docs/FOLDER_07B2_GLOBAL_ENGINE.md).
"""
from __future__ import annotations

import contextlib
import logging
import re
import time
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import Any

from medmind.engine.pipeline import Pipeline, Turn, run_stages, safety_stage
try:                                              # Folder 15: the Medical Information Agent's turn (MEDMIND_MEDICAL_INFO)
    from rag_agent.medical_information.stages import global_medical_stage
except ImportError:                               # medkb not installed (pip install -e agent --no-deps): booking only, as before
    async def global_medical_stage(turn):
        return None
from medmind.models import budget as budgets
from medmind.consultation_policy import explicit_consultation_mode, explicit_day_text, get_consultation_mode_question
from medmind.engine.discovery.handoff import manage as global_manage
from medmind.engine.discovery.planning.changes import (
    carried_doctor_types,
    clear_names,
    cleared_note,
    clearing_changes,
    doctor_type_restriction,
)
from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan
from medmind.engine.discovery.planning.readiness import evaluate_search_readiness
from medmind.engine.discovery.replies.discovery import (
    describe_doctors,
    describe_providers,
    lab_list_closing,
    no_results_reply,
    widening,
    providers_found_reply,
)
from medmind.engine.discovery.replies.doctor import conversation_language, provider_first_reply
from medmind.engine.discovery.search.slot_options import build_provisional_booking_options
from medmind.engine.discovery.search.slot_selection import extract_offered_time_reply
from medmind.engine.discovery.session.adapter import GlobalSearchPatch, GlobalTurnAdapter
from medmind.engine.discovery.session.carry import stale_filters
from medmind.engine.discovery.session.context import GlobalDiscoveryContext, GlobalSearchCriteria
from medmind.engine.discovery.session.pending import another_day_wanted, any_time_wanted, question_still_open, read_value_answer, search_again_wanted, widening_accepted
from medmind.engine.discovery.turn.api import GlobalChatRequest, GlobalChatResponse
from medmind.engine.discovery.turn.catalog import LazyGlobalDiscoveryService
from medmind.engine.discovery.turn.choices import (
    choice_in_progress,
    choice_service_terms,
    no_list_turn,
    offer_declined_turn,
    provider_choice_turn,
    provider_pick_turn,
    provider_service_turn,
    service_pick_turn,
    times_unclear_turn,
    without_left_places,
)
from medmind.engine.discovery.turn.common import (
    choice_label,
    choice_language_text,
    chosen_provider_name,
    last_assistant_reply,
    offer_payload,
    recent_history,
    remember_offer,
    reset_provider_choice,
)
from medmind.engine.discovery.turn.discovery import (
    index_doctors_for_preview,
    provider_discovery_turn,
    provider_info_turn,
    remember_displayed_providers,
)
from medmind.engine.discovery.turn.handover import (
    SearchAgain,
    booking_off_turn,
    handoff_is_offered,
    handoff_start_turn,
    manage_turn,
    pending_answer_turn,
    slot_pick_turn,
    stop_handed_over_booking,
)
from medmind.engine.discovery.replies.doctor import count_ar, said_conditions, with_free_doctors
from medmind.engine.discovery.session.line import line_answer, line_of, on_line, only_here_text, opening_text, pinned, published
from medmind.engine.discovery.choice.slots import SlotPick
from medmind.engine.discovery.turn.in_place import answer as in_place_answer
from medmind.engine.discovery.turn.information import after_medical, asked, from_plan, information_turn, medical_first, with_the_one_asked_about
from medmind.engine.discovery.replies.reception import only_opening, opening, said_thanks
from medmind.engine.discovery.turn.listed import (
    asks_for_doctors, doctors_list_turn, kind_turn, more_doctors_turn, nothing_more, only_a_kind, picked_doctor, service_answer_turn, wants_more, which_test,
)
from medmind.engine.discovery.turn.nearest import both_modes_text, nearest_of_each_mode
from medmind.engine.discovery.turn.in_place import as_it_was_shown, as_the_nearest, leaves_the_only_place, nearest_day, the_only_place, with_another_service, labs_that_day, nobody_that_day, searched_days
from medmind.engine.discovery.turn.named import (
    answer_place_question, any_place_plan, clean_names, named_doctor, named_place_turn, place_only_plan, said_by_name,
)
from medmind.engine.discovery.turn.operation import After, explained_beside_a_step, operation_turn, with_step
from medmind.engine.discovery.turn.outcomes import degraded_answer, PLANNING_UNAVAILABLE_REPLY, PlanningUnavailable, TurnRefused
from medmind.engine.discovery.turn.ports import TurnRequest, handoff_bridge
from medmind.engine.discovery.turn.wording import (
    apply_availability_disclosure,
    build_reply,
    confirm_provider_pick,
    frame_choice_step,
    prefix_reply,
    verbalize_chat_response,
)
from medmind.resolvers.date import cairo_today
from medmind.safety.guard import check_message, language_of as language_of_alert, reply_for as safety_reply

logger = logging.getLogger(__name__)


# P1-E: the only search conditions session_state shows (what the patient asked for; never free text they typed beyond these)
_STATE_CRITERIA = ("booking_type", "specialty", "target_date", "consultation_mode", "location", "sector_type", "provider_id")


class GlobalTurnWork(SimpleNamespace):
    """The working state of one Global turn, handed from stage to stage (Folder 07C-2): the request, the session, what was read and
    understood, the search and its results."""

    def keep(self, scope: dict[str, Any], *names: str) -> None:
        """Keeps the stage's values that later stages read (only those this stage really set)."""
        for name in names:
            if name in scope:
                setattr(self, name, scope[name])


def session_state_of(context) -> dict[str, Any]:
    """
    P1-E. The test-only view of ONE session's state (whitelist): the chosen place, doctor, services and branch (catalog ids and
    names), the picked time, the kept search conditions, the list the patient read last and the pending question's kind. Nothing
    else: no national ID, phone, code or token, no message text, no handoff ticket or provider session, nothing of another session.
    """
    if context is None:
        return {"exists": False}
    criteria = context.criteria.model_dump(mode="json")
    selection = getattr(context, "provider_selection", None)

    def item(entries, item_id):
        entry = next((e for e in entries if e.item_id == item_id), None) if item_id is not None else None
        return {"id": str(entry.item_id), "name_ar": entry.name_ar, "name_en": entry.name_en} if entry is not None else None

    picked = None
    slots = getattr(context, "displayed_slots", None)
    if context.selected_option_id is not None and slots is not None:
        entry = next((e for e in slots.entries if e.option_id == context.selected_option_id), None)
        if entry is not None:
            picked = {"option_id": str(entry.option_id), "slot_date": entry.slot_date.isoformat(),
                      "slot_time": entry.slot_time.strftime("%H:%M"), "number": entry.position}
    provider = getattr(context, "selected_provider", None)
    pending = getattr(context, "pending_question", None)
    return {
        "exists": True,
        "revision": context.revision,
        "language": context.conversation_language,
        "criteria": {key: criteria.get(key) for key in _STATE_CRITERIA},
        "provider": ({"id": str(provider.provider_id), "name_ar": provider.provider_name_ar, "name_en": provider.provider_name}
                     if provider is not None else None),
        "doctor": item(selection.doctors, selection.doctor_id) if selection is not None else None,
        "services": [s for s in (item(selection.services, sid) for sid in selection.service_ids) if s] if selection is not None else [],
        "branch": item(selection.branches, selection.branch_id) if selection is not None else None,
        "booking_type": selection.booking_type if selection is not None else criteria.get("booking_type"),
        "selected_slot": picked,
        "slots_shown": len(slots.entries) if slots is not None else 0,
        "last_list": context.last_list,
        "pending_question": ({"kind": pending.kind, "choice_kind": pending.choice_kind, "about": list(pending.about)}
                             if pending is not None else None),
        "handoff_active": context.handoff is not None,
    }


def emergency_answer(message: str) -> dict[str, str] | None:
    """The fixed safety answer for a caller whose conversation could not even be opened: it never depends on storage."""
    alert = check_message(message)
    if alert is None:
        return None
    language = language_of_alert(message)
    return {"reply": safety_reply(alert, language), "language": language, "response_type": f"safety_{alert.kind}"}


async def safety_turn(*, alert, payload: GlobalChatRequest, request: TurnRequest, x_tenant_id: str | None) -> GlobalChatResponse:
    """
    An emergency or a self-harm message: a fixed answer (no model, no search, no booking step), and whatever booking step was
    open is stopped so a later "yes" confirms nothing. The answer never depends on the stores being healthy.
    """
    if x_tenant_id is not None:
        raise TurnRefused(status_code=400, detail="Global chat does not accept X-Tenant-ID.")
    language = language_of_alert(payload.message)
    reply = safety_reply(alert, language)
    logger.warning("global_safety_alert kind=%s rule=%s", alert.kind, alert.rule)
    request.state.global_channel_result = {"language": language, "stage": None, "response_type": f"safety_{alert.kind}"}
    store = getattr(request.app.state, "medmind_global_state_store", None)
    context, version = None, 0
    if store is not None:
        try:
            context, version = await store.get_global_context(session_id=payload.session_id)
        except PermissionError as exc:
            raise TurnRefused(status_code=404, detail="Global session not found.") from exc
        except Exception as exc:  # noqa: BLE001 - the safety answer is given anyway
            logger.warning("global_safety_state_skipped reason=%s", type(exc).__name__)

    handed_over = context is not None and context.handoff is not None
    if context is not None:
        try:
            updated = context.model_copy(deep=True)
            updated.pending_question = None
            updated.pending_offer = None
            updated.manage = None
            updated.conversation_language = language
            if handed_over and not await stop_handed_over_booking(request, updated.handoff):
                updated.handoff = None
            await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
        except Exception as exc:  # noqa: BLE001
            logger.warning("global_safety_state_skipped reason=%s", type(exc).__name__)

    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None and not handed_over:          # a handed-over booking's messages are never kept here
        try:
            await memory.add_user_message(session_id=payload.session_id, content=payload.message)
            await memory.add_assistant_message(session_id=payload.session_id, content=reply)
        except Exception as exc:  # noqa: BLE001
            logger.warning("global_safety_memory_skipped reason=%s", type(exc).__name__)

    return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=[],
                              pending_filters=[])


async def with_session_state(*, request: TurnRequest, payload: GlobalChatRequest, response: GlobalChatResponse) -> GlobalChatResponse:
    """P1-E (test only): this session's state after the turn, read from this session's own store entry (see session_state_of)."""
    store = getattr(request.app.state, "medmind_global_state_store", None)
    if store is None:
        return response
    try:
        context, _ = await store.get_global_context(session_id=payload.session_id)
        return response.model_copy(update={"session_state": session_state_of(context)})
    except Exception as exc:  # noqa: BLE001 - evidence only: the reply is final
        logger.warning("global_session_state_skipped reason=%s", type(exc).__name__)
        return response


async def finish_chat_turn(*, payload: GlobalChatRequest, service, request: TurnRequest, x_tenant_id, history) -> GlobalChatResponse:
    """The chat turn and the steps after it, exactly as they were in global_chat (moved here unchanged so that ONE handler there covers
    every 503 they raise)."""
    response = await global_chat_turn(
        payload,
        service,
        request,
        x_tenant_id,
    )

    response = await verbalize_chat_response(
        request=request,
        service=service,
        payload=payload,
        response=response,
        history=history,
    )

    # Stage 3E: the doctor, service and branch just chosen are confirmed first, in the server's words, before that day's search
    note = getattr(request.state, "global_choice_note", None)
    if note:
        response = await prefix_reply(request=request, payload=payload, response=response, text=note)

    # Stage 3C: a provider chosen in this turn is confirmed first, in the server's words, whatever reply follows (C-1: above the
    # doctor, service and branch chosen with it in the same turn, so the reply reads in order: the place, the doctor, the times)
    picked = getattr(request.state, "global_provider_picked", None)
    if picked is not None:
        response = await confirm_provider_pick(request=request, payload=payload, response=response, entry=picked)
    elif getattr(request.state, "global_provider_left", False):
        response = await confirm_provider_pick(request=request, payload=payload, response=response, entry=None)

    # Stage 3F: the numbered times this reply showed (the server's list, model on or off)
    listed = getattr(request.state, "global_slots_shown", None)
    if listed is not None:
        from medmind.engine.discovery.choice.slots import slots_payload

        kept_lines = [line for line in response.reply.split("\n")
                      if line.strip() not in ("المواعيد لسه ما اتأكدتش.", "Appointment times haven't been confirmed yet.")]
        response = response.model_copy(update={"slot_choices": slots_payload(listed), "selected_slot": None, "reply": "\n".join(kept_lines)})

    # C-2: the server's choice step (its list and ids unchanged) worded by the reply model around the list; any failure keeps it
    response = await frame_choice_step(request=request, service=service, payload=payload, response=response, history=history)

    # p103: the server's own question, already asked in one of the last two replies, said in equivalent words
    if response.reply_source == "template":
        from medmind.engine.discovery.replies.natural_text import vary_repeated_question
        from medmind.engine.discovery.replies.generator import recent_questions

        varied = vary_repeated_question(response.reply, recent_questions(history))
        if varied != response.reply:
            memory = getattr(request.app.state, "medmind_global_memory", None)
            if memory is not None:
                try:
                    await memory.replace_last_assistant_message(session_id=payload.session_id, expected=response.reply, content=varied)
                except Exception:
                    logger.exception("global_conversation_history_replace_failed")
            response = response.model_copy(update={"reply": varied})

    response = await remember_displayed_providers(
        request=request,
        payload=payload,
        response=response,
    )

    if getattr(request.state, "global_operation_note", None):   # why the step ended ("that time was just taken"), above the new times
        response = await prefix_reply(request=request, payload=payload, response=response, text=request.state.global_operation_note)
    if getattr(request.state, "global_open_step", None) is not None:
        if getattr(request.state, "global_explained", False):           # a medical explanation is read alone; the step stays open
            await explained_beside_a_step(request.app.state.medmind_global_state_store, payload.session_id)
            return response.model_copy(update={"handoff": {"active": True, "stage": request.state.global_open_step[0]}})
        return with_step(response, request.state.global_open_step)      # the step's question is the open one, not one of this answer

    from medmind.engine.discovery.replies.natural_text import one_title

    if one_title(response.reply) != response.reply:
        response = response.model_copy(update={"reply": one_title(response.reply)})

    # P1-A: the question this final reply asked, recorded in ONE place (the next message is read as its answer)
    await record_pending_question(request=request, payload=payload, response=response)
    return response


async def record_pending_question(*, request: TurnRequest, payload: GlobalChatRequest, response: GlobalChatResponse) -> None:
    """
    P1-A. Store in this session the question the turn's FINAL reply asked (medmind.engine.discovery.session.answers.pending_kind_of: from the
    server's own state of the turn, never from the reply's wording), or clear it when the reply asked nothing tracked. A
    compare-and-set on the version just read: a concurrent turn of the same session records its own. Never raises (the reply is
    final); ids and kinds only.
    """
    store = getattr(request.app.state, "medmind_global_state_store", None)
    if store is None or getattr(request.state, "global_keep_pending", False):      # an answer beside an open question: that question still waits
        return
    from medmind.engine.discovery.session.answers import pending_kind_of
    from medmind.engine.discovery.session.context import PendingQuestion

    try:
        context, version = await store.get_global_context(session_id=payload.session_id)
        if context is None:
            return
        which = False
        subject = getattr(context, "subject", None)
        if subject is not None and getattr(subject, "awaiting_choice", False):
            from medmind.engine.discovery.search.info import WHICH_HEADS

            which = response.reply.startswith(WHICH_HEADS)
        said = response.model_dump(mode="json")
        waiting = getattr(request.state, "global_waiting_for", None)              # a laboratory's other days (turn.common.lab_other_days)
        if waiting is not None:
            said["pending_filters"] = [waiting]
        fields = pending_kind_of(said, context,
                                 booking_asked=bool(getattr(request.state, "global_booking_asked", False)), which_place=which)
        pending = PendingQuestion(**fields) if fields else None
        if pending == context.pending_question:
            return
        context.pending_question = pending
        await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
        logger.info("global_pending_question kind=%s", pending.kind if pending else "none")
    except RuntimeError:
        logger.warning("global_pending_question_skipped reason=concurrent")
    except Exception as exc:  # noqa: BLE001 - the reply is final; the question is only not recorded
        logger.warning("global_pending_question_skipped reason=%s", type(exc).__name__)


async def global_chat_turn(
    payload: GlobalChatRequest,
    service: LazyGlobalDiscoveryService,
    request: TurnRequest,
    x_tenant_id: str | None = None,         # the X-Tenant-ID header, read by the router
) -> GlobalChatResponse:
    """One Global chat turn, as the stages of the shared pipeline (Folder 07C-2): prepare -> read_by_code -> understand -> route ->
    context -> act -> respond (``GLOBAL_TURN_STAGES``). The first stage that answers decides the turn."""
    work = GlobalTurnWork(payload=payload, service=service, request=request, x_tenant_id=x_tenant_id)
    response = await run_stages(Turn("global", payload.session_id, payload.message, work=work), GLOBAL_TURN_STAGES)
    request.state.global_open_step = getattr(work, "open_step", None)
    return response


# ======================================================================================================================
# Folder 07C-2: the Global turn as stages of the shared pipeline (medmind.engine.pipeline). Each stage below is one section of
# the former global_chat_turn, with its code UNCHANGED; the lines marked 07C-2 only load from / keep in the turn's work object
# the values one stage hands to the next (a value an earlier stage did not set stays unset, exactly as before).
# ======================================================================================================================


async def _stage_prepare(turn: Turn) -> GlobalChatResponse | None:
    """1. Session validation: no tenant header, the Global session and its stored context."""
    w: GlobalTurnWork = turn.work  # 07C-2
    if "payload" in w.__dict__: payload = w.payload  # 07C-2
    if "request" in w.__dict__: request = w.request  # 07C-2
    if "x_tenant_id" in w.__dict__: x_tenant_id = w.x_tenant_id  # 07C-2

    # The rate limit already ran in global_chat, which calls this function.

    started = time.perf_counter()

    # What this turn did besides searching (filters cleared, a new search started, conditions carried over); the reply writer reads it.
    turn_notes: dict[str, Any] = {}
    request.state.global_turn = turn_notes

    # ========================================================
    # 1. SESSION VALIDATION
    # ========================================================

    if x_tenant_id is not None:
        raise TurnRefused(
            status_code=400,
            detail="Global chat does not accept X-Tenant-ID.",
        )

    store = getattr(
        request.app.state,
        "medmind_global_state_store",
        None,
    )

    if store is None:
        raise TurnRefused(
            status_code=503,
            detail="Global session service unavailable.",
        )

    try:
        stored_context, version = (
            await store.get_global_context(
                session_id=payload.session_id,
            )
        )

    except PermissionError as exc:
        raise TurnRefused(
            status_code=404,
            detail="Global session not found.",
        ) from exc
    line = line_of(request)                     # one provider's own line: that place is chosen from the first message on
    if line is not None:
        stored_context = pinned(stored_context, line, session_id=payload.session_id)
    w.keep(locals(), 'started', 'store', 'stored_context', 'turn_notes', 'version')  # 07C-2
    return None


async def _stage_read_by_code(turn: Turn) -> GlobalChatResponse | None:
    """What code reads without a model: the booking that continues with the chosen provider (3G), cancel / reschedule (D1), the answer to the last question (P1-C), choices from the list just shown (3C, 3D, 3E, 3F), place questions (p50), the trusted slot selection and the visit purpose fast paths."""
    w: GlobalTurnWork = turn.work  # 07C-2
    if "payload" in w.__dict__: payload = w.payload  # 07C-2
    if "request" in w.__dict__: request = w.request  # 07C-2
    if "service" in w.__dict__: service = w.service  # 07C-2
    if "store" in w.__dict__: store = w.store  # 07C-2
    if "stored_context" in w.__dict__: stored_context = w.stored_context  # 07C-2
    if "version" in w.__dict__: version = w.version  # 07C-2
    # ========================================================
    # STAGE 3G: THE BOOKING CONTINUES WITH THE CHOSEN PROVIDER
    # ========================================================
    # After a redeemed handoff ticket every message goes to that provider's booking agent (same conversation for the patient);
    # a plain yes to "نكمل الحجز؟" right after a picked time hands the verified choice over (ids only, single use).

    if stored_context is not None and stored_context.handoff is not None:
        going_on = await operation_turn(payload=payload, request=request, context=stored_context, version=version, store=store, service=service)
        if not isinstance(going_on, After):
            return going_on
        stored_context, version = going_on.context, going_on.version
        w.read_plan, w.open_step = going_on.plan, going_on.step
        w.keep(locals(), "stored_context", "version")
        if going_on.step is not None and (question := asked(payload.message, stored_context, last_assistant_reply(request))) is not None:
            answered = await information_turn(question, payload=payload, request=request, stored=stored_context, version=version, store=store, service=service,
                                              beside_step=True)
            if isinstance(answered, GlobalChatResponse):
                return answered
        if going_on.step is not None and going_on.plan is None:
            said_in = conversation_language(payload.message, stored_context.conversation_language)
            return await line_answer(payload=payload, request=request, context=stored_context, version=version, store=store, language=said_in,
                                     reply="المعلومة دي مش متاحة عندي دلوقتي." if said_in == "ar" else "I do not have that information here right now.")
        if going_on.plan is not None:                       # already read, beside the open step: no list or question of before it applies
            return _already_read(w)

    # ========================================================
    # D1: CANCEL OR RESCHEDULE AN APPOINTMENT THE PATIENT ALREADY HAS
    # ========================================================
    # Decided in code (medmind.engine.discovery.handoff.manage); the verification, the choice, the confirmation and the write are the booking engine's.

    intent = global_manage.manage_intent(payload.message) or global_manage.view_intent(payload.message)
    if intent is not None and not global_manage.of_a_booking(intent, payload.message, stored_context):
        intent = None                       # "الغي الميعاد" right after picking a time is about that choice, not an old booking
    if intent is not None or getattr(stored_context, "manage", None) is not None:
        answered, stored_context, version = await manage_turn(
            intent=intent, payload=payload, request=request, context=stored_context, version=version, store=store, service=service,
        )
        if answered is not None:
            return answered

    # ========================================================
    # A QUESTION ABOUT THE CATALOG: a doctor, a fee, a price, a duration, the preparation, what a specialty is
    # ========================================================
    # Answered beside whatever is going on (turn/information.py); an open search keeps everything it has, its question too.
    going_on_with = None
    if getattr(w, "read_plan", None) is None and (question := asked(payload.message, stored_context, last_assistant_reply(request))) is not None:
        answered = await information_turn(question, payload=payload, request=request, stored=stored_context, version=version, store=store, service=service)
        if isinstance(answered, GlobalChatResponse):
            return answered
        going_on_with = answered                            # the patient took the offer: that doctor's times

    # ========================================================
    # P1-C: THE ANSWER TO THE QUESTION THE LAST REPLY ASKED
    # ========================================================
    # One reader for every recorded question (times, the booking question, doctor / service / branch lists, places); only "not an
    # answer" goes on to the older readers below and then the planner, exactly as before.
    reader_choice = reader_place = day_plan = None
    if going_on_with is not None:
        day_plan = going_on_with
    elif stored_context is not None and stored_context.criteria.booking_type in ("doctor", "lab") and any_time_wanted(stored_context, payload.message):
        day_plan = _doctor_search(stored_context, clear_filters=["time_constraint"])
        logger.info("global_value_answer field=any_time")
    elif stored_context is not None and stored_context.criteria.booking_type in ("doctor", "lab") and search_again_wanted(stored_context, payload.message):
        day_plan = _doctor_search(stored_context)
        logger.info("global_value_answer field=search_again")
    elif (wanted := only_a_kind(payload.message, stored_context)) is not None and line_of(request) is None:
        return await kind_turn(wanted, payload=payload, request=request, stored=stored_context, version=version, store=store, service=service,
                               language=conversation_language(payload.message, getattr(stored_context, "conversation_language", None)))
    elif stored_context is not None:
        answered = await pending_answer_turn(payload=payload, request=request, context=stored_context, version=version, store=store, service=service)
        if answered is not None and isinstance(answered.response, SearchAgain):
            stored_context, version, day_plan = answered.response.context, answered.response.version, _doctor_search()
        elif answered is not None and answered.response is not None:
            return answered.response
        elif answered is not None:
            reader_choice, reader_place = answered.choice, answered.place
            if answered.other_day:                          # none of the days offered: which day, then
                return await _which_day(payload, request, stored_context, version, store)
            elif answered.doctor is not None:               # a doctor of the list: his place is known with him
                day_plan = picked_doctor(request, answered.doctor, conversation_language(payload.message, stored_context.conversation_language))
            elif answered.time_text is not None:
                day_plan = _doctor_search(stored_context, time_text=answered.time_text)
            elif answered.service_name is not None and stored_context.criteria.booking_type == "lab":
                day_plan = GlobalDiscoveryPlan(action="search", booking_type="lab", org_types=["diagnostic_lab"], lab_tests=[answered.service_name])
            elif answered.service_name is not None:
                day_plan = GlobalDiscoveryPlan(action="search", booking_type="doctor", org_types=["clinic", "hospital", "medical_center"],
                                               service_query=answered.service_name, consultation_mode="in_person")
            elif answered.day is not None:                  # that day is read now; hours that had nothing on the asked day are not asked of it again
                same_day = answered.day.day == stored_context.criteria.target_date
                day_plan = _doctor_search(stored_context, date_text=answered.day.day.isoformat(), clear_filters=["time_constraint"] if same_day else [])
        elif wants_more(payload.message) and stored_context.last_list in ("providers", "doctors"):
            said_in = conversation_language(payload.message, stored_context.conversation_language)
            if stored_context.last_list == "doctors" and stored_context.displayed_doctors is not None:
                return await more_doctors_turn(payload=payload, request=request, context=stored_context, version=version, store=store, language=said_in)
            shown = stored_context.displayed_providers
            if shown is not None and not shown.not_shown:
                return await line_answer(payload=payload, request=request, context=stored_context, version=version, store=store, reply=nothing_more(said_in),
                                         language=said_in)
            if shown is not None:
                stored_context = stored_context.model_copy(deep=True)
                stored_context.shown_before = tuple(dict.fromkeys((*stored_context.shown_before, *(e.provider_id for e in shown.entries))))[-60:]
                request.state.global_more = True
                logger.info("global_more_of_the_list shown=%d", len(stored_context.shown_before))
                day_plan = _doctor_search(stored_context) if stored_context.criteria.booking_type != "discovery" else GlobalDiscoveryPlan(
                    action="search", org_types=list(stored_context.criteria.org_types) or ["clinic", "hospital", "medical_center", "diagnostic_lab"], search_scope="refine")
        elif _booking_wanted_while_off(stored_context, payload.message):
            return await booking_off_turn(payload=payload, request=request, context=stored_context, version=version, store=store, again=True)
    else:
        from medmind.engine.discovery.session.answers import is_list_reference

        if is_list_reference(payload.message):
            return await no_list_turn(payload=payload, request=request)

    if stored_context is not None and day_plan is None and handoff_is_offered(stored_context, last_assistant_reply(request)):
        from medmind.engine.discovery.replies.receptionist import offer_answer as _offer_answer

        if _offer_answer(payload.message) == "accept":
            started = await handoff_start_turn(payload=payload, request=request, context=stored_context, version=version, store=store, service=service)
            if not isinstance(started, SearchAgain):
                return started
            stored_context, version, day_plan = started.context, started.version, _doctor_search()

    # ========================================================
    # STAGE 3C: A CHOICE FROM THE LIST THE PATIENT WAS SHOWN
    # ========================================================
    # Deterministic: a message that is ONLY a choice ("2", "رقم ٢", "التانية", "el tany", "الأخير", a whole official name) is resolved
    # against THIS session's stored list, before anything else reads it (a bare "2" right after a numbered list is that list's 2).

    from medmind.engine.discovery.choice.identity import choose_displayed_provider, reference_is_in_message
    from medmind.engine.discovery.choice.providers import choices_payload, selection_payload

    quick_plan = day_plan or (any_place_plan(payload.message, stored_context) if stored_context is not None else None)    # Folder 21 Gate 1
    line = line_of(request)
    if line is not None and quick_plan is not None and day_plan is None:              # "أي مكان", "مكان تاني" on one provider's line
        said_in = conversation_language(payload.message, stored_context.conversation_language)
        return await line_answer(payload=payload, request=request, context=stored_context, version=version, store=store,
                                 reply=only_here_text(line, said_in), language=said_in)

    # Stage 3D final: the answer to the offer of the last reply ("آه" / "ماشي" / "Go ahead" runs that search, "لا" / "خليك في نفس
    # المستشفى" keeps the place). An offer lives for one turn only: every save of this turn drops it, whatever the message says.
    from medmind.engine.discovery.choice.identity import ProviderPick
    from medmind.engine.discovery.replies.receptionist import offer_answer, offer_is_current

    offer = None
    dropped_offer = stored_context is not None and stored_context.pending_offer is not None
    if dropped_offer:
        if offer_is_current(stored_context, last_assistant_reply(request)):
            offer = stored_context.pending_offer
        stored_context.pending_offer = None

    if offer is not None:
        answer = offer_answer(payload.message)
        logger.info("global_offer_answer kind=%s answer=%s", offer.kind, answer or "other")
        if answer == "reject":
            return await offer_declined_turn(offer=offer, payload=payload, request=request, context=stored_context, version=version,
                                             store=store)
        if answer == "accept":
            answered = await provider_pick_turn(
                pick=ProviderPick("left"), payload=payload, request=request, stored_context=stored_context, version=version,
                store=store, service=service, elsewhere_only=offer.kind == "service_elsewhere",
            )
            if answered is not None:
                return answered
            quick_plan = GlobalDiscoveryPlan(action="search", org_types=["clinic", "hospital", "medical_center"])

    if dropped_offer and quick_plan is None:
        # the offer was not answered (or no longer applies): it is dropped now, whatever this turn does next
        try:
            version = await store.save_global_context(session_id=payload.session_id, context=stored_context, expected_version=version)
        except RuntimeError as exc:
            raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc

    # p50: the answer to "which place?" (the last reply) answers the pending information question; it chooses nothing
    from medmind.engine.discovery.search.info import answer_to_which

    which = (
        answer_to_which(payload.message, stored_context, last_assistant_reply(request))
        if stored_context is not None and quick_plan is None else None
    )
    if which is not None:
        return await provider_info_turn(ask=which[0], payload=payload, request=request, stored_context=stored_context, version=version,
                                        store=store, service=service, places=which[1],
                                        adapter=(GlobalTurnAdapter(memory=request.app.state.medmind_global_memory)
                                                 if getattr(request.app.state, "medmind_global_memory", None) is not None else None))

    # Stage 3F: "التاني", "رقم ٢", "الساعة 10" right after the numbered times of the finished choice is THAT time (stored in the
    # session; nothing is booked or held); "ميعاد تاني" shows the times again
    from medmind.engine.discovery.choice.slots import choose_displayed_slot

    if stored_context is not None and quick_plan is None:
        slot_pick = choose_displayed_slot(payload.message, stored_context)
        if slot_pick is not None:
            picked = await slot_pick_turn(pick=slot_pick, payload=payload, request=request, context=stored_context, version=version, store=store,
                                          service=service)
            if not isinstance(picked, SearchAgain):
                return picked
            stored_context, version, quick_plan = picked.context, picked.version, _doctor_search()

    if stored_context is not None and quick_plan is None and stored_context.last_list == "slots":
        changed = with_another_service(stored_context, payload.message)                # "متابعة", "لا، كشف": another service of the same doctor
        if changed is not None:
            try:
                version = await store.save_global_context(session_id=payload.session_id, context=changed, expected_version=version)
            except RuntimeError as exc:
                raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
            stored_context, quick_plan = changed, _doctor_search()

    # Stage 3E: "التاني", "رقم ٢", "د. أحمد", "فرع المعادي" right after a numbered doctor / service / branch list inside the chosen
    # provider is THAT entry (the list the patient read last decides); "دكتور تاني" / "فرع تاني" / "خدمة تانية" shows that list again
    from medmind.engine.discovery.choice.providers import change_request, choose_displayed_choice

    if stored_context is not None and quick_plan is None:
        choice = reader_choice or choose_displayed_choice(payload.message, stored_context, last_assistant_reply(request))
        if choice is None:
            choice = change_request(payload.message, stored_context)
        if choice is not None:
            answered, stored_context, version = await provider_choice_turn(
                pick=choice, payload=payload, request=request, context=stored_context, version=version, store=store, service=service,
            )
            if answered is not None:
                return answered
            quick_plan = _doctor_search()                   # that day's times, read now, with this pick

    # Stage 3D: "التاني" right after a numbered list of several services of the chosen place is that service, not another place
    from medmind.engine.discovery.replies.services import choose_displayed_service

    service_pick = (
        choose_displayed_service(payload.message, stored_context)
        if stored_context is not None and quick_plan is None and getattr(stored_context, "last_list", None) != "choices"
        else None
    )
    if service_pick is not None:
        return await service_pick_turn(pick=service_pick, payload=payload, request=request, context=stored_context, version=version,
                                       store=store, service=service)

    if stored_context is not None and quick_plan is None:
        pick = reader_place or choose_displayed_provider(payload.message, stored_context)
        if said_by_name(pick, payload.message):
            w.place_only = True                             # Folder 21 Gate 1: a place's name is looked up in the whole catalog
        elif pick.kind == "stale" and stored_context.criteria.booking_type in ("doctor", "lab"):
            quick_plan = _doctor_search(stored_context)     # a number of an older list: today's list is read and shown, nothing is asked about it
            logger.info("global_old_list_refreshed")
        elif pick.kind != "none":
            answered = await provider_pick_turn(
                pick=pick, payload=payload, request=request, stored_context=stored_context, version=version, store=store,
                service=service,
            )
            if answered is not None:
                return answered
            quick_plan = GlobalDiscoveryPlan(action="search", org_types=["clinic", "hospital", "medical_center"],
                                             **as_it_was_shown(pick, stored_context))

    # ========================================================
    # STAGE 3D: A QUESTION ABOUT THE CHOSEN PROVIDER'S SERVICES
    # ========================================================
    # Deterministic: "عندهم صورة دم؟", "فيه تحليل سكر؟", "وريني التحاليل اللي عندهم", "Do they offer CBC?" while a provider is chosen
    # is answered from the provider-scoped catalog search, the provider kept. Doctors, days, bookings, prices: the planner reads them.

    from medmind.engine.discovery.replies.services import chosen_is_current, planned_service_terms, service_question

    if quick_plan is None and stored_context is not None and chosen_is_current(stored_context):
        question = service_question(payload.message)
        if question is not None:
            logger.info("global_provider_service_question kind=%s", question.kind)
            return await provider_service_turn(
                terms=(question.term,) if question.kind == "specific" else (), list_all=question.kind == "list", payload=payload,
                request=request, context=stored_context, version=version, store=store, service=service, price=question.price,
            )

    # A time alone after a list of places ("الساعة 10", "الصبح 9"): the same search, at that time. No time is taken before a doctor is.
    if quick_plan is None and stored_context is not None and stored_context.criteria.booking_type == "doctor" \
            and stored_context.last_list == "providers" and stored_context.offered_options and extract_offered_time_reply(payload.message) is not None:
        quick_plan = GlobalDiscoveryPlan(action="search", booking_type="doctor", org_types=["clinic", "hospital", "medical_center"], time_text=payload.message)

    memory = getattr(
        request.app.state,
        "medmind_global_memory",
        None,
    )

    adapter = (
        GlobalTurnAdapter(memory=memory)
        if memory is not None
        else None
    )
    w.keep(locals(), 'adapter', 'answered', 'arabic', 'choices_payload', 'choose_displayed_provider', 'chosen_is_current', 'clock', 'language', 'pick', 'planned_service_terms', 'question', 'quick_plan', 'reference_is_in_message', 'reply', 'selection_payload', 'stored_context', 'version')  # 07C-2
    return None


def _doctor_search(context: GlobalDiscoveryContext | None = None, **said: Any) -> GlobalDiscoveryPlan:
    lab = context is not None and context.criteria.booking_type == "lab"
    return GlobalDiscoveryPlan(action="search", booking_type="lab" if lab else "doctor",
                               org_types=["diagnostic_lab"] if lab else ["clinic", "hospital", "medical_center"], **said)


async def _saved(store: Any, payload: GlobalChatRequest, context: GlobalDiscoveryContext, version: int) -> int:
    try:
        return await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc


async def _which_day(payload: GlobalChatRequest, request: TurnRequest, context: GlobalDiscoveryContext, version: int, store: Any) -> GlobalChatResponse:
    """The day asked for does not suit, or had nothing: another day is asked, with everything else of the search kept."""
    updated = context.model_copy(deep=True)
    language = updated.conversation_language = conversation_language(payload.message, context.conversation_language)
    updated.update_criteria(target_date=None)
    updated.last_list = None
    logger.info("global_another_day_asked")
    answer = await line_answer(payload=payload, request=request, context=updated, version=version, store=store, language=language,
                               reply="أنهي يوم يناسب حضرتك؟" if language == "ar" else "Which day suits you?")
    return answer.model_copy(update={"applied_filters": [], "pending_filters": ["target_date"]})


def nothing_asked_yet(request: TurnRequest, message: str, language: str, *, searching: bool = False) -> str:
    """A greeting, "عايز احجز" or "شكرا": the server's own short words, with one question at most; thanks are answered, never followed by one.
    ``searching``: a search is open, so the reply model, which knows it, words the answer."""
    if said_thanks(message) or (only_opening(message) and not searching):
        request.state.global_reply_fixed = True
    return opening(message, language, first=last_assistant_reply(request) is None)


def _booking_wanted_while_off(context: GlobalDiscoveryContext, message: str) -> bool:
    """A yes ("أيوه", "احجز") after the patient was told that booking from the chat is off, with the picked time still chosen."""
    from medmind.engine.discovery.choice.slots import slots_are_current
    from medmind.engine.discovery.session.answers import read_booking_answer

    if context.selected_option_id is None or not slots_are_current(context) or handoff_bridge().handoff_booking_enabled():
        return False
    said = read_booking_answer(message)
    return said is not None and said.kind == "yes"


def _already_read(w: GlobalTurnWork) -> None:
    """The message was read together with an open step: the readers of lists and questions shown before that step are passed over, and
    the later stages find what those readers would have left them (nothing was picked)."""
    from medmind.engine.discovery.choice.identity import choose_displayed_provider, reference_is_in_message
    from medmind.engine.discovery.choice.providers import choices_payload, selection_payload
    from medmind.engine.discovery.replies.services import chosen_is_current, planned_service_terms

    memory = getattr(w.request.app.state, "medmind_global_memory", None)
    w.adapter = GlobalTurnAdapter(memory=memory) if memory is not None else None
    w.quick_plan = w.pick = w.answered = None
    w.choose_displayed_provider, w.reference_is_in_message, w.planned_service_terms = choose_displayed_provider, reference_is_in_message, planned_service_terms
    w.choices_payload, w.selection_payload, w.chosen_is_current = choices_payload, selection_payload, chosen_is_current


async def _stage_understand(turn: Turn) -> GlobalChatResponse | None:
    """2. The planner (Qwen primary, GPT fallback, through the shared model gateway) and what it read: p33, p38b, p50 information questions, a place named in a longer message (2a), a service question (2a'), the remembered search (2b)."""
    w: GlobalTurnWork = turn.work  # 07C-2
    if "adapter" in w.__dict__: adapter = w.adapter  # 07C-2
    if "answered" in w.__dict__: answered = w.answered  # 07C-2
    if "choose_displayed_provider" in w.__dict__: choose_displayed_provider = w.choose_displayed_provider  # 07C-2
    if "payload" in w.__dict__: payload = w.payload  # 07C-2
    if "pick" in w.__dict__: pick = w.pick  # 07C-2
    if "planned_service_terms" in w.__dict__: planned_service_terms = w.planned_service_terms  # 07C-2
    if "quick_plan" in w.__dict__: quick_plan = w.quick_plan  # 07C-2
    if "reference_is_in_message" in w.__dict__: reference_is_in_message = w.reference_is_in_message  # 07C-2
    if "request" in w.__dict__: request = w.request  # 07C-2
    if "service" in w.__dict__: service = w.service  # 07C-2
    if "started" in w.__dict__: started = w.started  # 07C-2
    if "store" in w.__dict__: store = w.store  # 07C-2
    if "stored_context" in w.__dict__: stored_context = w.stored_context  # 07C-2
    if "turn_notes" in w.__dict__: turn_notes = w.turn_notes  # 07C-2
    if "version" in w.__dict__: version = w.version  # 07C-2
    # ========================================================
    # 2. QWEN UNDERSTANDING — ONE CALL
    # ========================================================

    planner_started = time.perf_counter()

    # "أيوه" to "نشوف يوم تاني؟": the day is asked
    if quick_plan is None and stored_context is not None and another_day_wanted(stored_context, payload.message):
        return await _which_day(payload, request, stored_context, version, store)

    # "أيوه" to "نشوف المناطق التانية؟": that condition is dropped
    if quick_plan is None and stored_context is not None and (field := widening_accepted(stored_context, payload.message)) is not None:
        quick_plan = _doctor_search(stored_context, clear_filters=[field]) if stored_context.criteria.booking_type != "discovery" else GlobalDiscoveryPlan(
            action="search", org_types=list(stored_context.criteria.org_types) or ["clinic", "hospital", "medical_center", "diagnostic_lab"], search_scope="refine",
            clear_filters=[field])
        logger.info("global_widening_accepted field=%s", field)

    # "بكرة" or "أونلاين" alone, right after that question: read by code, no model is asked
    if quick_plan is None and stored_context is not None:
        answer_values = read_value_answer(stored_context, payload.message, today=cairo_today())
        if answer_values:
            quick_plan = GlobalDiscoveryPlan(
                action="search",
                org_types=(["diagnostic_lab"] if stored_context.criteria.booking_type == "lab"
                           else ["clinic", "hospital", "medical_center"]),
                **answer_values,
            )
            logger.info("global_value_answer field=%s", ",".join(answer_values))

    try:
        if quick_plan is not None:
            # Stage 3C: the choice was resolved by the server; nothing else in the message needs the model
            plan = quick_plan

        elif getattr(w, "read_plan", None) is not None:
            plan = w.read_plan                                  # read together with the open step (operation_turn)
        elif getattr(w, "place_only", False):
            plan = place_only_plan(payload.message)

        elif stored_context is not None:

            if adapter is None:
                raise TurnRefused(
                    status_code=503,
                    detail="Global conversation memory unavailable.",
                )

            turn_context = await adapter.prepare_turn(
                trusted_session_id=payload.session_id,
                context=stored_context,
                message=payload.message,
            )

            plan = await service.planner.plan(
                payload.message,
                context=turn_context,
            )

        else:
            plan = await service.planner.plan(
                payload.message,
            )

    except TurnRefused:
        raise

    except Exception as exc:
        # p37: categories only (never the message, the plan or provider text); nothing was saved or searched for this turn
        cause = exc.__cause__ if exc.__cause__ is not None else exc
        logger.error(
            "global_ai_planning_failed error_type=%s primary_reason=%s fallback_reason=%s planner_ms=%.1f",
            type(exc).__name__, getattr(cause, "primary_reason", "-"), getattr(cause, "fallback_reason", "-"),
            (time.perf_counter() - planner_started) * 1000,
        )

        # Folder 08 (WP1): a message that is only a request for laboratory tests the public catalog confirms is read by code;
        # anything else (or a catalog that cannot be read) still gets the outage answer
        from medmind.engine.discovery.planning.lab_tests import plan_without_model

        outage_language = conversation_language(payload.message, getattr(stored_context, "conversation_language", None))
        plan = await plan_without_model(payload.message, service=service, language=outage_language)
        if plan is None:
            raise PlanningUnavailable(outage_language) from exc

    planner_ms = (
        time.perf_counter() - planner_started
    ) * 1000

    # p33: what the planner returned, as field names and fixed values only (never the patient's words)
    logger.info(
        "global_plan_fields action=%s booking_type=%s org_types=%s consultation_mode=%s date=%s time=%s sector=%s scope=%s "
        "specialty=%s doctor_name=%s",
        getattr(plan, "action", None), getattr(plan, "booking_type", None), ",".join(getattr(plan, "org_types", None) or ()),
        getattr(plan, "consultation_mode", None), getattr(plan, "date_text", None) is not None,
        getattr(plan, "time_text", None) is not None, getattr(plan, "sector_type", None), getattr(plan, "search_scope", None),
        bool(getattr(plan, "specialty", None)), bool(getattr(plan, "doctor_name", None)),
    )

    # D1: a paraphrase the patterns do not know ("I can't make it on Thursday"), read by the planner
    if quick_plan is None and getattr(plan, "manage", None) and not choice_in_progress(stored_context):
        answered, stored_context, version = await manage_turn(
            intent=global_manage.Intent(plan.manage, True), payload=payload, request=request, context=stored_context,
            version=version, store=store, service=service,
        )
        if answered is not None:
            return answered

    # Folder 21 Gate 1: a title is not part of a name, "مستشفى ..." is no doctor and "دكتور ..." no place, whatever field the model used
    if quick_plan is None:
        plan = clean_names(plan, payload.message, stored_context)
        if getattr(w, "read_plan", None) is None and (question := from_plan(plan, payload.message)) is not None:       # a question only the model recognized
            answered = await information_turn(question, payload=payload, request=request, stored=stored_context, version=version, store=store, service=service)
            if isinstance(answered, GlobalChatResponse):
                return answered
        plan, chose = with_the_one_asked_about(plan, payload.message, stored_context, request)
        if chose:                                                                                                      # "احجزلي معاه": the doctor just asked about
            quick_plan = plan

    # a medical service ("رسم قلب", an X-ray) is what the catalog says it is, whatever field the model used; and "مين دكاترة الجلدية؟" is a
    # list of doctors, not a question about a place
    if quick_plan is None and hasattr(plan, "model_copy") and line_of(request) is None:
        from medmind.engine.discovery.planning.procedures import Unbookable, WhichOne, read_service_request

        said_in = conversation_language(payload.message, getattr(stored_context, "conversation_language", None))
        read = await read_service_request(plan, payload.message, service=service, context=stored_context, language=said_in)
        if isinstance(read, (Unbookable, WhichOne)):
            return await service_answer_turn(read, payload=payload, request=request, stored=stored_context, version=version, store=store, service=service,
                                             language=said_in)
        plan = read
        if asks_for_doctors(plan, payload.message):
            listed = await doctors_list_turn(plan=plan, payload=payload, request=request, stored=stored_context, version=version, store=store, service=service,
                                             language=said_in)
            if listed is not None:
                return listed

    # Folder 08 (WP1, GA14): laboratory tests the patient names are recognized from the public catalog, not only from the model's
    # reading; a test already in the booking is not dropped by a doctor plan that names no doctor target
    request.state.global_which_test = False
    if quick_plan is None and hasattr(plan, "model_copy"):
        from medmind.engine.discovery.planning.lab_tests import keep_lab_booking, read_lab_request

        from medmind.engine.discovery.planning.lab_tests import only_a_kind

        stored_criteria = getattr(stored_context, "criteria", None)
        plan = keep_lab_booking(plan, stored_criteria)
        request.state.global_which_test = only_a_kind(plan, payload.message)
        plan = await read_lab_request(
            plan, payload.message, stored_criteria=stored_criteria, service=service,
            language=conversation_language(payload.message, getattr(stored_context, "conversation_language", None)),
        )

    # p33b: a search that names a specialty or a doctor is a doctor booking (the planner's own rule), even when the planner left
    # booking_type empty (live: "I need a dermatologist" became a list of every clinic and hospital, said to have dermatologists).
    if (
        hasattr(plan, "model_copy")
        and getattr(plan, "action", None) == "search"
        and getattr(plan, "booking_type", "unset") is None
        and (getattr(plan, "specialty", None) or getattr(plan, "doctor_name", None))
    ):
        plan = plan.model_copy(update={"booking_type": "doctor"})
        logger.info("global_plan_booking_type_from_specialty")

    line = line_of(request)
    if line is not None and quick_plan is None:                  # the plan at this provider; another place is not searched from here
        plan, elsewhere = on_line(plan, line, payload.message)
        if elsewhere:
            said_in = conversation_language(payload.message, stored_context.conversation_language)
            return await line_answer(payload=payload, request=request, context=stored_context, version=version, store=store,
                                     reply=only_here_text(line, said_in), language=said_in)

    # p38b (scenario L): a provider the patient chose stays chosen through follow-up doctor, service and lab searches. The planner's
    # "new search" is honored only when the message clearly asks for another provider or everywhere (asks_for_another_provider);
    # otherwise this turn is read as a continuation of the search inside the chosen provider.
    from medmind.engine.discovery.choice.identity import asks_for_another_provider

    chosen_before = getattr(stored_context, "selected_provider", None) if stored_context is not None else None
    if (
        hasattr(plan, "model_copy")
        and getattr(plan, "search_scope", None) == "new"
        and chosen_before is not None
        and chosen_before.provider_id == getattr(stored_context.criteria, "provider_id", None)
    ):
        why = asks_for_another_provider(payload.message, plan, chosen_before, stored_context.criteria)
        if why is None:
            update = {"search_scope": None}
            kind = plan.booking_type or (stored_context.criteria.booking_type if stored_context.criteria.booking_type in ("doctor", "lab")
                                         else ("doctor" if (plan.specialty or plan.doctor_name) else None))
            says_something = any(getattr(plan, f, None) for f in (
                "specialty", "doctor_name", "service_query", "lab_tests", "date_text", "time_text", "consultation_mode"))
            if plan.action == "clarify" and says_something and kind in ("doctor", "lab") and not plan.org_types:
                # the planner made the search a question only because it took it for a new search with nothing to inherit
                # (repair_plan_data); it continues inside the chosen provider with the types of that booking
                update.update(action="search", booking_type=kind,
                              org_types=["clinic", "hospital", "medical_center"] if kind == "doctor" else ["diagnostic_lab"])
            plan = plan.model_copy(update=update)
            logger.info("global_scope_new_ignored reason=provider_chosen")
        else:
            logger.info("global_scope_new_kept reason=%s", why)

    # ========================================================
    # p50: AN INFORMATION QUESTION ABOUT PLACES OF THE CONVERSATION
    # ========================================================
    # "موجودين فين؟", "ايه التخصصات اللي في مستشفى النور؟", "فيها تخصصات إيه؟", "طيب والدكاترة؟": answered from the public catalog;
    # nothing is chosen, searched for a booking or changed in the booking conditions (only the subject of the conversation is kept).

    from medmind.engine.discovery.search.info import UNPUBLISHED, information_question
    from medmind.engine.discovery.planning.intent import adjust_search_plan

    # Stabilization increment 2: "all hospitals", "in MedMind", "which hospitals exist" are NEW provider searches (no inherited place)
    if quick_plan is None:
        plan, search_reset = adjust_search_plan(plan, payload.message)
        if search_reset:
            logger.info("global_search_reset reason=%s scope=%s types=%d", search_reset, getattr(plan, "search_scope", None),
                        len(getattr(plan, "org_types", None) or []))

    # Stabilization increment 3: "مواعيد" = appointment times (not opening hours) inside a booking; an availability question about
    # the ONE place being talked about stays at that place (the existing Stage 3C choice scopes the search; nothing is booked)
    if quick_plan is None:
        from medmind.engine.discovery.session.focus import (
            as_availability_plan, asks_times, availability_for_focus, explicit_hours, times_question, unclear_times_text,
        )

        hours_asked = getattr(plan, "info_topic", None) == "working_hours"
        if (hours_asked or (plan.action == "clarify" and getattr(plan, "info_topic", None) is None and asks_times(payload.message))) \
                and not explicit_hours(payload.message):
            kind = times_question(plan, payload.message, stored_context)
            if kind == "availability":
                plan = as_availability_plan(plan, stored_context)
                logger.info("global_times_intent kind=availability")
            elif kind == "unclear" and hours_asked:
                logger.info("global_times_intent kind=unclear")
                return await times_unclear_turn(payload=payload, request=request, stored_context=stored_context, version=version,
                                                store=store, adapter=adapter, text_for=unclear_times_text)
        focused = availability_for_focus(plan, payload.message, stored_context)
        if focused is not None:
            entry, plan = focused
            request.state.global_provider_picked = entry
            request.state.global_pick_language = conversation_language(
                choice_language_text(payload.message, request, stored_context), getattr(stored_context, "conversation_language", None),
            )
            logger.info("global_provider_selected kind=focus")

    info_ask = information_question(plan, payload.message, stored_context) if quick_plan is None and not request.state.global_which_test else None
    if info_ask is not None and line is not None and info_ask.topic in UNPUBLISHED:      # hours, prices ...: what this provider published
        said_in = conversation_language(payload.message, stored_context.conversation_language)
        known = await published(line, payload.message, said_in)
        if known is not None:
            return await line_answer(payload=payload, request=request, context=stored_context, version=version, store=store, reply=known, language=said_in)
    if info_ask is not None:
        return await provider_info_turn(ask=info_ask, payload=payload, request=request, stored_context=stored_context,
                                        version=version, store=store, adapter=adapter, service=service)

    # ========================================================
    # 2a. STAGE 3C: A PLACE OF THE LIST NAMED INSIDE A LONGER MESSAGE
    # ========================================================
    # ("عايز دكتور جلدية في التاني"): the planner only QUOTES the patient's words; they must be in the message, and the server
    # resolves them against this session's list. An explicitly new search is not a choice.

    reference = getattr(plan, "provider_reference", None)
    look_up_name = quick_plan is None and hasattr(plan, "model_copy")       # Folder 21 Gate 1
    if (
        quick_plan is None
        and reference
        and stored_context is not None
        and getattr(plan, "search_scope", None) != "new"
    ):
        if not reference_is_in_message(reference, payload.message):
            logger.warning("global_provider_reference_not_in_message")
        else:
            pick = choose_displayed_provider(reference, stored_context, from_planner=True)
            # p38c: categories only, never the words
            logger.info("global_provider_reference kind=%s provider_chosen=%s words=%d", pick.kind,
                        getattr(stored_context, "selected_provider", None) is not None, len(str(reference).split()))
            look_up_name = look_up_name and (pick.kind == "none" or said_by_name(pick, reference))
            if (pick.kind not in ("none", "selected") and not said_by_name(pick, reference)) or (
                pick.kind == "selected"
                and plan.booking_type is None
                and stored_context.criteria.booking_type in ("discovery", "lab")
            ):
                return await provider_pick_turn(
                    pick=pick, payload=payload, request=request, stored_context=stored_context, version=version, store=store,
                    service=service,
                )
            if pick.kind == "selected":
                request.state.global_provider_picked = pick.entry
                request.state.global_pick_language = conversation_language(
                    choice_language_text(payload.message, request, stored_context),
                    getattr(stored_context, "conversation_language", None),
                )
                logger.info("global_provider_selected kind=reference")
                # Folder 21 Gate 1: a choice the reply confirms is also saved: the message goes on as that search, never as a question
                if plan.action == "clarify" and stored_context.criteria.booking_type == "doctor":
                    plan = plan.model_copy(update={"action": "search", "booking_type": "doctor",
                                                   "org_types": ["clinic", "hospital", "medical_center"]})

    # Folder 21 Gate 1: a place the patient names, shown before or not, is found in the public catalog
    if look_up_name:
        answered, plan = await named_place_turn(plan=plan, payload=payload, request=request, stored_context=stored_context,
                                                version=version, store=store, service=service)
        if answered is not None:
            return answered

    # ========================================================
    # 2a'. STAGE 3D: A SERVICE QUESTION THE FAST PATH DID NOT RECOGNIZE
    # ========================================================
    # A plan that only names a service or tests while a provider is chosen asks about THAT provider (a new search, another place, a
    # doctor or a day is not this).

    planned_terms = planned_service_terms(plan, stored_context) if quick_plan is None else None
    if planned_terms:
        logger.info("global_provider_service_question kind=planned terms=%d", len(planned_terms))
        return await provider_service_turn(
            terms=planned_terms, list_all=False, payload=payload, request=request, context=stored_context, version=version,
            store=store, service=service,
        )

    # ========================================================
    # 2b. PROVIDER SEARCH THAT IS REMEMBERED
    # ========================================================

    # "Government hospitals in Giza", then "and private ones", then
    # "any location": one search that the follow-ups refine.

    if (
        adapter is not None
        and plan.action == "search"
        and plan.booking_type is None
        and (
            stored_context is None
            or stored_context.criteria.booking_type == "discovery"
            # a provider search the patient starts in the middle of a doctor or lab search
            or getattr(plan, "search_scope", None) == "new"
        )
    ):
        return await provider_discovery_turn(
            request=request,
            payload=payload,
            plan=plan,
            stored_context=stored_context,
            version=version,
            store=store,
            adapter=adapter,
            service=service,
            planner_ms=planner_ms,
            started=started,
            notes=turn_notes,
        )
    w.keep(locals(), 'plan', 'planner_ms', 'stored_context', 'version')  # 07C-2
    return None


async def _stage_route(turn: Turn) -> GlobalChatResponse | None:
    """3. General discovery or a clarification: a search waiting for the day or the visit mode, greetings, discovery."""
    w: GlobalTurnWork = turn.work  # 07C-2
    if "adapter" in w.__dict__: adapter = w.adapter  # 07C-2
    if "payload" in w.__dict__: payload = w.payload  # 07C-2
    if "plan" in w.__dict__: plan = w.plan  # 07C-2
    if "question" in w.__dict__: question = w.question  # 07C-2
    if "request" in w.__dict__: request = w.request  # 07C-2
    if "service" in w.__dict__: service = w.service  # 07C-2
    if "stored_context" in w.__dict__: stored_context = w.stored_context  # 07C-2
    # ========================================================
    # 3. GENERAL DISCOVERY / CLARIFICATION
    # ========================================================

    # Preserve the existing behavior for general
    # hospital/lab discovery and greetings.

    # A search waiting for the day or the visit mode got something else (a place's name, "ok"): the same question again, with
    # what was already said kept. A refusal or "stop" is left to the ordinary reply.
    from medmind.engine.discovery.replies.receptionist import offer_answer as _answer_to_question

    if (
        plan.action == "clarify"
        and stored_context is not None
        and getattr(plan, "search_scope", None) != "new"           # the patient starting over is not held to the old question
        and _answer_to_question(payload.message) != "reject"
        and not global_manage.is_stop(payload.message)
    ):
        said_in = stored_context.conversation_language or conversation_language(payload.message, None)
        still_open = question_still_open(stored_context, today=cairo_today(), language=said_in)
        if still_open is not None:
            question, field = still_open
            request.state.global_reply_fixed = True
            logger.info("global_pending_question_repeated field=%s", field)
            return GlobalChatResponse(
                session_id=payload.session_id, action="clarify", reply=question, providers=[], applied_filters=[],
                pending_filters=[field],
            )

    if (
        plan.action == "clarify"
        or (
            stored_context is None
            and plan.booking_type is None
        )
    ):

        line = line_of(request)
        if line is not None:                    # nothing to search yet on one provider's line: what it published, or what is needed to book
            said_in = conversation_language(payload.message, stored_context.conversation_language)
            known = await published(line, payload.message, said_in) if len(payload.message.split()) > 2 else None
            return await line_answer(payload=payload, request=request, context=stored_context, version=w.version, store=w.store,
                                     reply=known or opening_text(line, said_in, payload.message, first=last_assistant_reply(request) is None), language=said_in)

        try:
            result = await service.search_plan(plan)

        except Exception as exc:
            logger.exception("global_ai_discovery_failed")

            raise TurnRefused(
                status_code=503,
                detail="Global discovery unavailable.",
            ) from exc

        return GlobalChatResponse(
            session_id=payload.session_id,
            action=result.plan.action,
            reply=nothing_asked_yet(request, payload.message,
                                    conversation_language(payload.message, getattr(stored_context, "conversation_language", None)),
                                    searching=stored_context is not None and stored_context.criteria.booking_type in ("doctor", "lab")),
            providers=result.providers,
            applied_filters=list(result.applied_filters),
            pending_filters=list(result.pending_filters),
        )

    if adapter is None:
        raise TurnRefused(
            status_code=503,
            detail="Global conversation memory unavailable.",
        )
    w.keep(locals(), 'field', 'result', 'said_in')  # 07C-2
    return None


_WHEN_QUESTIONS = {
    ("target_date",): ("أنهي يوم بالظبط؟ مثلًا: بكرة، أو الخميس، أو 5/1.",
                       "Which day exactly? For example: tomorrow, Thursday or 5/1."),
    ("time_of_day",): ("الساعة كام تقريبًا؟ مثلًا: 9 الصبح، أو بعد 4 العصر.",
                       "About what time? For example: 9 AM, or after 4 PM."),
}
_WHEN_BOTH = ("أنهي يوم والساعة كام تقريبًا؟ مثلًا: بكرة بعد 4 العصر.",
              "Which day, and about what time? For example: tomorrow after 4 PM.")


def unread_when_question(unread: list[str], language: str) -> str:
    """Folder 21 Gate 1: the question about only the day, only the time, or both."""
    arabic, english = _WHEN_QUESTIONS.get(tuple(unread), _WHEN_BOTH)
    return arabic if language == "ar" else english


async def _stage_context(turn: Turn) -> GlobalChatResponse | None:
    """4.-8. The booking context: initialized or reused, the planner's updates applied, the day and time resolved, the search readiness policy, the context saved."""
    w: GlobalTurnWork = turn.work  # 07C-2
    if "adapter" in w.__dict__: adapter = w.adapter  # 07C-2
    if "arabic" in w.__dict__: arabic = w.arabic  # 07C-2
    if "language" in w.__dict__: language = w.language  # 07C-2
    if "payload" in w.__dict__: payload = w.payload  # 07C-2
    if "plan" in w.__dict__: plan = w.plan  # 07C-2
    if "request" in w.__dict__: request = w.request  # 07C-2
    if "said_in" in w.__dict__: said_in = w.said_in  # 07C-2
    if "store" in w.__dict__: store = w.store  # 07C-2
    if "stored_context" in w.__dict__: stored_context = w.stored_context  # 07C-2
    if "turn_notes" in w.__dict__: turn_notes = w.turn_notes  # 07C-2
    if "version" in w.__dict__: version = w.version  # 07C-2
    if "service" in w.__dict__: service = w.service  # 07C-2
    # ========================================================
    # 4. INITIALIZE OR REUSE BOOKING CONTEXT
    # ========================================================

    booking_type = (
        plan.booking_type
        or (
            stored_context.criteria.booking_type
            if stored_context is not None
            else None
        )
    )

    if booking_type is None:
        raise TurnRefused(
            status_code=422,
            detail="Booking type could not be determined.",
        )

    # An explicit booking-type change starts
    # new criteria and invalidates old selections.

    if (
        stored_context is None
        or stored_context.criteria.booking_type
        != booking_type
    ):

        # A place and a sector chosen in a provider search still
        # apply when the patient moves on to a doctor or a lab.
        carried = (
            {
                name: getattr(stored_context.criteria, name)
                for name in ("location", "sector_type")
                if getattr(stored_context.criteria, name)
            }
            if (
                stored_context is not None
                and stored_context.criteria.booking_type
                == "discovery"
                and getattr(plan, "search_scope", None) != "new"
            )
            else {}
        )

        # Folder 07B-2: the kinds of place a provider search was restricted to ("hospitals") still apply to the doctor search
        if (
            booking_type == "doctor"
            and stored_context is not None
            and stored_context.criteria.booking_type == "discovery"
            and getattr(plan, "search_scope", None) != "new"
            and carried_doctor_types(stored_context.criteria)
        ):
            carried = {**carried, "org_types": carried_doctor_types(stored_context.criteria)}

        turn_notes["carried"] = sorted(carried)

        context = GlobalDiscoveryContext(
            session_id=payload.session_id,
            criteria=GlobalSearchCriteria(
                booking_type=booking_type,
                **carried,
            ),
            # Stage 3B: the providers the patient is looking at stay known ("a dermatologist at the second one") until a search
            # turn replaces them; a new search the patient starts explicitly does not keep them.
            displayed_providers=(
                stored_context.displayed_providers
                if stored_context is not None
                and getattr(plan, "search_scope", None) != "new"
                else None
            ),
            known_doctors=getattr(stored_context, "known_doctors", ()),          # Folder 21 Gate 1
            booked=getattr(stored_context, "booked", ()),                        # what this conversation booked belongs to no search
        )

        # Stage 3C: a provider chosen before (from a provider list) keeps scoping the search when it is that kind of place
        kept = getattr(stored_context, "selected_provider", None) if stored_context is not None else None
        if (
            kept is not None
            and getattr(plan, "search_scope", None) != "new"
            and (
                (booking_type == "doctor" and kept.org_type in ("clinic", "hospital", "medical_center"))
                or (booking_type == "lab" and kept.org_type == "diagnostic_lab")
            )
        ):
            context.criteria = context.criteria.model_copy(update={"provider_id": kept.provider_id})
            context.selected_provider = kept
            # Stage 3E: the service the patient picked there stays the patient's choice in the doctor or lab search
            chosen = getattr(stored_context, "chosen_service", None)
            if chosen is not None and chosen.provider_id == kept.provider_id:
                context.chosen_service = chosen

    else:
        context = stored_context

        # Stage 3B: a different search the patient starts explicitly no longer refers to the providers shown before (committed with
        # the new criteria at step 8, as the criteria themselves are).
        if getattr(plan, "search_scope", None) == "new" and context.displayed_providers is not None:
            context = context.model_copy(update={"displayed_providers": None})

        # Stage 3C: an explicitly new search also leaves the provider chosen before
        if getattr(plan, "search_scope", None) == "new" and (context.selected_provider is not None or context.criteria.provider_id):
            context = context.model_copy(update={
                "selected_provider": None,
                "criteria": context.criteria.model_copy(update={"provider_id": None}),
                "displayed_services": None,         # Stage 3D
                "service_terms": (),
                "provider_selection": None,         # Stage 3E
                "displayed_choices": None,
                "chosen_service": None,
                "last_list": None,
            })

    if leaves_the_only_place(plan, context) and getattr(request.state, "global_provider_picked", None) is None:
        context = context.model_copy(deep=True)
        context.update_criteria(provider_id=None)
        context.selected_provider, context.only_place = None, False
        context.displayed_services, context.service_terms = None, ()
        reset_provider_choice(context)
        logger.info("global_only_place_released")

    # ========================================================
    # 5. APPLY STRUCTURED QWEN UPDATES
    # ========================================================

    # Folder 21 Gate 1: the ONE doctor this message names, when he is known; and the earlier conditions this message replaces
    # (another doctor, specialty or place, a new search): dropped first, so what the message itself says is set after them
    named = await named_doctor(plan, context, service, conversation_language(
        payload.message, getattr(stored_context, "conversation_language", None))) if booking_type == "doctor" else None
    changes = stale_filters(plan, context.criteria, message=payload.message, known=context.known_doctors, doctor=named,
                            other_place=getattr(request.state, "global_place_named", None))
    if changes:
        logger.info("global_stale_filters_dropped fields=%s", ",".join(sorted(changes)))

    for field_name in (
        "specialty",
        "service_query",
        "doctor_name",
        "location",
        "sector_type",
        "consultation_mode",
    ):
        value = getattr(plan, field_name, None)

        if value is not None:
            changes[field_name] = value

    if getattr(request.state, "global_doctor_picked", None) is not None:
        named = request.state.global_doctor_picked
        changes["service_query"] = None
    if getattr(request.state, "global_which_test", False):                  # "تحليل دم": which one is asked; the tests of before are not it
        changes["lab_tests"] = ()
    if named is not None:
        changes.update(named)

    # Filters the patient asked to remove ("any location"): an explicit
    # None clears the stored value; nothing else is touched.
    for field_name, cleared in clearing_changes(plan).items():
        changes.setdefault(field_name, cleared)

    # Folder 07B-2: the kinds of place a doctor search is restricted to ("hospitals only"), set only when the message names them, and
    # cleared only when the patient lifts it; a message that says nothing about it keeps the restriction already stored.
    if booking_type == "doctor":
        restriction = doctor_type_restriction(plan, payload.message)
        if restriction is not None and (restriction != tuple(context.criteria.org_types) or "org_types" in changes):
            changes["org_types"] = restriction
            logger.info("global_doctor_place_types types=%s", ",".join(restriction) or "all")

    # p33: the visit mode the patient stated in words ("بكرة في العيادة", "tomorrow, in person") is kept when the planner returned
    # none (live: it was asked again). The planner's own value wins; nothing is assumed when the message does not say it.
    if (
        booking_type == "doctor"
        and changes.get("consultation_mode") is None
        and (context.criteria.consultation_mode is None or "consultation_mode" in changes)
    ):
        stated_mode = explicit_consultation_mode(payload.message)
        if stated_mode is not None:
            changes["consultation_mode"] = stated_mode
            logger.info("global_consultation_mode_from_message mode=%s", stated_mode)

    # p44 (scenario L): the day the patient stated in words ("بكرة في العيادة") is kept when the planner returned none and none is
    # stored (live: inside the chosen hospital the doctor lookup ran without it, so "أي مكان" asked the day again). Doctor searches
    # only; the planner's own day always wins; a negated day or two days decide nothing.
    stated_day = None
    if (
        booking_type == "doctor"
        and plan.date_text is None
        and (context.criteria.target_date is None or "target_date" in changes)
    ):
        stated_day = explicit_day_text(payload.message)
        if stated_day is not None:
            logger.info("global_date_from_message")

    if plan.lab_tests:
        changes["lab_tests"] = tuple(
            plan.lab_tests
        )

    # Stage 3C: the provider chosen in this turn scopes the search; specialty, day, visit mode, sector, place and language stay
    picked_now = getattr(request.state, "global_provider_picked", None)
    if picked_now is not None:
        if context.criteria.provider_id != picked_now.provider_id:
            context = context.model_copy(deep=True)
            context.update_criteria(provider_id=picked_now.provider_id)
        if context.selected_provider is None or context.selected_provider.provider_id != picked_now.provider_id:
            context.displayed_services, context.service_terms = None, ()      # Stage 3D: another place, other services
            reset_provider_choice(context)                                      # Stage 3E: and other doctors and branches
        context.selected_provider, context.only_place = picked_now, False
    elif getattr(request.state, "global_provider_left", False) and (
        context.selected_provider is not None or context.criteria.provider_id is not None
    ):
        context = context.model_copy(deep=True)
        # p103: «مكان تاني» keeps the place just left out of the next lists (and says so); «أي مكان» brings every place back
        from medmind.engine.discovery.replies.doctor import display_name
        from medmind.engine.discovery.choice.identity import leave_means_another

        left_id = context.criteria.provider_id or (context.selected_provider.provider_id if context.selected_provider else None)
        if leave_means_another(payload.message) and left_id is not None:
            context.left_providers = tuple(dict.fromkeys((*context.left_providers, left_id)))[-5:]
            if context.selected_provider is not None:
                said_in = getattr(request.state, "global_pick_language", None) or context.conversation_language or "ar"
                request.state.global_provider_left_name = display_name(context.selected_provider.model_dump(mode="json"), said_in)
        else:
            context.left_providers = ()
        context.update_criteria(provider_id=None)
        context.selected_provider = None
        context.displayed_services, context.service_terms = None, ()          # Stage 3D
        reset_provider_choice(context)                                          # Stage 3E

    line = line_of(request)
    if line is not None:                                       # whatever this message left or started over, the place stays
        context = pinned(context, line, session_id=payload.session_id)

    # "Only that day" (p26): what the patient said about other days; a new day said without it starts with other days allowed.
    if plan.date_only is not None:
        changes["date_only"] = plan.date_only
    elif plan.date_text is not None:
        changes["date_only"] = False

    if changes:
        context = adapter.apply_update(
            context=context,
            patch=GlobalSearchPatch(**changes),
        )

    # ========================================================
    # 6. DATE AND TIME RESOLUTION
    # ========================================================

    today = cairo_today()

    # Folder 21 Gate 1: a day or a time that cannot be read is asked about alone. The rest of the message (specialty, doctor, place,
    # the other of the two) is kept, and the old day or time is not used in place of the one that was not understood.
    unread: list[str] = []

    if plan.date_text is not None or stated_day is not None:
        try:
            context = adapter.apply_date_text(
                context=context,
                date_text=plan.date_text if plan.date_text is not None else stated_day,
                today=today,
            )
        except ValueError:
            unread.append("target_date")
            context = adapter.apply_update(context=context, patch=GlobalSearchPatch(target_date=None))

    if plan.time_text is not None:
        try:
            context = adapter.apply_time_text(
                context=context,
                time_text=plan.time_text,
            )
        except ValueError:
            unread.append("time_of_day")
            context = adapter.apply_update(context=context, patch=GlobalSearchPatch(time_constraint=None, not_before=None))

    # ========================================================
    # 7. SEARCH READINESS POLICY
    # ========================================================

    # Stage 3C: a choice from the list ("el tany", a place's own name) keeps the conversation's language
    language_message = getattr(request.state, "global_language_text", None)
    language = conversation_language(
        payload.message if language_message is None else language_message,
        getattr(stored_context, "conversation_language", None),
    )
    context.conversation_language = language

    decision = evaluate_search_readiness(
        context.criteria,
        today=today,
        language=language,
    )

    if decision.missing_field == "time_clarification" and not unread and hasattr(service, "one_reading"):
        try:                                                 # the schedules answer it when only the morning or only the evening has that hour
            settled = await service.one_reading(plan, context.criteria, selection=context.provider_selection)
        except TurnRefused:
            raise
        except Exception as exc:  # noqa: BLE001 - then the patient is asked
            logger.warning("global_hour_not_settled error_type=%s", type(exc).__name__)
            settled = None
        if settled is not None:
            context.criteria = context.criteria.model_copy(update={"time_constraint": settled})
            decision = evaluate_search_readiness(context.criteria, today=today, language=language)
            logger.info("global_hour_settled by=schedule")
        elif context.criteria.booking_type == "doctor" and context.criteria.consultation_mode is None:
            decision = replace(decision, ready=True, missing_field=None, question=None)       # in person or online is asked first: with it the schedules can tell

    # ========================================================
    # 8. SAVE STRUCTURED CONTEXT
    # ========================================================

    try:
        saved_version = await store.save_global_context(
            session_id=payload.session_id,
            context=context,
            expected_version=version,
        )

    except RuntimeError as exc:
        raise TurnRefused(
            status_code=409,
            detail=(
                "Conversation was updated concurrently. "
                "Please retry your message."
            ),
        ) from exc
    if unread:
        reply = unread_when_question(unread, language)
        try:
            await adapter.remember_exchange(trusted_session_id=payload.session_id, context=context, user_message=payload.message,
                                            assistant_reply=reply)
        except Exception:
            logger.exception("global_conversation_history_write_failed")
        request.state.global_reply_fixed = True
        logger.info("global_when_not_read fields=%s", ",".join(unread))
        return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=[],
                                  pending_filters=["date_or_time", *unread])

    # Folder 21 Gate 1: the place named could not be chosen; the rest of the request is saved, and the place is asked about
    if getattr(request.state, "global_place_question", None) is not None:
        return await answer_place_question(payload=payload, request=request, context=context, version=saved_version, store=store,
                                           language=language)
    w.keep(locals(), 'cleared', 'context', 'decision', 'language', 'saved_version', 'value')  # 07C-2
    return None


async def _stage_act(turn: Turn) -> GlobalChatResponse | None:
    """9. Ask or discover: the question for what is missing, or the search (places, doctors, services, times) and its reply."""
    w: GlobalTurnWork = turn.work  # 07C-2
    if "chosen_is_current" in w.__dict__: chosen_is_current = w.chosen_is_current  # 07C-2
    if "cleared" in w.__dict__: cleared = w.cleared  # 07C-2
    if "clock" in w.__dict__: clock = w.clock  # 07C-2
    if "context" in w.__dict__: context = w.context  # 07C-2
    if "decision" in w.__dict__: decision = w.decision  # 07C-2
    if "field" in w.__dict__: field = w.field  # 07C-2
    if "language" in w.__dict__: language = w.language  # 07C-2
    if "payload" in w.__dict__: payload = w.payload  # 07C-2
    if "plan" in w.__dict__: plan = w.plan  # 07C-2
    if "reply" in w.__dict__: reply = w.reply  # 07C-2
    if "request" in w.__dict__: request = w.request  # 07C-2
    if "result" in w.__dict__: result = w.result  # 07C-2
    if "saved_version" in w.__dict__: saved_version = w.saved_version  # 07C-2
    if "selection_payload" in w.__dict__: selection_payload = w.selection_payload  # 07C-2
    if "service" in w.__dict__: service = w.service  # 07C-2
    if "store" in w.__dict__: store = w.store  # 07C-2
    if "turn_notes" in w.__dict__: turn_notes = w.turn_notes  # 07C-2
    if "value" in w.__dict__: value = w.value  # 07C-2
    # ========================================================
    # 9. ASK OR DISCOVER
    # ========================================================

    discovery_ms = 0.0
    offered = None
    doctors = []
    slots = []
    availability_status = "not_checked"
    availability_lookups: dict[str, Any] = {}
    relaxed_matches: dict[str, int] = {}
    provider_summaries: list[dict[str, Any]] = []
    stage_timings: dict[str, float] = {}

    mode_question = get_consultation_mode_question(
        context.criteria,
        language=language,
    )
    if mode_question is not None and decision.ready and context.criteria.soonest:
        # "أقرب ميعاد" without a visit type: both are looked up now. One of them only: that one; both: the two nearest times and one question
        found = await nearest_of_each_mode(service, plan, context, picked=context.provider_selection)
        if found is not None and len(found) == 1:
            context.update_criteria(consultation_mode=next(iter(found)), soonest=True, target_date=context.criteria.target_date)
            mode_question = None
            saved_version = await _saved(store, payload, context, saved_version)
        elif found:
            mode_question = both_modes_text(found, language)
        elif found is not None:
            context.update_criteria(consultation_mode="in_person", soonest=True, target_date=context.criteria.target_date)
            mode_question = None                                              # nothing in either: the search says so
            saved_version = await _saved(store, payload, context, saved_version)

    needs_clarification = (
        not decision.ready
        or mode_question is not None
    )

    # A doctor's booking inside the chosen clinic, hospital or medical center: the day and the visit mode are asked first (as everywhere),
    # then only what has a verified free time that day is offered (turn.in_place). ``picks``: what the patient chose there before.
    from medmind.engine.discovery.choice.providers import doctor_choice_applies, patients_picks, selection_is_current

    in_place = context.criteria.booking_type == "doctor" and doctor_choice_applies(context) and not needs_clarification
    picks = patients_picks(context.provider_selection) if in_place and selection_is_current(context) else None

    # Tells the reply writer whether a search was really run in this turn.
    turn_notes["search_ran"] = not needs_clarification
    if needs_clarification:
        request.state.global_reply_fixed = True                                # the question is the server's own: short, and the only one

    choice_reply = None
    if needs_clarification:

        action = "clarify"

        if not decision.ready:
            reply = decision.question or (
                "ممكن توضيح طلب الحجز؟"
                if language == "ar"
                else "Could you clarify your booking request?"
            )

            pending_filters = (
                [decision.missing_field]
                if decision.missing_field
                else []
            )
            if decision.missing_field == "lab_tests":            # a kind of test: real ones to choose from, not the same question again
                reply, listed_tests = await which_test(service=service, context=context, message=payload.message, language=language)
                if listed_tests:
                    pending_filters = ["service_name"]
                    saved_version = await _saved(store, payload, context, saved_version)

        else:
            reply = mode_question

            pending_filters = [
                "consultation_mode",
            ]

        providers = []
        applied_filters = []

        
        

        # No MCP call here.

    else:

        # Stage 3D: a lab search while a lab is chosen looks its tests up inside THAT lab (no list of every lab, no doctor step)
        if (
            context.criteria.booking_type == "lab"
            and chosen_is_current(context)
            and context.selected_provider.org_type == "diagnostic_lab"
            and (lab_terms := (
                # what this message asked for first, then the tests of the search
                ((plan.service_query.strip(),) if (plan.service_query or "").strip() else ())
                or tuple(str(t).strip() for t in plan.lab_tests if str(t).strip())[:3]
                or choice_service_terms(context.criteria, context.selected_provider)
            ))
        ):
            return await provider_service_turn(
                terms=lab_terms, list_all=False, payload=payload, request=request, context=context, version=saved_version,
                store=store, service=service, language=language,
            )

        discovery_started = time.perf_counter()

        from medmind.engine.discovery.search.service import StaleSelection

        try:
            try:
                result = await service.search_plan(plan, criteria=context.criteria, **({"selection": picks} if picks is not None else {}))
                request.state.global_soonest = context.criteria.soonest
                nearest = nearest_day(result) if context.criteria.soonest else None
                if nearest is not None:                        # "أقرب ميعاد": the first day that has a time is the day, read as any other
                    context.update_criteria(target_date=nearest)
                    result = await service.search_plan(plan, criteria=context.criteria, **({"selection": picks} if picks is not None else {}))
                    saved_version = await _saved(store, payload, context, saved_version)
            except StaleSelection:                             # the catalog no longer joins what was chosen: what is offered now is shown
                logger.warning("global_choice_stale_selection")
                context.provider_selection, picks = None, None
                result = await service.search_plan(plan, criteria=context.criteria)

        except TurnRefused:
            raise

        except Exception as exc:
            logger.exception("global_ai_discovery_failed")

            raise TurnRefused(
                status_code=503,
                detail="Global discovery unavailable.",
            ) from exc

        # Only one place has a time that day (every schedule was read): it is chosen, and its doctor, service or times are shown at once
        only = the_only_place(result, context) if line_of(request) is None and not getattr(request.state, "global_more", False) else None
        if only is not None and context.criteria.booking_type == "doctor":
            context.update_criteria(provider_id=only.provider_id)
            context.selected_provider, context.only_place = only, True
            in_place = True
            try:
                saved_version = await store.save_global_context(session_id=payload.session_id, context=context, expected_version=saved_version)
            except RuntimeError as exc:
                raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
            logger.info("global_provider_selected kind=only_one")
        elif only is not None:
            from medmind.engine.discovery.choice.identity import ProviderPick

            context.displayed_providers = None
            taken = await provider_pick_turn(pick=ProviderPick("selected", only, position=1, size=1), payload=payload, request=request, stored_context=context,
                                             version=saved_version, store=store, service=service, only_place=True)
            if taken is not None:
                logger.info("global_provider_selected kind=only_laboratory")
                return taken

        # p103: the places left with «مكان تاني» are kept out of this search's answer (every list, count and summary)
        if (context.left_providers or context.shown_before) and context.criteria.provider_id is None:
            result = without_left_places(result, (*context.left_providers, *context.shown_before))

        discovery_ms = (
            time.perf_counter() - discovery_started
        ) * 1000

        action = result.plan.action

        providers = result.providers
        applied_filters = list(result.applied_filters)
        doctors = list(result.doctors)
        slots = list(result.slots)
        pending_filters = list(result.pending_filters)
        availability_status = result.availability_status
        availability_lookups = dict(result.availability_lookups)
        relaxed_matches = dict(result.relaxed_matches)
        provider_summaries = list(result.provider_summaries)
        stage_timings = dict(result.timings)

        if context.criteria.booking_type == "doctor":

            # ========================================================
            # PERSIST PROVISIONAL BOOKING OPTIONS
            # ========================================================

            answered_in_place = in_place and result.matching_doctors > 0 and availability_status != "not_checked"
            if (slots or context.offered_options) and not answered_in_place:

                # Only trusted discovery output is accepted.
                # Never build booking options from LLM-generated IDs.

                try:
                    options = build_provisional_booking_options(
                        criteria=context.criteria,
                        doctors=doctors,
                        slots=slots,
                    )

                    context.replace_options(
                        options,
                        for_revision=context.revision,
                    )

                except (ValueError, KeyError, TypeError) as exc:
                    logger.exception(
                        "global_ai_booking_options_validation_failed"
                    )

                    raise TurnRefused(
                        status_code=503,
                        detail="Booking options could not be validated.",
                    ) from exc

                # The initial context was already saved before
                # discovery. This second CAS write persists
                # the options without overwriting a newer turn.

                try:
                    saved_version = await store.save_global_context(
                        session_id=payload.session_id,
                        context=context,
                        expected_version=saved_version,
                    )

                except RuntimeError as exc:
                    raise TurnRefused(
                        status_code=409,
                        detail=(
                            "Conversation changed while checking "
                            "availability. Please retry."
                        ),
                    ) from exc

            count = len(doctors)

            if answered_in_place:
                from medmind.engine.discovery.turn.named import remember_doctors

                context.known_doctors = remember_doctors(context.known_doctors, doctors or result.later_doctors)     # "جلدية يعني": his own specialty
                said = in_place_answer(result=result, context=context, picks=picks, language=language, only_here=line_of(request) is not None,
                                       ask=getattr(request.state, "global_another_wanted", None))
                reply, pending_filters, request.state.global_reply_fixed = said.reply, said.pending, True
                if said.choices:
                    choice_reply = reply
                if said.elsewhere:
                    offered = remember_offer(context, {"kind": "doctor_elsewhere", "question": reply.rsplit(". ", 1)[-1], "alternatives": []})
                request.state.global_slots_shown = said.slots
                waiting = next((w for w in ("another_day", "search_again") if w in said.pending), None)
                if waiting is not None:
                    request.state.global_waiting_for = waiting
                action, slots, shown_in_place = "clarify", [], said
                try:
                    saved_version = await store.save_global_context(session_id=payload.session_id, context=context,
                                                                    expected_version=saved_version)
                except RuntimeError as exc:
                    raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
                if said.picked is not None:                 # the hour chosen before is free here too: read again, and only the yes is asked
                    logger.info("global_time_kept")
                    kept = await slot_pick_turn(pick=SlotPick("selected", said.picked, said.picked.position, len(said.slots.entries)), payload=payload,
                                                request=request, context=context, version=saved_version, store=store, service=service)
                    if not isinstance(kept, SearchAgain):
                        request.state.global_slots_shown = None
                        return kept                         # else it was taken this very moment: the list, as it was read
                    context = kept.context
                    context.displayed_slots, context.last_list = said.slots, "slots"
                    saved_version = await _saved(store, payload, context, kept.version)

            elif not doctors and chosen_provider_name(context, language) and relaxed_matches.get("provider"):
                # Stage 3D final: nothing of that kind at the chosen place, the same search finds some elsewhere: the server names those
                # verified places and offers to check their appointments (no appointment is claimed; "آه" runs that search)
                from medmind.engine.discovery.replies.receptionist import doctor_elsewhere_reply, doctor_offer_question

                others = list(getattr(result, "alternative_places", None) or [])
                reply = doctor_elsewhere_reply(
                    language=language,
                    wanted=describe_doctors(language, specialty=context.criteria.specialty, doctor_name=context.criteria.doctor_name,
                                            service_query=context.criteria.service_query),
                    place=chosen_provider_name(context, language), others=others, count=relaxed_matches["provider"],
                )
                request.state.global_reply_fixed = True
                offered = remember_offer(context, {
                    "kind": "doctor_elsewhere", "question": doctor_offer_question(language),
                    "alternatives": [place["provider_id"] for place in others[:5]],
                })
                try:
                    saved_version = await store.save_global_context(
                        session_id=payload.session_id, context=context, expected_version=saved_version,
                    )
                except RuntimeError:
                    logger.warning("global_offer_skipped reason=concurrent")
                    offered = None
                logger.info("global_offer_made kind=doctor_elsewhere places=%d", len(others))

            elif not doctors and result.matching_doctors:
                # doctors match and none has a verified time that day: the nearest days, or that nothing could be checked (the server's words)
                reply = nobody_that_day(result, context.criteria, language)
                request.state.global_reply_fixed = True
                if not any(row["nearest"]["scope"] in ("requested_date", "later_date") for row in result.provider_summaries):
                    request.state.global_waiting_for = "another_day" if searched_days(result)[1] else "search_again"

            elif not doctors:
                offered_widening = widening(relaxed_matches)
                if offered_widening and offered_widening[0] != "provider":
                    request.state.global_waiting_for = "widen:" + offered_widening[0]
                request.state.global_reply_fixed = True

                # Say which conditions excluded every doctor, from
                # real searches with one condition removed.
                reply = no_results_reply(
                    language,
                    describe_doctors(
                        language,
                        specialty=context.criteria.specialty,
                        doctor_name=context.criteria.doctor_name,
                        service_query=context.criteria.service_query,
                        sector_type=context.criteria.sector_type,
                        location=context.criteria.location,
                        provider_name=chosen_provider_name(context, language),     # Stage 3C: say WHERE nothing was found
                        place_kinds=tuple(context.criteria.org_types),             # Folder 07B-2: the kind of place asked for
                    ),
                    relaxed_matches,
                )

            elif (
                # p26: verified places first (requested day, then later days, then the rest), not single slots
                provider_first := provider_first_reply(
                    language=language,
                    summaries=with_free_doctors(provider_summaries, doctors, language),
                    target_date=context.criteria.target_date,
                    doctors_incomplete="doctor_results_incomplete" in pending_filters,
                    availability_incomplete=availability_status in ("partial", "failed"),
                    conditions=said_conditions(context.criteria, language),
                )
            ) is not None:
                reply = provider_first
                request.state.global_reply_fixed = True        # who is free that day is the server's own list; only its framing may be reworded

            else:

                # the doctors are found; what is still needed before their times can be read is ASKED, not only mentioned
                missing = get_consultation_mode_question(context.criteria, language=language) \
                    or evaluate_search_readiness(context.criteria, today=cairo_today(), language=language).question
                if language == "ar":
                    reply = (
                        f"لقيت {count_ar(count, 'دكتور', 'دكتورين', 'دكاترة', 'دكتور')}. {missing or ''}"
                        if count
                        else "ملقيتش دكاترة مطابقة لطلبك حاليًا."
                    )

                else:
                    reply = (
                        f"I found {count} doctor{'s' if count != 1 else ''}. {missing or 'Their times are not confirmed yet.'}"
                        if count
                        else "No matching doctors were found."
                    )

        else:

            # Preserve existing unverified-filter handling
            # for provider/lab discovery.

            unverified = {
                "specialty": context.criteria.specialty,
                "doctor_name": context.criteria.doctor_name,
                "service_query": context.criteria.service_query,
                "lab_tests": context.criteria.lab_tests,
            }

            # The place and the sector are applied by the database, and
            # a service is applied when the search says so.
            for field, value in unverified.items():
                if (
                    value
                    and field not in pending_filters
                    and field not in applied_filters
                ):
                    pending_filters.append(field)

            if "availability" not in pending_filters:
                pending_filters.append("availability")

            reply = build_reply(
                payload.message,
                result.plan.action,
                len(providers),
                tuple(pending_filters),
                language=language,
            )

            # Stage 3D: the tests of a lab search are named (they are its service condition)
            lab_tests_said = (
                ("، " if language == "ar" else ", ").join(context.criteria.lab_tests)
                if context.criteria.booking_type == "lab" and context.criteria.lab_tests and not result.plan.service_query
                else None
            )
            applied_tests = lab_tests_said if "lab_tests" in applied_filters else None

            if result.matching_providers:                       # laboratories and a day: only the ones with a free time (search.labs)
                providers = providers or list(result.later_providers)
                reply = labs_that_day(result, day=context.criteria.target_date, tests=lab_tests_said or context.criteria.service_query, language=language,
                                      in_these_hours=context.criteria.time_constraint is not None, only_this_day=context.criteria.date_only)
                request.state.global_reply_fixed = True
                if not providers:
                    request.state.global_waiting_for = "another_day" if result.availability_status == "complete" else "search_again"

            elif not providers:
                reply = no_results_reply(
                    language,
                    describe_providers(
                        language,
                        org_types=result.plan.org_types,
                        sector_type=context.criteria.sector_type,
                        location=context.criteria.location,
                        service_query=result.plan.service_query or lab_tests_said,
                    ),
                    relaxed_matches,
                )

            elif context.criteria.booking_type == "lab":
                # p33: verified laboratories are a numbered list the patient can choose from (no doctor step); a service is named
                # only when the search applied it, and no appointment time is claimed (lab slots are not checked here).
                reply = providers_found_reply(
                    language,
                    providers,
                    describe_providers(
                        language,
                        org_types=("diagnostic_lab",),
                        sector_type=context.criteria.sector_type,
                        location=context.criteria.location,
                        service_query=(
                            context.criteria.service_query
                            if "service_query" in applied_filters
                            else applied_tests
                        ),
                    ),
                    incomplete="service_results_incomplete" in pending_filters,
                    closing=lab_list_closing(language),
                )
                # the test asked for was applied by the search (or none was asked): the numbered list says everything
                if applied_tests or "service_query" in applied_filters or not (context.criteria.lab_tests or context.criteria.service_query):
                    request.state.global_reply_fixed = True
            
    if context.criteria.booking_type == "doctor" and choice_reply is None and not getattr(request.state, "global_reply_fixed", False):
        reply = apply_availability_disclosure(
            reply=reply,
            availability_status=availability_status,
            has_slots=bool(slots),
            language=language,
        )

    # org_types only means something in a provider search.
    cleared = [
        name
        for name in clear_names(plan)
        if name != "org_types"
    ]

    turn_notes["cleared"] = cleared

    if getattr(request.state, "global_soonest", False):
        reply = as_the_nearest(reply, language)
    reply = cleared_note(language, cleared) + reply
    w.keep(locals(), 'action', 'applied_filters', 'availability_lookups', 'availability_status', 'choice_reply', 'discovery_ms', 'doctors', 'offered', 'pending_filters', 'provider_summaries', 'providers', 'relaxed_matches', 'reply', 'selection_payload', 'slots', 'stage_timings')  # 07C-2
    return None


async def _stage_respond(turn: Turn) -> GlobalChatResponse | None:
    """10.-11. The conversation history and the turn's timing; the response."""
    w: GlobalTurnWork = turn.work  # 07C-2
    if "action" in w.__dict__: action = w.action  # 07C-2
    if "adapter" in w.__dict__: adapter = w.adapter  # 07C-2
    if "applied_filters" in w.__dict__: applied_filters = w.applied_filters  # 07C-2
    if "availability_lookups" in w.__dict__: availability_lookups = w.availability_lookups  # 07C-2
    if "availability_status" in w.__dict__: availability_status = w.availability_status  # 07C-2
    if "choice_reply" in w.__dict__: choice_reply = w.choice_reply  # 07C-2
    if "choices_payload" in w.__dict__: choices_payload = w.choices_payload  # 07C-2
    if "context" in w.__dict__: context = w.context  # 07C-2
    if "decision" in w.__dict__: decision = w.decision  # 07C-2
    if "discovery_ms" in w.__dict__: discovery_ms = w.discovery_ms  # 07C-2
    if "doctors" in w.__dict__: doctors = w.doctors  # 07C-2
    if "offered" in w.__dict__: offered = w.offered  # 07C-2
    if "payload" in w.__dict__: payload = w.payload  # 07C-2
    if "pending_filters" in w.__dict__: pending_filters = w.pending_filters  # 07C-2
    if "planner_ms" in w.__dict__: planner_ms = w.planner_ms  # 07C-2
    if "provider_summaries" in w.__dict__: provider_summaries = w.provider_summaries  # 07C-2
    if "providers" in w.__dict__: providers = w.providers  # 07C-2
    if "relaxed_matches" in w.__dict__: relaxed_matches = w.relaxed_matches  # 07C-2
    request = w.request
    if "reply" in w.__dict__: reply = w.reply  # 07C-2
    if "selection_payload" in w.__dict__: selection_payload = w.selection_payload  # 07C-2
    if "slots" in w.__dict__: slots = w.slots  # 07C-2
    if "stage_timings" in w.__dict__: stage_timings = w.stage_timings  # 07C-2
    if "started" in w.__dict__: started = w.started  # 07C-2
    # ========================================================
    # 10. CONVERSATION HISTORY
    # ========================================================

    try:
        await adapter.remember_exchange(
            trusted_session_id=payload.session_id,
            context=context,
            user_message=payload.message,
            assistant_reply=reply,
        )

    except Exception:
        # Structured state has already been committed.
        # Do not pretend the entire turn was rolled back.
        logger.exception(
            "global_conversation_history_write_failed"
        )

    # ========================================================
    # 11. PERFORMANCE OBSERVABILITY
    # ========================================================

    total_ms = (
        time.perf_counter() - started
    ) * 1000

    logger.info(
        "global_ai_turn_timing "
        "planner_ms=%.2f "
        "discovery_ms=%.2f "
        "total_ms=%.2f "
        "search_ready=%s",
        planner_ms,
        discovery_ms,
        total_ms,
        decision.ready,
    )

    timings = {
        "planner_ms": round(planner_ms, 1),
        "discovery_ms": round(discovery_ms, 1),
        **stage_timings,
        "turn_ms": round(total_ms, 1),
    }
    if stage_timings:
        logger.info(
            "global_discovery_stage_timing %s",
            " ".join(f"{name}={value:.1f}" for name, value in timings.items()),
        )

    return GlobalChatResponse(
        session_id=payload.session_id,
        action=action,
        reply=reply,
        providers=providers,
        doctors=doctors,
        applied_filters=applied_filters,
        pending_filters=pending_filters,
        slots=slots,
        availability_status=availability_status,
        availability_lookups=availability_lookups,
        relaxed_matches=relaxed_matches,
        provider_summaries=provider_summaries,
        timings=timings,
        offer=offer_payload(offered),
        choices=choices_payload(context.displayed_choices) if choice_reply is not None else [],
        selection=selection_payload(getattr(context, "provider_selection", None)) if (choice_reply is not None or getattr(request.state, "global_slots_shown", None) is not None) else None,
    )



GLOBAL_TURN_STAGES = (("prepare", _stage_prepare), ("read_by_code", _stage_read_by_code), ("understand", _stage_understand), ("route", _stage_route), ("context", _stage_context), ("act", _stage_act), ("respond", _stage_respond))




@dataclass
class DegradedAnswer:
    """A turn that ends in a 503 the caller still gets a patient-safe reply with (the planner or the catalog was unavailable). The
    router sends it as JSON with that status, the detail, retryable and Retry-After, exactly as before Folder 07B-2."""

    detail: str
    reply: str
    headers: dict[str, str]
    tool_trace: list | None = None


# ======================================================================================================================
# Folder 07C-2: the Global entry of the shared pipeline. Safety (the shared stage), the recent history (prepare), then the chat turn
# (its own stages, above, on the same runner) and the steps after it; a 503 becomes a DegradedAnswer (``recover``).
# ======================================================================================================================


async def _global_safety_answer(turn: Turn, alert) -> GlobalChatResponse:
    work = turn.work
    return await safety_turn(alert=alert, payload=work.payload, request=work.request, x_tenant_id=work.x_tenant_id)


async def _stage_history(turn: Turn) -> None:
    work = turn.work
    work.history = await recent_history(
        getattr(
            work.request.app.state,
            "medmind_global_memory",
            None,
        ),
        work.payload.session_id,
    )

    # Stage 3D final: an offer is answered only right after the reply that made it (the last reply the patient read)
    work.request.state.global_history = work.history

    from medmind.core import tool_trace

    work.traced = tool_trace.start() if work.trace_tools else None
    return None


async def _stage_medical(turn: Turn) -> GlobalChatResponse | None:
    """The Medical Information Agent's own router, unchanged, except for what the catalog answers first: a specialty, or the preparation a place
    recorded. Without the catalog's answer those come back to it (turn/information.py)."""
    answered = await global_medical_stage(turn) if medical_first(turn.message) else None
    return await after_medical(turn.work, answered) if answered is not None else None


async def _stage_chat_turn(turn: Turn) -> GlobalChatResponse:
    """The chat turn (its stages run on the shared runner: ``GLOBAL_TURN_STAGES``) and the steps after it (``finish_chat_turn``)."""
    from medmind.core import tool_trace

    work = turn.work
    response = await finish_chat_turn(payload=work.payload, service=work.service, request=work.request, x_tenant_id=work.x_tenant_id,
                                      history=work.history)
    if work.trace_state:
        response = await with_session_state(request=work.request, payload=work.payload, response=response)
    if work.traced is not None:
        trace, work.traced = tool_trace.stop(work.traced), None
        response = response.model_copy(update={"tool_trace": trace})
    return response


_stage_chat_turn.composite = True                       # its inner stages are timed and decide; this wrapper is not timed itself


async def _recover(turn: Turn, exc: Exception) -> DegradedAnswer | None:
    from medmind.core import tool_trace

    work = turn.work
    if isinstance(exc, PlanningUnavailable):
        # p37: a patient-safe answer with the 503 (the turn changed nothing; the next message is planned as usual)
        turn.notes["outcome"] = "degraded"
        return DegradedAnswer(detail=exc.detail, reply=PLANNING_UNAVAILABLE_REPLY.get(exc.language, PLANNING_UNAVAILABLE_REPLY["ar"]),
                              headers=exc.headers)
    if isinstance(exc, TurnRefused):
        # GA-3: every other 503 of the turn (catalog behind MCP unreachable, booking assistant unavailable) gets the same safe shape
        if exc.status_code != 503:
            turn.notes["outcome"] = "refused"
            return None
        trace = None
        if getattr(work, "traced", None) is not None:
            trace, work.traced = tool_trace.stop(work.traced), None
        detail, reply = degraded_answer(exc, message=work.payload.message, history=work.history)
        turn.notes["outcome"] = "degraded"
        return DegradedAnswer(detail=detail, reply=reply, headers={**(exc.headers or {}), "Retry-After": "2"}, tool_trace=trace)
    return None


GLOBAL_TURN_WAIT_SECONDS = 40.0          # as the Provider's TURN_WAIT_SECONDS
_GLOBAL_LOCK_PREFIX = "global-turn:"     # a lock key of its own (provider session ids never start with it)


@contextlib.asynccontextmanager
async def _global_locked_turn(turn: Turn):
    """
    Folder 08 (WP3): one turn per Global conversation at a time, as the open steps have (``engine.operations``), on the same
    store primitive (in process; a Redis lease when STATE_BACKEND=redis). Before it, two messages of one conversation both ran the
    planner and the searches and one was refused 409 at its save (no stale overwrite: the context is version-checked, which stays).
    Lock order is always Global -> Provider (a handed-over turn takes the provider session's lock inside this one; the provider never
    takes a Global lock), so a nested handoff cannot deadlock. The lock is released on any exception or cancellation (async with).
    A message that arrives meanwhile gets a fixed answer and changes nothing.
    """
    work = turn.work
    store = getattr(getattr(getattr(work.request, "app", None), "state", None), "medmind_global_state_store", None)
    locker = getattr(store, "turn", None)
    if locker is None or not turn.session_id:
        yield
        return
    async with locker(_GLOBAL_LOCK_PREFIX + str(turn.session_id), timeout=GLOBAL_TURN_WAIT_SECONDS) as owned:
        if not owned:
            logger.info("global_turn_busy")
            arabic = conversation_language(turn.message, None) == "ar"
            turn.result = GlobalChatResponse(
                session_id=work.payload.session_id, action="clarify",
                reply=("لسه بشتغل على الرسالة اللي فاتت. ممكن الرسالة تاني بعد ثواني؟" if arabic
                       else "I am still working on your previous message. Please wait a few seconds and send it again."),
                providers=[], applied_filters=[], pending_filters=[],
            )
            turn.decided_by = "prepare"
        yield


GLOBAL_PIPELINE = Pipeline("global", safety=safety_stage(_global_safety_answer), around=[_global_locked_turn],
                           stages=[("prepare", _stage_history), ("read_by_code", _stage_medical), ("act", _stage_chat_turn)],
                           recover=_recover,
                           deadline_env="MEDMIND_GLOBAL_TURN_DEADLINE_SECONDS")


async def run_turn(
    *,
    payload: GlobalChatRequest,
    service: Any,
    request: TurnRequest,
    x_tenant_id: str | None,
    trace_tools: bool = False,
    trace_state: bool = False,
) -> GlobalChatResponse | DegradedAnswer:
    """
    One Global chat turn (the body of POST /ai/global/chat and of the authenticated channels) on the shared pipeline
    (``medmind.engine.pipeline``): safety first; then the turn and the steps after it. A 503 refusal becomes a DegradedAnswer (nothing
    was saved for it); any other refusal is raised as TurnRefused for the router to answer. ``trace_tools`` / ``trace_state`` are
    decided by the router (test environment only). The turn runs inside a measured budget (``MEDMIND_GLOBAL_TURN_DEADLINE_SECONDS``;
    unset = no turn limit, only measured); one ``turn_latency`` line per turn, with the stage that decided it.
    """
    work = SimpleNamespace(payload=payload, service=service, request=request, x_tenant_id=x_tenant_id, trace_tools=trace_tools,
                           trace_state=trace_state, history=None, traced=None)
    try:
        return await GLOBAL_PIPELINE.run(Turn("global", payload.session_id, payload.message, work=work))
    finally:
        if work.traced is not None:
            from medmind.core import tool_trace

            tool_trace.stop(work.traced)
