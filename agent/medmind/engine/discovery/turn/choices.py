"""
The steps that read and answer the patient's choice of a place, a service, a doctor or a branch.

Folder 07B-2: moved here unchanged from app/api/routers/global_ai.py (see docs/FOLDER_07B2_GLOBAL_ENGINE.md).
"""
from __future__ import annotations

import logging
from typing import Any
from medmind.engine.discovery.session.line import line_answer, line_of, only_here_text
from medmind.engine.discovery.replies.doctor import conversation_language
from medmind.engine.discovery.session.adapter import GlobalTurnAdapter
from medmind.engine.discovery.session.context import GlobalDiscoveryContext, GlobalSearchCriteria
from medmind.engine.discovery.turn.api import GlobalChatResponse
from medmind.engine.discovery.turn.common import (
    choice_language,
    choice_language_text,
    chosen_provider_name,
    lab_choice_step,
    lab_times_closing,
    offer_payload,
    remember_offer,
    reset_provider_choice,
)
from medmind.engine.discovery.turn.discovery import search_elsewhere
from medmind.engine.discovery.turn.outcomes import TurnRefused

logger = logging.getLogger(__name__)


async def provider_pick_turn(*, pick, payload, request, stored_context, version, store, service=None,
                             elsewhere_only: bool = False, only_place: bool = False) -> "GlobalChatResponse | None":
    """
    Stage 3C. A clarification about the list, or a choice from a provider or lab list: answered here with the server's fixed text and
    saved in this session (criteria.provider_id + selected_provider). Returns None when the turn goes on (a choice from a doctor list:
    the doctor search continues, scoped to the chosen provider). Nothing is booked and no database is written.
    """
    from medmind.engine.discovery.turn.in_place import as_it_was_shown
    from medmind.engine.discovery.replies.doctor import (
        display_name, selection_after_leaving, selection_clarification, selection_confirmation, selection_left, selection_next_question,
    )

    language = conversation_language(choice_language_text(payload.message, request, stored_context),
                               getattr(stored_context, "conversation_language", None))
    request.state.global_pick_language = language

    line = line_of(request)
    if line is not None and pick.kind == "left":
        return await line_answer(payload=payload, request=request, context=stored_context, version=version, store=store,
                                 reply=only_here_text(line, language), language=language)

    if pick.kind == "selected" and stored_context.criteria.booking_type == "doctor":
        request.state.global_provider_picked = pick.entry
        logger.info("global_provider_selected kind=doctor_list position=%s", pick.position)
        return None

    if pick.kind == "left" and stored_context.criteria.booking_type == "doctor" and not elsewhere_only:
        # "أي مكان" / "مكان تاني": the doctor search goes on everywhere else, with every other condition kept
        request.state.global_provider_left = True
        logger.info("global_provider_left kind=doctor")
        return None

    from medmind.engine.discovery.replies.services import leaving_terms

    services_shown = None
    offered = None
    service_pending: list[str] = []
    elsewhere = None
    booking = stored_context.criteria.booking_type

    if pick.kind in ("selected", "left"):
        context = stored_context.model_copy(deep=True)
        accepted = as_it_was_shown(pick, stored_context)              # shown with a time of another day: that day
        changes = {"target_date": pick.entry.available_date} if "date_text" in accepted else {"time_constraint": None} if accepted else {}
        context.update_criteria(provider_id=pick.entry.provider_id if pick.kind == "selected" else None, **changes)
        context.selected_provider = pick.entry if pick.kind == "selected" else None
        context.only_place = only_place
        context.conversation_language = language
        # Stage 3D: choosing from the list (or leaving the place) changes only the scope: the list the patient sees is still the list
        # of these conditions, so another place can be chosen from it ("طب الأول") instead of being called out of date
        shown = context.displayed_providers
        if shown is not None and shown.for_revision == stored_context.revision and context.revision != stored_context.revision:
            context.displayed_providers = shown.model_copy(update={"for_revision": context.revision})
        # Stage 3D: services shown inside another place are not the patient's list any more
        context.displayed_services = None
        context.service_terms = ()
        reset_provider_choice(context)                 # Stage 3E

        if pick.kind == "selected" and service is not None:
            # Stage 3D: the test (lab list) or service (provider list) the search was for is looked up inside the chosen place at once
            terms = choice_service_terms(stored_context.criteria, pick.entry)
            if terms:
                body, services_shown, service_pending, made, together = await scoped_service_answer(
                    service=service, context=context, terms=terms, list_all=False, language=language,
                )
                context.displayed_services = services_shown
                context.service_terms = tuple(terms)[:5] if made else ()
                offered = remember_offer(context, made)
                if services_shown is not None:
                    context.last_list = "services"
                    # Stage 3E: the one test found at the chosen lab: its branch next (one: confirmed; several: numbered)
                    together = together if pick.entry.org_type == "diagnostic_lab" else None
                    if made is None and len(services_shown.entries) == 1:
                        step = await lab_choice_step(service=service, context=context, services=services_shown.entries,
                                                     language=language, request=request)
                        if step is not None:
                            body = step
                    elif together is not None:
                        # L-3: several tests asked and each found once: all of them, together, then the branch (one list only)
                        step = await lab_choice_step(service=service, context=context, services=together, language=language,
                                                     request=request)
                        if step is not None:
                            body = step

        if pick.kind == "left" and service is not None and leaving_terms(stored_context):
            # Stage 3D: "معمل تاني" / "عايز نفس التحليل في مكان تاني": the same test or service, everywhere else
            elsewhere = await search_elsewhere(service=service, context=context, left=stored_context, language=language)

        try:
            await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
        except RuntimeError as exc:
            raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
    if pick.kind == "selected":
        reply = body if services_shown is not None or service_pending else selection_next_question(pick.entry, language)
        if display_name(pick.entry.model_dump(mode="json"), language) not in reply:        # the answer names the place itself, or it is confirmed first
            reply = selection_confirmation(pick.entry, language) + "\n" + reply
        selected = pick.entry.model_dump(mode="json")
        logger.info("global_provider_selected kind=%s_list position=%s services=%s", booking, pick.position,
                    len(services_shown.entries) if services_shown is not None else "-")
    elif pick.kind == "left" and elsewhere is not None:
        reply = elsewhere.reply
        selected = None
        logger.info("global_provider_left kind=%s elsewhere=%d", booking, len(elsewhere.result.providers))
    elif pick.kind == "left":
        reply = selection_left(language) + "\n" + selection_after_leaving(booking, language)
        selected = None
        logger.info("global_provider_left kind=%s", booking)
    else:
        context = stored_context
        reply = selection_clarification(pick.kind, language, candidates=pick.candidates, position=pick.position, size=pick.size,
                                        entry=pick.entry)
        selected = None
        if pick.kind == "stale":                                    # it asks whether to search again
            request.state.global_waiting_for = "search_again"
        logger.info("global_provider_selection_clarified kind=%s", pick.kind)

    request.state.global_reply_fixed = True

    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await GlobalTurnAdapter(memory=memory).remember_exchange(
                trusted_session_id=payload.session_id, context=context, user_message=payload.message, assistant_reply=reply,
            )
        except Exception:
            logger.exception("global_conversation_history_write_failed")

    if elsewhere is not None:
        return GlobalChatResponse(
            session_id=payload.session_id,
            action="search",
            reply=reply,
            providers=elsewhere.result.providers,
            applied_filters=list(elsewhere.result.applied_filters),
            pending_filters=list(elsewhere.result.pending_filters) + ["availability"],
        )

    from medmind.engine.discovery.choice.providers import choices_payload, selection_payload

    return GlobalChatResponse(
        session_id=payload.session_id,
        action="clarify",
        reply=reply,
        providers=[],
        applied_filters=["provider_id", "service_query"] if services_shown is not None or service_pending else [],
        pending_filters=service_pending if selected is not None else [] if pick.kind == "left" else ["provider_choice"],
        selected_provider=selected,
        services=[entry.model_dump(mode="json") for entry in services_shown.entries] if services_shown is not None else [],
        offer=offer_payload(offered),
        choices=choices_payload(getattr(context, "displayed_choices", None)) if pick.kind == "selected" else [],
        selection=selection_payload(getattr(context, "provider_selection", None)) if pick.kind == "selected" else None,
    )


