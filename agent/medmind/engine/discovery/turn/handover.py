"""
The answer to a pending question, the time pick, and the handover to a provider's booking agent (and cancel /
reschedule from here). The provider agent is reached only through turn.ports.handoff_bridge().

Folder 07B-2: moved here unchanged from app/api/routers/global_ai.py (see docs/FOLDER_07B2_GLOBAL_ENGINE.md).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any
from medmind.engine.discovery.replies.doctor import conversation_language
from medmind.engine.discovery.session.adapter import GlobalTurnAdapter
from medmind.engine.discovery.session.context import GlobalDiscoveryContext, GlobalSearchCriteria
from medmind.engine.discovery.turn.api import GlobalChatResponse
from medmind.engine.discovery.turn.common import choice_label, chosen_provider_name, lab_tests_text, lab_times_closing
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.engine.discovery.turn.ports import TurnRequest, handoff_bridge
from medmind.engine.discovery.turn.recheck import still_free
from medmind.engine.discovery.choice.providers import _entry, label
from medmind.engine.discovery.replies.reception import booking_off, lab_slot_question, short_name, slot_question, time_gone, time_not_checked
from medmind.engine.discovery.planning.lab_tests import kind_of_test
from medmind.resolvers.date import cairo_today
from medmind.resolvers.time import resolve_time_reply_candidates
from medmind.workflows.transaction import stop_workflow, unresolved

logger = logging.getLogger(__name__)


async def stop_handed_over_booking(request: TurnRequest, link) -> bool:
    """
    Stop the booking step of the provider session this conversation was handed to. True when the link must be kept: an earlier
    write of that session has no known outcome yet, and its next messages must still reach the session that can check it.
    """
    try:
        bridge = handoff_bridge()

        provider = await bridge.load_provider(request, link.provider_id, "any")
        if provider is None:
            return False
        agent = await bridge.provider_agent(request, provider)
        state = await agent.state_store.get(link.provider_session_id)
        if state is None:
            return False
        state.safety_stop = True                    # a turn still running for it sends nothing more
        if not await agent.session_is_busy(link.provider_session_id):
            state.safety_stop = False
            stop_workflow(state)
        await agent.state_store.save(state)
        return unresolved(state) is not None
    except Exception as exc:  # noqa: BLE001 - the link is dropped; nothing more is sent from this conversation
        logger.warning("global_safety_handoff_skipped reason=%s", type(exc).__name__)
        return False


def handoff_is_offered(context, last_reply: str | None) -> bool:
    """Stage 3G: a time of the current list is picked and the reply the patient read last asked "نكمل الحجز؟"."""
    from medmind.engine.discovery.session.answers import pending_is_current
    from medmind.engine.discovery.choice.slots import HANDOFF_QUESTION, slots_are_current

    # P1-A: the recorded booking question of the last reply (whatever its wording); the reply's wording only for a session without
    # a recorded question (a turn whose record could not be saved)
    if getattr(context, "pending_question", None) is not None and pending_is_current(context, "booking"):
        return True
    return bool(
        last_reply and context.selected_option_id is not None and slots_are_current(context)
        and any(last_reply.rstrip().endswith(q) for q in HANDOFF_QUESTION.values())
    )


# ============================================================================================ P1-C: the answer to the pending question
FULL_DAY = 20                                # the most free times one search reads


@dataclass
class PendingAnswer:
    """What the answer reader made of the message: a finished reply, or a pick for the existing choice / place step (which then goes
    on exactly as before: a finished choice continues to that day's search)."""
    response: "GlobalChatResponse | SearchAgain | None" = None
    choice: Any = None
    place: Any = None
    day: Any = None                       # one of the other days offered (DisplayedDay)
    other_day: bool = False               # none of them: the day is asked
    doctor: Any = None                    # one of the doctors listed (ListedDoctor)
    time_text: str | None = None          # an hour to look up: the day has more free times than one search reads
    service_name: str | None = None       # one of the medical services listed


@dataclass
class SearchAgain:
    """The picked time was taken meanwhile: that day is searched again (``context`` and ``version`` as saved), and the reply says why."""
    context: Any
    version: int


def _numbered_or(named, size: int):
    """words -> positions: a number or an ordinal of the list first, else what ``named`` reads."""
    from medmind.engine.discovery.session.answers import frame_free, number_words

    def resolve(words):
        words = frame_free(words)
        if not words:
            return None
        if len(words) == 1 and words[0].isdigit():
            return {int(words[0])}
        found, used = number_words(words, size)
        return set(found) if found and len(used) == len(words) else named(words)

    return resolve


def _slot_pick_of(reading, entries):
    """The SlotPick of a reading of the numbered times (positions are the list's own numbers)."""
    from medmind.engine.discovery.choice.slots import SlotPick

    size = len(entries)
    if reading.kind == "pick":
        entry = entries[reading.position - 1]
        return SlotPick("selected", entry, reading.position, size)
    if reading.kind == "several":
        return SlotPick("several", size=size, candidates=tuple(entries[p - 1] for p in reading.positions), excluded=reading.excluded)
    if reading.kind == "out_of_range":
        return SlotPick("out_of_range", position=reading.position, size=size)
    if reading.kind == "unsure":
        return SlotPick("help", size=size)
    from medmind.engine.discovery.session.answers import names_part_of_day

    return SlotPick("none_in_part" if names_part_of_day(reading.core) else "not_listed", size=size)


def _choice_resolver(context):
    """words -> the positions of the 3E list they name (the existing choice reader), None when it reads no choice."""
    from medmind.engine.discovery.session.answers import KIND_ALONE, frame_free
    from medmind.engine.discovery.choice.providers import choose_displayed_choice

    shown = context.displayed_choices
    every = set(range(1, len(shown.entries) + 1))

    def resolve(words):
        words = frame_free(words)
        if not words:
            return None
        if all(w in KIND_ALONE[shown.kind] for w in words):
            return every if any(w not in ("the",) for w in words) else None
        pick = choose_displayed_choice(" ".join(words), context, None)
        if pick is None or pick.kind == "declined":
            return None
        if pick.kind == "ambiguous":
            return {n for n, _ in pick.candidates}
        return {pick.position} if pick.position is not None else None

    return resolve


_PLACE_NOUNS = frozenset({"المكان", "الاختيار", "الاوبشن", "option", "place"})


def _place_resolver(context):
    """words -> the positions of the place list they name (the existing place reader), None when it reads no place."""
    from medmind.engine.discovery.session.answers import frame_free
    from medmind.engine.discovery.choice.identity import choose_displayed_provider

    def resolve(words):
        words = frame_free(words)
        # «المكان التاني», "the second place", "option 2" (never «مكان تاني»: "another place" keeps its own meaning)
        words = [w for w in words if not (w in _PLACE_NOUNS and (w.startswith("ال") or w.isascii()))]
        if not words:
            return None
        pick = choose_displayed_provider(" ".join(words), context)
        if pick.kind == "ambiguous":
            return {e.position for e in pick.candidates}
        if pick.kind == "out_of_range":
            return {pick.position}
        if pick.kind in ("selected", "stale", "wrong_type") and pick.entry is not None:
            return {pick.entry.position}
        return None

    return resolve


async def pending_answer_turn(*, payload, request, context, version, store, service=None) -> PendingAnswer | None:
    """
    P1-C. The message read as the answer to the question the last reply asked (P1-A record, still current), by ONE reader
    (medmind.engine.discovery.session.answers), and handed to the existing step: the time pick, the 3E choice, the place choice, or the start
    of the booking handoff. New small replies: several candidates (one focused question), not now / no / unsure to the booking
    question (the choice kept, nothing booked), unsure at a list (the same options again, with help). None: not an answer - the turn
    goes on exactly as before (the older readers, then the planner).
    """
    from medmind.engine.discovery.session.answers import pending_is_current, read_booking_answer, read_day_answer, read_list_answer, read_slot_answer

    pending = getattr(context, "pending_question", None)
    if pending is None or not pending_is_current(context, pending.kind):
        return None
    message = payload.message

    if pending.kind == "booking":
        entries = list(context.displayed_slots.entries)
        reading = read_booking_answer(message, entries)
        if reading is None:
            return None
        logger.info("global_pending_answer pending=booking answer=%s", reading.kind)
        if reading.kind == "yes":
            return PendingAnswer(await handoff_start_turn(payload=payload, request=request, context=context, version=version, store=store, service=service))
        if reading.kind == "change":
            return PendingAnswer(await slot_pick_turn(pick=_slot_pick_of(reading.slot, entries), payload=payload, request=request,
                                                      context=context, version=version, store=store, service=service))
        return PendingAnswer(await booking_paused_turn(answer=reading.kind, payload=payload, request=request, context=context,
                                                       version=version, store=store))

    if pending.kind == "slots":
        entries = list(context.displayed_slots.entries)
        if len(entries) == 1:                                       # one time left: «يناسب حضرتك؟»
            said = read_booking_answer(message)
            if said is not None and said.kind == "no":
                return PendingAnswer(other_day=True)
            if said is not None and said.kind == "yes":
                message = "1"
        from medmind.engine.discovery.turn.listed import wants_more

        if wants_more(message):
            from medmind.engine.discovery.choice.slots import SlotPick

            return PendingAnswer(await slot_pick_turn(pick=SlotPick("more", size=len(entries)), payload=payload, request=request, context=context,
                                                      version=version, store=store, service=service))
        reading = read_slot_answer(message, entries)
        if reading is None or reading.kind in ("not_listed", "none_in_part"):                   # not among the first ten: the other free times of the day
            from medmind.engine.discovery.choice.slots import next_times

            longer = next_times(context, context.provider_selection)
            wider = read_slot_answer(message, list(longer.entries)) if longer is not None else None
            if wider is not None and wider.kind in ("pick", "several"):
                context = context.model_copy(deep=True)
                context.displayed_slots, entries, reading = longer, list(longer.entries), wider
            elif reading is not None and len(context.offered_options) >= FULL_DAY and resolve_time_reply_candidates(message):
                return PendingAnswer(time_text=message)          # the day has more times than were read: that hour is looked up before it is called taken
        if reading is None and len(entries) > 1 and (said := read_booking_answer(message)) is not None and said.kind == "yes":
            from medmind.engine.discovery.choice.slots import SlotPick                        # "أيوه" to "which time?": the times again

            return PendingAnswer(await slot_pick_turn(pick=SlotPick("again", size=len(entries)), payload=payload, request=request, context=context,
                                                      version=version, store=store, service=service))
        if reading is None:
            return None
        logger.info("global_pending_answer pending=slots answer=%s", reading.kind)
        return PendingAnswer(await slot_pick_turn(pick=_slot_pick_of(reading, entries), payload=payload, request=request,
                                                  context=context, version=version, store=store, service=service))

    if pending.kind == "days" and getattr(context, "displayed_days", None) is not None:
        entries = list(context.displayed_days.entries)
        reading = read_day_answer(message, entries, today=cairo_today())
        if reading is None:
            return None
        logger.info("global_pending_answer pending=days answer=%s", reading.kind)
        if reading.kind == "pick":
            return PendingAnswer(day=entries[reading.position - 1])
        return PendingAnswer(other_day=True) if reading.kind == "no" else None

    if pending.kind == "doctors" and context.displayed_doctors is not None:
        from medmind.engine.discovery.search.names import doctors_named

        doctors = list(context.displayed_doctors.entries)
        records = [d.model_dump(mode="json") for d in doctors]

        def by_name(words):
            found = {str(d["doctor_id"]) for d in doctors_named(" ".join(words), records)}
            return {n for n, d in enumerate(doctors, start=1) if str(d.doctor_id) in found} or None

        reading = read_list_answer(message, len(doctors), _numbered_or(by_name, len(doctors)), any_is_unsure=False)
        if reading is None or reading.kind != "pick":
            return None
        logger.info("global_pending_answer pending=doctors answer=pick")
        return PendingAnswer(doctor=doctors[reading.position - 1])

    if pending.kind == "service_names" and context.service_options:
        options = list(context.service_options)
        if kind_of_test(message):                                   # "تحليل دم" again is no choice of the one whose name has "دم"
            return None

        def by_words(words):
            from medmind.engine.discovery.replies.services import name_matches, term_words

            wanted = term_words(" ".join(words))
            return {n for n, name in enumerate(options, start=1) if name_matches({"name": name}, wanted)} or None

        said = read_booking_answer(message) if len(options) == 1 else None                      # "ده المطلوب؟" -> "أيوه"
        reading = read_list_answer("1" if said is not None and said.kind == "yes" else message, len(options), _numbered_or(by_words, len(options)), any_is_unsure=False)
        if reading is None or reading.kind != "pick":
            return None
        logger.info("global_pending_answer pending=service_names answer=pick")
        return PendingAnswer(service_name=options[reading.position - 1])

    if pending.kind == "choices":
        from medmind.engine.discovery.choice.providers import ChoicePick

        entries = list(context.displayed_choices.entries)
        reading = read_list_answer(message, len(entries), _choice_resolver(context))
        if reading is None:
            return None
        logger.info("global_pending_answer pending=choices answer=%s", reading.kind)
        size = len(entries)
        if reading.kind == "pick":
            return PendingAnswer(choice=ChoicePick("selected", entries[reading.position - 1], reading.position, size))
        if reading.kind == "several":
            return PendingAnswer(choice=ChoicePick("several", None, None, size,
                                                   tuple((p, entries[p - 1]) for p in reading.positions), reading.excluded))
        if reading.kind == "out_of_range":
            return PendingAnswer(choice=ChoicePick("out_of_range", None, reading.position, size))
        if reading.kind == "unsure":
            return PendingAnswer(choice=ChoicePick("help", None, None, size))
        return None

    if pending.kind == "providers" and getattr(context, "displayed_providers", None) is not None:
        from medmind.engine.discovery.choice.identity import ProviderPick, choose_displayed_provider

        entries = list(context.displayed_providers.entries)
        if len(entries) == 1:                                       # «نكمل هناك؟» / «يناسب حضرتك؟» about the one place shown
            said = read_booking_answer(message)
            if said is not None and said.kind == "yes":
                return PendingAnswer(place=choose_displayed_provider("1", context))
            if said is not None and said.kind == "no" and context.criteria.target_date is not None:
                return PendingAnswer(other_day=True)
        reading = read_list_answer(message, len(entries), _place_resolver(context), any_is_unsure=False)
        if reading is None:
            return None
        logger.info("global_pending_answer pending=providers answer=%s", reading.kind)
        by_position = {e.position: e for e in entries}
        if reading.kind == "pick":
            pick = choose_displayed_provider(str(reading.position), context)
            return PendingAnswer(place=pick) if pick.kind != "none" else None
        if reading.kind == "several":
            return PendingAnswer(place=ProviderPick("ambiguous", candidates=tuple(by_position[p] for p in reading.positions
                                                                                  if p in by_position), size=len(entries)))
        if reading.kind == "out_of_range":
            return PendingAnswer(place=ProviderPick("out_of_range", position=reading.position, size=len(entries)))
        if reading.kind == "unsure":
            return PendingAnswer(place=ProviderPick("help", size=len(entries)))
        return None
    return None


async def booking_paused_turn(*, answer: str, payload, request, context, version, store) -> GlobalChatResponse:
    """
    P1-C. No, not now, or unsure to «نكمل الحجز؟»: nothing is booked, held or handed over; the picked time stays chosen in this
    session only, and «نكمل الحجز» (or another time of the same list) answers it later.
    """
    from medmind.engine.discovery.choice.providers import selection_payload
    from medmind.engine.discovery.choice.slots import booking_paused_text, selected_slot_payload

    language = conversation_language(payload.message, getattr(context, "conversation_language", None))
    entry = next(e for e in context.displayed_slots.entries if e.option_id == context.selected_option_id)
    reply = booking_paused_text(entry, answer=answer, language=language)
    updated = context.model_copy(deep=True)
    updated.conversation_language = language
    try:
        version = await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc

    request.state.global_reply_fixed = True
    request.state.global_booking_asked = True                   # P1-A: the booking question stays open («نكمل الحجز» later)
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await GlobalTurnAdapter(memory=memory).remember_exchange(
                trusted_session_id=payload.session_id, context=updated, user_message=payload.message, assistant_reply=reply,
            )
        except Exception:
            logger.exception("global_conversation_history_write_failed")
    logger.info("global_booking_paused answer=%s", answer)
    return GlobalChatResponse(
        session_id=payload.session_id,
        action="clarify",
        reply=reply,
        providers=[],
        applied_filters=["provider_id"],
        pending_filters=["patient_identification", "booking_revalidation", "booking_not_available"],
        selected_provider=updated.selected_provider.model_dump(mode="json") if updated.selected_provider else None,
        selection=selection_payload(updated.provider_selection),
        selected_slot=selected_slot_payload(updated),
    )


async def manage_turn(*, intent, payload, request, context, version, store, service=None, phone=None, when=(None, None)):
    """
    D1. Which place is the appointment at? Then the booking agent of that place gets a session already set to cancel or reschedule
    (bridge.start_manage). Returns (reply or None, context, version); None: this message is not for it, the turn goes on.
    """
    from medmind.engine.discovery.handoff import manage as manage
    from medmind.workflows.appointment_selection import is_affirmative

    bridge = handoff_bridge()

    pending = getattr(context, "manage", None)
    updated = (context.model_copy(deep=True) if context is not None
               else GlobalDiscoveryContext(session_id=payload.session_id, criteria=GlobalSearchCriteria(booking_type="discovery")))
    language = conversation_language(payload.message, updated.conversation_language)
    updated.conversation_language = language
    updated.pending_offer = None
    message = payload.message

    async def answer(reply: str, *, pending_filters: list[str], active: bool = False, stage: str | None = None):
        try:
            saved = await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
        except RuntimeError as exc:
            raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
        request.state.global_reply_fixed = True
        request.state.global_channel_result = {"language": language, "stage": stage}
        memory = getattr(request.app.state, "medmind_global_memory", None)
        if memory is not None:
            try:
                await GlobalTurnAdapter(memory=memory).remember_exchange(
                    trusted_session_id=payload.session_id, context=updated, user_message=message, assistant_reply=reply,
                )
            except Exception:
                logger.exception("global_conversation_history_write_failed")
        return (GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=[],
                                   pending_filters=pending_filters, handoff={"active": active, "stage": stage}), updated, saved)

    async def carry_on():
        """The pending question is dropped and the message is read as usual."""
        updated.manage = None
        saved = await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
        return None, updated, saved

    if not bridge.handoff_booking_enabled():
        updated.manage = None
        return await answer(manage.unavailable_text(language), pending_filters=["manage_not_available"])

    places = await bridge.bookable_places(request)
    by_id = {p.id: p for p in places}
    kind = intent.kind if intent is not None else pending.kind
    booked = list(getattr(updated, "booked", ()))
    reference = manage.reference_in(message) or (pending.reference if pending is not None and intent is None else None)
    wanted = manage.kind_wanted(message) or (pending.wanted if pending is not None and intent is None else None)
    if kind != "cancel":                                              # the new day and time: of this message, else what was said with the wish
        said, before = manage.wanted_when(message), when if any(when) else (getattr(pending, "new_day", None), getattr(pending, "new_time", None)) if intent is None or getattr(pending, "step", "") == "choose" else (None, None)
        when = said if any(said) and (intent is not None or not (pending is not None and pending.step in ("phone", "code", "identity"))) else before
    known = manage.booked_as(reference, booked) if reference else None
    if known is not None and known.status == "cancelled":
        updated.manage = None
        return await answer(manage.already_cancelled_text(language, known.reference), pending_filters=[])
    by_number = pending is not None and pending.step != "place" and pending.reference is not None and intent is None
    by_mobile = pending is not None and pending.step != "place" and pending.reference is None
    proved = by_mobile and pending.step in ("identity", "choose")

    async def without_a_number(**more):
        from medmind.engine.discovery.turn.by_mobile import by_mobile_turn

        return await by_mobile_turn(kind=kind, message=message, payload=payload, request=request, context=updated, version=version, store=store, service=service, language=language,
                                    places=places, when=when, **more)

    # the mobile was proved in this conversation and its list, or the question whose it is, is still open: "الغي التاني" is about that list
    elsewhere = {p.id for p in manage.places_named(message, places)} - {str(b.provider_id) for b in pending.found} if proved else set()
    if proved and (intent is None or pending.step == "choose" and intent.kind != "view" and not elsewhere) and (reference is None or pending.step == "identity"):
        kind = pending.kind
        return await without_a_number(pending=pending, wanted=wanted)
    if kind == "view" and (intent is not None or by_mobile):                 # seeing them: whatever this conversation knows, the mobile proves whose they are
        return await without_a_number(pending=pending if intent is None else None, wanted=wanted, only=tuple(p.id for p in manage.places_named(message, places))[:manage.MAX_LISTED] if intent is not None else ())
    if by_mobile and intent is None and reference is None and (pending.step != "phone" or not (manage.places_named(message, places) or manage.places_like(message, places))):
        return await without_a_number(pending=pending, wanted=wanted)
    if reference and known is None and len(places) > 1:
        from medmind.engine.discovery.turn.by_reference import by_reference_turn

        # made in another conversation: the number and its mobile find it, and nothing is said about it before the code
        return await by_reference_turn(kind=kind, reference=reference, pending=pending if by_number else None, message=message, payload=payload, request=request, context=updated,
                                       version=version, store=store, service=service, language=language, phone=phone, when=when)
    meant: list = []                                                   # this conversation's own appointments that may be the one

    if known is not None and str(known.provider_id) in by_id:          # the number decides, whatever was chosen or booked last
        chosen, reference = [by_id[str(known.provider_id)]], known.reference
    elif intent is None:
        if manage.is_stop(message):
            updated.manage = None
            return await answer(manage.stopped_text(language), pending_filters=[])
        number = manage.numbered_choice(message, pending.candidates)
        chosen = [by_id[number]] if number in by_id else [by_id[pending.candidates[0]]] if len(pending.candidates) == 1 and is_affirmative(message) and pending.candidates[0] in by_id \
            else manage.places_named(message, places)
        if not chosen and manage.reference_in(message) is None and (pending.asked >= 2 or len(message.split()) > 6):
            return await carry_on()
    else:
        chosen = manage.places_named(message, places)
        if not chosen and reference is None:                           # an unknown number: only the patient can say where it is
            meant = [b for b in manage.own_bookings_meant(message, booked) if str(b.provider_id) in by_id]
            chosen = [by_id[i] for i in dict.fromkeys(str(b.provider_id) for b in meant)]
            entry = getattr(context, "selected_provider", None)
            if not chosen and entry is not None and str(entry.provider_id) in by_id and not any(b.status == "booked" for b in booked) \
                    and (wanted is None or (entry.org_type == manage.LAB_ORG_TYPE) == (wanted == "lab")):
                chosen = [by_id[str(entry.provider_id)]]
        if not chosen and len(places) == 1:
            chosen = list(places)

    if chosen:
        # an English place name typed in an Arabic conversation (or the reverse) does not switch the language
        language = conversation_language(message, getattr(context, "conversation_language", None),
                                         names=[n for p in chosen for n in (p.name, p.name_ar) if n])
        updated.conversation_language = language

    if len(chosen) == 1:
        place = chosen[0]
        if reference is None and wanted is not None and len(here := [b for b in meant if str(b.provider_id) == place.id]) == 1:
            reference = here[0].reference                              # "الغي حجز المعمل": the one laboratory booking of this conversation
        try:
            link = await bridge.start_manage(request, place.id, kind, language, **({"reference": reference} if reference else {}), **({"wanted": wanted} if wanted else {}), when=when)
        except TurnRefused:
            raise
        except Exception as exc:
            logger.exception("global_manage_start_failed")
            raise TurnRefused(status_code=503, detail="The booking assistant could not continue right now. Please try again.") from exc
        updated.manage = None
        updated.handoff = link
        phone = await bridge.proven_phone(request, payload.session_id, place.id)
        operations = await bridge.operations(request, link) if phone else None
        if operations is not None:                                   # its own code goes to that number; the patient can still give another one
            begun = await operations.begin_manage(session_id=link.provider_session_id, phone=phone)
            if begun is not None:
                return await answer(manage.doing_text(kind, language, place.shown(language), reference) + " " + begun.reply, pending_filters=["manage_booking"], active=True, stage=begun.stage)
        return await answer(manage.start_text(kind, language, place.shown(language), reference), pending_filters=["manage_booking"],
                            active=True, stage=f"awaiting_{kind}_national_id")

    alike = manage.places_like(message, places)[:manage.MAX_LISTED] if not chosen else []
    if alike:                                                          # a name that is close to one, or shared by several: asked, never chosen
        updated.manage = manage.ManageRequest(kind=kind, candidates=tuple(p.id for p in alike), asked=min(3, pending.asked + 1) if (pending is not None and intent is None) else 1, wanted=wanted, new_day=when[0], new_time=when[1])
        return await answer(manage.do_you_mean_text(language, alike), pending_filters=["manage_place"])
    if not chosen:                                                     # no number and no place: the mobile finds it, wherever it is
        return await without_a_number(pending=None, wanted=wanted)
    listed = chosen if len(chosen) <= manage.MAX_LISTED else []
    updated.manage = manage.ManageRequest(
        kind=kind, candidates=tuple(p.id for p in listed),
        asked=min(3, pending.asked + 1) if (pending is not None and intent is None) else 1, reference=reference, wanted=wanted, new_day=when[0], new_time=when[1],
    )
    return await answer(manage.ask_place_text(kind, language, listed, again=intent is None and not chosen and manage.reference_in(message) is None, reference=reference),
                        pending_filters=["manage_place"])


async def handoff_start_turn(*, payload, request, context, version, store, service=None):
    """
    Stage 3G. The verified choice (provider, doctor, service, branch, the picked slot) becomes a single-use, short-lived, ids-only
    ticket, redeemed at once on the server; the chosen provider's booking agent gets a new session at its National ID step with that
    choice (nothing is asked again) and booking writes blocked. Nothing is booked or held.
    """
    from medmind.engine.discovery.replies.doctor import conversation_language
    from medmind.engine.discovery.handoff.links import HandoffError, issue_ticket, started_text
    from medmind.engine.discovery.choice.providers import selection_payload
    from medmind.engine.discovery.choice.slots import selected_slot_payload

    bridge = handoff_bridge()

    tickets = bridge.ticket_store(request)
    language = context.conversation_language or "ar"
    entry = next((e for e in getattr(context.displayed_slots, "entries", ()) if e.option_id == context.selected_option_id), None)
    if not bridge.handoff_booking_enabled():                            # switched off after the time was offered: nothing personal is asked
        return await booking_off_turn(payload=payload, request=request, context=context, version=version, store=store, again=False)
    if entry is not None:
        free = await still_free(service, context, entry)
        if free is False:
            return await picked_time_gone(payload=payload, request=request, context=context.model_copy(deep=True), version=version, store=store,
                                          service=service, language=language)
        if free is None:
            request.state.global_reply_fixed = request.state.global_booking_asked = True          # the question stays open
            return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=time_not_checked(language), providers=[],
                                      applied_filters=["provider_id"], pending_filters=["booking_revalidation"], selected_slot=selected_slot_payload(context))
    try:
        ticket = issue_ticket(context, global_session_id=payload.session_id)
        await tickets.put(ticket)
        redeemed = await tickets.redeem(ticket.ticket_id, global_session_id=payload.session_id, provider_id=ticket.provider_id)
    except HandoffError as exc:
        logger.warning("global_handoff_refused reason=%s", exc.reason)
        raise TurnRefused(status_code=409, detail="The booking cannot continue from this choice. Please choose the time again.") from exc
    try:
        link = await bridge.start(request, redeemed)
    except TurnRefused:
        await tickets.give_back(ticket)
        raise
    except Exception as exc:
        await tickets.give_back(ticket)
        logger.exception("global_handoff_start_failed")
        raise TurnRefused(status_code=503, detail="The booking assistant could not continue right now. Please try again.") from exc
    updated = context.model_copy(deep=True)
    updated.handoff = link
    updated.conversation_language = conversation_language(payload.message, context.conversation_language)
    try:
        await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
    operations = await bridge.operations(request, link)
    known = await operations.resume(session_id=link.provider_session_id) if operations is not None else None     # the patient of the time before this one
    reply, stage = (known.reply, known.stage) if known is not None else (started_text(redeemed), "awaiting_national_id")
    request.state.global_reply_fixed = True
    request.state.global_channel_result = {"language": redeemed.language, "stage": stage}
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await GlobalTurnAdapter(memory=memory).remember_exchange(
                trusted_session_id=payload.session_id, context=updated, user_message=payload.message, assistant_reply=reply,
            )
        except Exception:
            logger.exception("global_conversation_history_write_failed")
    logger.info("global_handoff_ticket_redeemed")
    return GlobalChatResponse(
        session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=["provider_id"],
        pending_filters=["national_id", "patient_verification", "booking_not_available"] if known is None else ["handoff_booking"],
        selected_provider=updated.selected_provider.model_dump(mode="json") if updated.selected_provider else None,
        selection=selection_payload(updated.provider_selection), selected_slot=selected_slot_payload(updated),
        handoff={"active": True, "stage": stage},
    )