# ============================================================================================ Stage 3D: services of the chosen provider
def choice_service_terms(criteria, entry) -> tuple[str, ...]:
    """The tests of a lab search (a lab chosen) or the service of a provider search (a provider chosen): looked up there at once."""
    from medmind.engine.discovery.replies.services import MAX_TERMS

    if criteria.booking_type == "lab" and entry.org_type == "diagnostic_lab":
        tests = tuple(str(t).strip() for t in criteria.lab_tests if str(t).strip())[:MAX_TERMS]
        return tests or ((criteria.service_query,) if criteria.service_query else ())
    if criteria.booking_type == "discovery" and criteria.service_query:
        return (criteria.service_query,)
    return ()


async def scoped_service_answer(*, service, context, terms, list_all: bool, language: str, price: bool = False):
    """
    Stage 3D: (reply, DisplayedServices or None, pending conditions, the offer made, and (L-3) the tests to take together or None)
    for the services of the provider chosen in ``context``.

    The lookup is the provider-scoped public catalog search (SQL-scoped by provider_id; rows of any other provider fail closed). When
    a single term is not found there, the number of OTHER providers offering it (same type, sector and place) is counted; that count
    is left out, never guessed, when it cannot be made.
    """
    from medmind.engine.discovery.replies.doctor import display_name
    from medmind.engine.discovery.replies.services import build_displayed_services, scoped_reply

    entry = context.selected_provider
    place = display_name(entry.model_dump(mode="json"), language)
    try:
        lookups = await service.provider_services(provider_id=str(entry.provider_id), terms=() if list_all else tuple(terms))
    except TurnRefused:
        raise
    except Exception as exc:
        logger.exception("global_provider_services_failed")
        raise TurnRefused(status_code=503, detail="Global discovery unavailable.") from exc

    others = {}
    if not list_all and len(lookups) == 1 and not lookups[0].rows and lookups[0].term:
        org_types = (entry.org_type,) if entry.org_type else tuple(getattr(context.criteria, "org_types", ()) or ())
        try:
            others[lookups[0].term] = await service.other_offerers(
                lookups[0].term, sector_type=context.criteria.sector_type, location=context.criteria.location,
                org_types=org_types, exclude=str(entry.provider_id),
            )
        except Exception:      # noqa: BLE001 - the count is only left out
            logger.warning("global_other_offerers_skipped")

    reply, shown, question = scoped_reply(place=place, org_type=entry.org_type, lookups=lookups, language=language,
                                          list_all=list_all, others=others, price=price)
    incomplete = any(lookup.incomplete for lookup in lookups)
    snapshot = build_displayed_services(
        provider_id=str(entry.provider_id), rows=shown, query=None if list_all or len(lookups) != 1 else lookups[0].term,
        incomplete=incomplete, language=language,
    ) if shown else None
    pending = ["service_price", "availability"]
    if len(shown) > 1 and not list_all:
        pending.append("service_choice")
    if incomplete or (snapshot is not None and snapshot.incomplete):
        pending.append("service_results_incomplete")
    if price:
        pending.append("price_not_verified")
    logger.info("global_provider_services kind=%s terms=%d found=%d shown=%d others=%s offer=%s", "list" if list_all else "term",
                len(terms), sum(len(lookup.rows) for lookup in lookups), len(shown), "counted" if others else "-", bool(question))
    made = None
    if question:
        # Stage 3D final: the offer the reply ends with ("ممكن أعرضهملك؟"); the places it named are verified rows of other providers
        named = list((others.get(lookups[0].term) or (None, False, ()))[2])[:5]
        made = {"kind": "service_elsewhere", "question": question, "term": lookups[0].term,
                "alternatives": [place["provider_id"] for place in named]}
    return reply, snapshot, pending, made, tests_found_once(snapshot, lookups, made, list_all)