async def picked_time_gone(*, payload, request, context, version, store, service, language: str) -> "GlobalChatResponse | SearchAgain":
    """The picked time was taken in the meantime. A doctor's day is searched again (another time, or another doctor of that day); a laboratory
    branch's times are shown again. ``context`` is this turn's own copy."""
    from medmind.engine.discovery.choice.slots import slots_payload

    context.selected_option_id = context.displayed_slots = context.last_list = None
    context.kept_time = context.kept_day = None
    selection = context.provider_selection
    if selection.booking_type == "doctor":
        try:
            version = await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
        except RuntimeError as exc:
            raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
        request.state.global_operation_note = time_gone(language)
        return SearchAgain(context, version)
    reply = await lab_times_closing(request=request, service=service, context=context, selection=selection, reply=time_gone(language), language=language)
    try:
        await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
    request.state.global_reply_fixed = True
    listed = getattr(request.state, "global_slots_shown", None)
    return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=["provider_id"],
                              pending_filters=["slot_choice"], slot_choices=slots_payload(listed) if listed is not None else [])


async def booking_off_turn(*, payload, request, context, version, store, again: bool) -> GlobalChatResponse:
    """Booking from the chat is off. The choice stays as it is; the reason was said once with the time, so a second "yes" gets one short line."""
    from medmind.engine.discovery.choice.slots import selected_slot_payload
    from medmind.engine.discovery.replies.natural_text import place_and_branch

    language = conversation_language(payload.message, context.conversation_language)
    selection, entry = context.provider_selection, next(e for e in context.displayed_slots.entries if e.option_id == context.selected_option_id)
    lab = selection.booking_type == "lab"
    place = chosen_provider_name(context, language) or ""
    reply = booking_off(time_=entry.slot_time, day=entry.slot_date, language=language, again=again, lab=lab,
                        place=place_and_branch(place, choice_label(selection, "branch", language), language, area=False) if lab else place,
                        doctor=None if lab else choice_label(selection, "doctor", language))
    request.state.global_reply_fixed = True
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await GlobalTurnAdapter(memory=memory).remember_exchange(trusted_session_id=payload.session_id, context=context, user_message=payload.message,
                                                                     assistant_reply=reply)
        except Exception:
            logger.exception("global_conversation_history_write_failed")
    logger.info("global_booking_off again=%s", again)
    return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=["provider_id"],
                              pending_filters=["booking_not_available"], selected_slot=selected_slot_payload(context))