def tests_found_once(snapshot, lookups, made, list_all: bool = False) -> tuple | None:
    """
    L-3 (multi-test): the tests to book together, when the patient asked for SEVERAL (2 to 5) and the chosen laboratory's catalog
    search found exactly ONE test for each of them. Several asked names may be one test (p105, live 16:0x: «وظائف الكبد» and «وظائف
    الكلى» are both «وظائف الكبد والكلى»): the tests are the distinct ones found, 2 to 5 of them. Anything else (a name with no or
    several matches, a capped search, an offer of another place) is None: the patient picks from the list as before.
    """
    if list_all or made is not None or snapshot is None or snapshot.incomplete or not 2 <= len(lookups or ()) <= 5:
        return None
    if any(len(lookup.rows) != 1 or lookup.incomplete for lookup in lookups):
        return None
    ids = list(dict.fromkeys(str(lookup.rows[0]["service_id"]) for lookup in lookups))
    entries = tuple(e for e in snapshot.entries if str(e.service_id) in ids)
    return entries if 2 <= len(ids) <= 5 and len(entries) == len(ids) else None


async def provider_service_turn(*, terms, list_all: bool, payload, request, context, version, store, service,
                                language: str | None = None, price: bool = False) -> GlobalChatResponse:
    from medmind.engine.discovery.choice.providers import choices_payload, selection_payload

    """
    Stage 3D. A question about the chosen provider's services ("عندهم صورة دم؟", "وريني التحاليل اللي عندهم", "Do they offer CBC?"),
    answered with the server's fixed text from the provider-scoped catalog search. The provider stays chosen; the list of providers
    the patient saw stays as it was; the services shown are remembered for this session only. Nothing is booked or written.
    """
    language = language or conversation_language(payload.message, getattr(context, "conversation_language", None))
    reply, snapshot, pending, made, together = await scoped_service_answer(service=service, context=context, terms=terms,
                                                                          list_all=list_all,
                                                                language=language, price=price)
    updated = context.model_copy(deep=True)
    updated.displayed_services = snapshot
    if terms and not list_all:
        updated.service_terms = tuple(terms)[:5]
    updated.conversation_language = language
    offered = remember_offer(updated, made)
    if snapshot is not None:
        updated.last_list = "services"
    lab = updated.selected_provider is not None and updated.selected_provider.org_type == "diagnostic_lab"
    if lab and terms and not list_all:
        # Stage 3E: the one test found at the lab: its branch next. The same test asked again (a day said, for instance) keeps the
        # branch already chosen for it; another test starts the choice again.
        from medmind.engine.discovery.choice.providers import advance, selection_is_current

        kept = updated.provider_selection if selection_is_current(updated) else None
        single = snapshot.entries[0].service_id if (made is None and snapshot is not None and len(snapshot.entries) == 1) else None
        found = (single,) if single is not None else (tuple(e.service_id for e in together) if together else None)
        if kept is not None and found is not None and kept.booking_type == "lab" and kept.service_ids == found \
                and kept.branch_source == "patient":
            from medmind.engine.discovery.replies.doctor import display_name

            step = advance(kept, language=language, place=display_name(updated.selected_provider.model_dump(mode="json"), language))
            updated.provider_selection = step.selection
            if step.shown is not None:
                updated.displayed_choices, updated.last_list, updated.displayed_services = step.shown, "choices", None
            step_reply = step.reply
            if step.done:                                              # Stage 3F-lab: the day said now: that branch's times
                step_reply = await lab_times_closing(request=request, service=service, context=updated, selection=step.selection,
                                                     reply=step.reply, language=language)
            reply = step_reply
        else:
            updated.provider_selection, updated.displayed_choices = None, None
            if single is not None:
                step = await lab_choice_step(service=service, context=updated, services=snapshot.entries, language=language,
                                             request=request)
                if step is not None:
                    reply = step
            elif together is not None:
                step = await lab_choice_step(service=service, context=updated, services=together, language=language, request=request)
                if step is not None:
                    reply = step
    try:
        await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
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
        applied_filters=["provider_id", *(["service_query"] if terms and not list_all else [])],
        pending_filters=pending,
        selected_provider=updated.selected_provider.model_dump(mode="json"),
        services=[entry.model_dump(mode="json") for entry in snapshot.entries] if snapshot is not None else [],
        offer=offer_payload(offered),
        choices=choices_payload(updated.displayed_choices) if updated.last_list == "choices" else [],
        selection=selection_payload(updated.provider_selection),
    )


async def offer_declined_turn(*, offer, payload, request, context, version, store) -> GlobalChatResponse:
    """The patient keeps the chosen place ("لا", "خليك في نفس المستشفى"): nothing is searched or changed (the offer is dropped)."""
    from medmind.engine.discovery.replies.doctor import display_name
    from medmind.engine.discovery.replies.receptionist import offer_declined_reply

    language = conversation_language(payload.message, getattr(context, "conversation_language", None))
    entry = context.selected_provider
    reply = offer_declined_reply(kind=offer.kind, place=display_name(entry.model_dump(mode="json"), language), language=language,
                                 lab=entry.org_type == "diagnostic_lab")
    try:
        await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc

    request.state.global_reply_fixed = True
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await GlobalTurnAdapter(memory=memory).remember_exchange(
                trusted_session_id=payload.session_id, context=context, user_message=payload.message, assistant_reply=reply,
            )
        except Exception:
            logger.exception("global_conversation_history_write_failed")
    logger.info("global_offer_declined kind=%s", offer.kind)
    return GlobalChatResponse(
        session_id=payload.session_id,
        action="clarify",
        reply=reply,
        providers=[],
        applied_filters=[],
        pending_filters=[],
        selected_provider=entry.model_dump(mode="json"),
    )


async def service_pick_turn(*, pick, payload, request, context, version, store, service=None) -> GlobalChatResponse:
    """Stage 3D: the answer to "أنهي واحد فيهم تقصده؟": that service of the chosen place, confirmed (nothing is booked or written).
    Stage 3E: it is the patient's explicit service (never overridden by a later automatic choice); at a lab, its branch is next."""
    from medmind.engine.discovery.replies.doctor import display_name
    from medmind.engine.discovery.choice.providers import choices_payload, selection_payload
    from medmind.engine.discovery.choice.slots import slots_payload
    from medmind.engine.discovery.replies.services import service_pick_reply

    language = conversation_language(payload.message, getattr(context, "conversation_language", None))
    entry = context.selected_provider
    place = display_name(entry.model_dump(mode="json"), language)
    reply = service_pick_reply(pick.entry, place, language)
    updated = context.model_copy(deep=True)
    updated.service_terms = (pick.entry.service_name_ar if language == "ar" else pick.entry.service_name_en)[:100],
    updated.conversation_language = language
    updated.chosen_service = pick.entry
    updated.provider_selection, updated.displayed_choices = None, None
    if entry.org_type == "diagnostic_lab":
        step = await lab_choice_step(service=service, context=updated, services=(pick.entry,), language=language, request=request)
        if step is not None:
            reply = step
    else:                                                              # a service of a hospital, clinic or center is booked with its doctor: the day next
        updated.update_criteria(booking_type="doctor", service_query=(pick.entry.service_name_ar or pick.entry.service_name_en)[:100])
        updated.last_list = None
    asks_day = entry.org_type != "diagnostic_lab"
    try:
        await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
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
    logger.info("global_provider_service_chosen position=%s size=%s", pick.position, pick.size)

    return GlobalChatResponse(
        session_id=payload.session_id,
        action="clarify",
        reply=reply,
        providers=[],
        applied_filters=["provider_id", "service_query"],
        pending_filters=["target_date"] if asks_day else ["service_price", "availability", "booking_not_available"],
        selected_provider=entry.model_dump(mode="json"),
        services=[pick.entry.model_dump(mode="json")],
        choices=choices_payload(updated.displayed_choices) if updated.last_list == "choices" else [],
        slot_choices=slots_payload(updated.displayed_slots) if updated.last_list == "slots" else [],
        selection=selection_payload(updated.provider_selection),
    )