async def lab_handoff_stopped_turn(*, out, payload, request, context, version, store, service, language: str):
    """
    L-3: the laboratory booking stopped before anything was written: the time was taken (the backend's capacity check) or a test was
    not accepted. The handoff ends; the booking agent's own words say so; for a taken time the SAME day's times of the same lab, branch
    and tests are read again (search_global_lab_slots) and numbered, so another time can be picked; otherwise another test or place.
    """
    updated = context.model_copy(deep=True)
    updated.handoff = None
    reply = out["reply"]
    if out["stage"] == "lab_booking_unavailable":
        # p110: nothing was asked or sent: the choice and the times stay as they were (picking the time again offers the booking again)
        try:
            await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
        except RuntimeError as exc:
            raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
        logger.info("global_handoff_ended reason=lab_booking_unavailable")
        return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=[],
                                  pending_filters=["lab_booking_not_available"], handoff={"active": False, "stage": None})
    updated.selected_option_id = updated.kept_time = updated.kept_day = None
    if out["stage"] == "lab_slot_unavailable" and service is not None and updated.provider_selection is not None:
        updated.displayed_slots = None
        updated.last_list = None
        reply = await lab_times_closing(request=request, service=service, context=updated, selection=updated.provider_selection,
                                        reply=reply, language=language)
    else:
        updated.displayed_slots = None
        updated.last_list = None
        reply += ("\nممكن نختار تحليل تاني أو معمل تاني." if language == "ar" else "\nWe can choose another test or another laboratory.")
    try:
        await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
    logger.info("global_handoff_ended reason=%s", out["stage"])
    listed = getattr(request.state, "global_slots_shown", None)
    from medmind.engine.discovery.choice.slots import slots_payload

    return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=[],
                              pending_filters=["slot_choice"] if listed is not None else [], handoff={"active": False, "stage": None},
                              slot_choices=slots_payload(listed) if listed is not None else [])