async def no_list_turn(*, payload, request) -> GlobalChatResponse:
    """P1-C. A pure list reference («التاني», "the second one") in a session that has shown no list yet: "which list?" (nothing is
    chosen, nothing is searched)."""
    from medmind.engine.discovery.replies.doctor import selection_clarification

    language = conversation_language(payload.message, None)
    reply = selection_clarification("no_list", language)
    request.state.global_reply_fixed = True
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await memory.add_user_message(session_id=payload.session_id, content=payload.message)
            await memory.add_assistant_message(session_id=payload.session_id, content=reply)
        except Exception:
            logger.exception("global_conversation_history_write_failed")
    logger.info("global_list_reference_without_list")
    return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=[],
                              pending_filters=["provider_choice"])


def choice_in_progress(context) -> bool:
    """A time is listed or picked but not booked: "cancel" without naming an existing appointment means this choice."""
    return context is not None and (context.selected_option_id is not None or context.displayed_slots is not None)


async def provider_choice_turn(*, pick, payload, request, context, version, store, service=None):
    """
    Stage 3E. The patient's answer to a numbered doctor / service / branch list inside the chosen provider (or "دكتور تاني" /
    "فرع تاني" / "خدمة تانية"): the selection is updated from the verified catalog it holds and the next step is asked in the server's
    fixed words. Returns (response, context, version); response None: a doctor's booking goes on with that day's search, which decides from
    the times read NOW what is still offered with this pick (turn.in_place). A laboratory's branch is answered here.
    """
    from medmind.engine.discovery.choice.providers import (
        ChoiceCatalogError, advance, ambiguous_text, apply_pick, choices_payload, declined_text, out_of_range_text, picked_text, restart_at,
        selection_payload,
    )

    language = choice_language(payload.message, pick, context)
    place = chosen_provider_name(context, language) or ""
    selection = context.provider_selection
    shown = context.displayed_choices
    updated = context.model_copy(deep=True)
    updated.conversation_language = language
    done = False
    listed_now = None                                          # the list this reply shows (None: no list in the reply)

    if selection.booking_type == "doctor" and (isinstance(pick, str) or pick.kind == "selected"):
        try:
            updated.provider_selection = restart_at(selection, pick) if isinstance(pick, str) else apply_pick(selection, pick.entry)
        except (ChoiceCatalogError, ValueError) as exc:
            logger.warning("global_choice_refused kind=%s reason=%s", shown.kind, type(exc).__name__)
            raise TurnRefused(status_code=409, detail="That choice is no longer available. Please choose again.") from exc
        logger.info("global_choice_%s kind=%s", "change" if isinstance(pick, str) else "selected", pick if isinstance(pick, str) else pick.entry.kind)
        updated.displayed_slots, updated.selected_option_id = None, None          # the times of another choice are never picked
        request.state.global_another_wanted = pick if isinstance(pick, str) else None
        try:
            version = await store.save_global_context(session_id=payload.session_id, context=updated, expected_version=version)
        except RuntimeError as exc:
            raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
        return None, updated, version

    if isinstance(pick, str):                                  # a laboratory's other branch
        step = advance(restart_at(selection, pick), place=place, language=language)
        reply, step_selection, step_shown, done = step.reply, step.selection, step.shown, step.done
        listed_now = step_shown
        logger.info("global_choice_change kind=%s", pick)
    elif pick.kind == "out_of_range":
        reply, step_selection, step_shown = out_of_range_text(shown.kind, pick.position, pick.size, language), selection, shown
    elif pick.kind == "ambiguous":
        reply, step_selection, step_shown = ambiguous_text(pick.candidates, language), selection, shown
    elif pick.kind == "declined":
        reply, step_selection, step_shown = declined_text(shown.kind, language), selection, shown
    elif pick.kind == "several":                                # P1-C: one focused question about the entries that fit
        from medmind.engine.discovery.choice.providers import several_text

        reply, step_selection, step_shown = several_text(shown.kind, pick.candidates, language, pick.excluded), selection, shown
        listed_now = shown
    elif pick.kind == "help":                                   # P1-C: unsure: the same list again, with help
        from medmind.engine.discovery.choice.providers import help_text

        reply, step_selection, step_shown = help_text(shown, language), selection, shown
        listed_now = shown
    else:
        try:
            chosen = apply_pick(selection, pick.entry)
        except (ChoiceCatalogError, ValueError) as exc:
            logger.warning("global_choice_refused kind=%s reason=%s", shown.kind, type(exc).__name__)
            raise TurnRefused(status_code=409, detail="That choice is no longer available. Please choose again.") from exc
        step = advance(chosen, place=place, language=language, said=[picked_text(pick.entry, language)], picked=pick.entry.kind)
        reply, step_selection, step_shown, done = step.reply, step.selection, step.shown, step.done
        listed_now = step_shown
        logger.info("global_choice_selected kind=%s position=%s next=%s", shown.kind, pick.position,
                    step.shown.kind if step.shown else ("done" if step.done else "-"))

    updated.provider_selection = step_selection
    if updated.displayed_slots is not None and step_selection != context.provider_selection:
        # Stage 3F: another doctor, service or branch: the times shown for the old one are never picked
        updated.displayed_slots, updated.selected_option_id = None, None
    if step_shown is not None:
        updated.displayed_choices = step_shown
        updated.last_list = "choices"
        updated.displayed_services = None
    if done and step_selection.booking_type == "lab" and service is not None:
        # Stage 3F-lab: the laboratory's branch chosen now: that branch's real times on the day (or the day is asked)
        reply = await lab_times_closing(request=request, service=service, context=updated, selection=step_selection, reply=reply,
                                        language=language)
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

    pending = ["booking_not_available"] + (["availability"] if step_selection.booking_type == "doctor" else ["lab_availability_not_supported"])
    if step_shown is not None and not done:
        pending.insert(0, f"{step_shown.kind}_choice")
    return GlobalChatResponse(
        session_id=payload.session_id,
        action="clarify",
        reply=reply,
        providers=[],
        applied_filters=["provider_id"],
        pending_filters=pending,
        selected_provider=updated.selected_provider.model_dump(mode="json") if updated.selected_provider else None,
        choices=choices_payload(listed_now),
        selection=selection_payload(step_selection),
    ), updated, version


def without_left_places(result, left) -> Any:
    """p103: the search result without the places the patient left with «مكان تاني» (providers, doctors, slots, summaries)."""
    import dataclasses

    gone = {str(p).lower() for p in left}

    def keep(rows, key):
        return [row for row in rows if str(row.get(key, "")).lower() not in gone]

    return dataclasses.replace(
        result, providers=keep(result.providers, "id"), doctors=keep(result.doctors, "provider_id"), slots=keep(result.slots, "provider_id"),
        provider_summaries=keep(result.provider_summaries, "provider_id"), later_doctors=keep(result.later_doctors, "provider_id"),
        alternative_places=keep(result.alternative_places, "provider_id"))


async def times_unclear_turn(*, payload, request, stored_context, version, store, adapter, text_for) -> GlobalChatResponse:
    """Stabilization increment 3: "ايه مواعيد <place>" with no booking and no day: opening hours or appointment times? (asked once)."""
    from medmind.engine.discovery.search.info import resolve_targets, InfoAsk

    language = conversation_language(payload.message, getattr(stored_context, "conversation_language", None))
    targets = resolve_targets(InfoAsk(topic="working_hours"), payload.message, stored_context) if stored_context is not None else None
    place = targets.places[0].label(language) if targets is not None and targets.kind == "places" and len(targets.places) == 1 else None
    reply = text_for(place, language)
    context = (stored_context.model_copy(deep=True) if stored_context is not None
               else GlobalDiscoveryContext(session_id=payload.session_id, criteria=GlobalSearchCriteria(booking_type="discovery")))
    context.conversation_language = language
    try:
        await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
    if adapter is not None:
        try:
            await adapter.remember_exchange(trusted_session_id=payload.session_id, context=context, user_message=payload.message,
                                            assistant_reply=reply)
        except Exception:
            logger.exception("global_conversation_history_write_failed")
    request.state.global_reply_fixed = True
    return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=[],
                              pending_filters=[])