async def slot_pick_turn(*, pick, payload, request, context, version, store, service=None) -> "GlobalChatResponse | SearchAgain":
    """
    Stage 3F. The patient's answer to the numbered times of the finished choice: the chosen time is read again and stored in the session
    (selected_option_id, an option this session was offered by the verified search); nothing is booked, held or written anywhere
    else. Out of range, a time not in the list, or one time matching two entries changes nothing; "ميعاد تاني" shows the times again.
    """
    from medmind.engine.discovery.replies.doctor import conversation_language
    from medmind.engine.discovery.choice.providers import selection_payload
    from medmind.engine.discovery.choice.slots import (
        ambiguous_text, lab_not_a_test_text, not_listed_text, out_of_range_text, selected_slot_payload, slot_list_text, slots_payload,
    )

    language = conversation_language(payload.message, getattr(context, "conversation_language", None))
    selection = context.provider_selection
    listed = context.displayed_slots
    updated = context.model_copy(deep=True)
    updated.conversation_language = language
    from medmind.engine.discovery.handoff.links import lab_bookable_tests
    from medmind.engine.discovery.replies.natural_text import place_and_branch

    pending = ["slot_choice", "booking_not_available"]

    lab = selection.booking_type == "lab"
    place = chosen_provider_name(context, language) or ""
    if lab:
        from medmind.engine.discovery.replies.doctor import display_name

        place = display_name(context.selected_provider.model_dump(mode="json"), language) if context.selected_provider else ""
        tests = lab_tests_text(selection, language)
    if pick.kind == "selected":
        updated.kept_time, updated.kept_day = pick.entry.slot_time, pick.entry.slot_date
        try:
            updated.select_option(pick.entry.option_id, for_revision=updated.revision)
        except Exception as exc:
            logger.warning("global_slot_refused reason=%s", type(exc).__name__)
            raise TurnRefused(status_code=409, detail="That time is no longer offered. Please choose again.") from exc
        free = await still_free(service, context, pick.entry)
        if free is False:
            return await picked_time_gone(payload=payload, request=request, context=updated, version=version, store=store, service=service, language=language)
        updated_day = pick.entry.slot_date
        place_said = place_and_branch(place, choice_label(selection, "branch", language), language, area=False) if lab else place
        doctor = None if lab else short_name(choice_label(selection, "doctor", language), [d.name_ar if language == "ar" else d.name_en for d in selection.doctors])
        if free is None:                                                # not read: nothing is said about it, and it is not picked
            updated.selected_option_id = None
            reply, pending = time_not_checked(language), ["slot_choice"]
        elif lab and not lab_bookable_tests(selection):                 # p105: a consultation at a laboratory is not a test
            reply, pending = lab_not_a_test_text(pick.entry, place=place, tests=tests, language=language), ["lab_booking_not_available"]
        elif not handoff_bridge().handoff_booking_enabled():            # said here, once, and before anything personal is asked
            told, same = context.selected_option_id is not None, context.selected_option_id == pick.entry.option_id
            reply = booking_off(time_=pick.entry.slot_time, day=updated_day, place=place_said, language=language, doctor=doctor, again=told and same,
                                another_time=told and not same, lab=lab)
            pending = ["lab_booking_not_available"] if lab else ["booking_not_available"]
        else:
            reply = (lab_slot_question(time_=pick.entry.slot_time, place=place_said, language=language) if lab
                     else slot_question(time_=pick.entry.slot_time, doctor=doctor, language=language))
            pending = ["patient_identification", "booking_revalidation", "booking_not_available"]
            request.state.global_booking_asked = True                   # P1-A: «نكمل الحجز؟» was asked
    elif pick.kind == "several":
        from medmind.engine.discovery.choice.slots import several_text

        reply = several_text(pick.candidates, language, pick.excluded)
    elif pick.kind == "help":
        from medmind.engine.discovery.choice.slots import help_text

        reply = help_text(listed, language)
    elif pick.kind == "none_in_part":
        from medmind.engine.discovery.choice.slots import no_time_in_part_text

        reply = no_time_in_part_text(listed.entries, language)
    elif pick.kind == "more":
        from medmind.engine.discovery.choice.slots import next_times, rest_of_times_text

        updated.selected_option_id = None
        longer = next_times(context, selection)
        reply = rest_of_times_text(longer, shown=len(listed.entries), full=len(context.offered_options) >= 20, language=language)
        if longer is not None:
            updated.displayed_slots = listed = longer
    elif pick.kind == "again":
        updated.selected_option_id = None
        if lab:
            from medmind.engine.discovery.choice.slots import lab_slot_list_text

            reply = lab_slot_list_text(listed, place=place, branch=choice_label(selection, "branch", language), tests=tests,
                                       language=language, more=False)
        else:
            reply = slot_list_text(listed, doctor=choice_label(selection, "doctor", language),
                                   branch=label(_entry(selection.branches, selection.branch_id), language), language=language, more=False)
    elif pick.kind == "out_of_range":
        reply = out_of_range_text(pick.position, pick.size, language)
    elif pick.kind == "ambiguous":
        reply = ambiguous_text(pick.candidates, language)
    else:
        reply = not_listed_text(listed.entries, language)
    logger.info("global_slot_pick kind=%s position=%s size=%d", pick.kind, pick.position, pick.size)

    try:
        version = await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc

    request.state.global_reply_fixed = True
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await GlobalTurnAdapter(memory=memory).remember_exchange(
                trusted_session_id=payload.session_id, context=updated, user_message=payload.message, assistant_reply=reply,
            )
        except Exception:
            logger.exception("global_conversation_history_write_failed")

    return GlobalChatResponse(
        session_id=payload.session_id,
        action="clarify",
        reply=reply,
        providers=[],
        applied_filters=["provider_id"],
        pending_filters=pending,
        selected_provider=updated.selected_provider.model_dump(mode="json") if updated.selected_provider else None,
        selection=selection_payload(selection),
        slot_choices=slots_payload(listed) if updated.selected_option_id is None else [],
        selected_slot=selected_slot_payload(updated),
    )
