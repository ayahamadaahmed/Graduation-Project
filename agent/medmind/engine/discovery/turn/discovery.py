"""
The search steps: the provider discovery turn, the places shown and kept, information answers, a search elsewhere.

Folder 07B-2: moved here unchanged from app/api/routers/global_ai.py (see docs/FOLDER_07B2_GLOBAL_ENGINE.md).
"""
from __future__ import annotations

import logging
import time
from typing import Any
from medmind.engine.discovery.planning.changes import (
    clear_names,
    cleared_note,
    discovery_changes,
    effective_plan,
    prepare_discovery_context,
    starts_new_search,
)
from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan
from medmind.engine.discovery.replies.discovery import describe_providers, lab_list_closing, no_results_reply, providers_found_reply, widening
from medmind.engine.discovery.replies.doctor import conversation_language
from medmind.engine.discovery.session.adapter import GlobalSearchPatch
from medmind.engine.discovery.session.context import GlobalDiscoveryContext, GlobalSearchCriteria
from medmind.engine.discovery.turn.api import GlobalChatRequest, GlobalChatResponse
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.engine.discovery.turn.ports import TurnRequest

logger = logging.getLogger(__name__)


def index_doctors_for_preview(
    doctors: list[dict[str, Any]],
) -> dict[tuple[str, str], dict[str, Any]]:
    """
    Index doctors by provider AND doctor ID.

    Different providers must never share
    discovery context accidentally.
    """

    indexed = {}

    for doctor in doctors:
        provider_id = doctor.get("provider_id")
        doctor_id = doctor.get("doctor_id")

        if (
            not isinstance(provider_id, str)
            or not provider_id
            or not isinstance(doctor_id, str)
            or not doctor_id
        ):
            continue

        key = (provider_id, doctor_id)

        if key in indexed:
            raise ValueError(
                "Duplicate doctor identity in discovery."
            )

        indexed[key] = doctor

    return indexed


async def provider_discovery_turn(
    *,
    request,
    payload,
    plan,
    stored_context,
    version,
    store,
    adapter,
    service,
    planner_ms: float,
    started: float,
    notes: dict,
) -> GlobalChatResponse:
    """
    One turn of a remembered provider search (hospitals, clinics,
    medical centers, laboratories).

    The values the patient sets replace the old ones; the filters the
    patient clears are removed; everything else is kept. The state is
    saved only after the search succeeded, so a failed turn leaves the
    conversation as it was.
    """

    language = conversation_language(
        payload.message,
        getattr(stored_context, "conversation_language", None),
    )

    # A message that starts a different search must not inherit the sector, place or service of the old one.
    new_search = starts_new_search(plan, stored_context)

    context = prepare_discovery_context(
        payload.session_id,
        stored_context,
        reset=new_search,
    )

    # Stage 3C: a provider search shows a NEW list, so a provider chosen from the previous one no longer scopes anything
    if context.selected_provider is not None or context.criteria.provider_id is not None:
        context.update_criteria(provider_id=None)
        context.selected_provider = None
    # Stage 3D: and the services shown inside it are no longer the patient's list
    context.displayed_services = None
    context.service_terms = ()

    changes = discovery_changes(plan)

    if changes:
        context = adapter.apply_update(
            context=context,
            patch=GlobalSearchPatch(**changes),
        )

    criteria = context.criteria

    discovery_started = time.perf_counter()

    try:
        result = await service.search_plan(
            effective_plan(plan, criteria),
            criteria=criteria,
        )

    except TurnRefused:
        raise

    except Exception as exc:
        logger.exception("global_ai_discovery_failed")

        raise TurnRefused(
            status_code=503,
            detail="Global discovery unavailable.",
        ) from exc

    if context.shown_before:                                        # "الباقي": the places not shown yet
        from medmind.engine.discovery.turn.choices import without_left_places

        result = without_left_places(result, context.shown_before)

    discovery_ms = (
        time.perf_counter() - discovery_started
    ) * 1000

    context.conversation_language = language

    try:
        await store.save_global_context(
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

    described = describe_providers(
        language,
        org_types=criteria.org_types,
        sector_type=criteria.sector_type,
        location=criteria.location,
        service_query=criteria.service_query,
    )

    if result.providers:
        reply = providers_found_reply(
            language,
            result.providers,
            described,
            incomplete=(
                "service_results_incomplete"
                in result.pending_filters
            ),
            rest=bool(context.shown_before),
        )

    else:
        offered = widening(result.relaxed_matches)
        if offered:
            request.state.global_waiting_for = "widen:" + offered[0]
        reply = no_results_reply(
            language,
            described,
            result.relaxed_matches,
        )

    request.state.global_reply_fixed = True                # which places there are is the server's own list

    cleared = [] if new_search else list(clear_names(plan))

    notes["cleared"] = cleared
    notes["new_search"] = new_search and stored_context is not None

    reply = cleared_note(language, cleared) + reply

    try:
        await adapter.remember_exchange(
            trusted_session_id=payload.session_id,
            context=context,
            user_message=payload.message,
            assistant_reply=reply,
        )

    except Exception:
        # The structured state is already committed.
        logger.exception(
            "global_conversation_history_write_failed"
        )

    logger.info(
        "global_ai_turn_timing "
        "planner_ms=%.2f "
        "discovery_ms=%.2f "
        "total_ms=%.2f "
        "search_ready=%s",
        planner_ms,
        discovery_ms,
        (time.perf_counter() - started) * 1000,
        True,
    )

    return GlobalChatResponse(
        session_id=payload.session_id,
        action="search",
        reply=reply,
        providers=result.providers,
        applied_filters=list(result.applied_filters),
        pending_filters=list(result.pending_filters),
        relaxed_matches=dict(result.relaxed_matches),
    )


class Elsewhere:
    def __init__(self, reply: str, result) -> None:
        self.reply, self.result = reply, result


async def search_elsewhere(*, service, context, left, language: str) -> Elsewhere:
    """
    Stage 3D: the patient leaves the chosen place with a known test or service ("لا، شوف معمل تاني"): the same providers' search
    (type, sector, place) for that test or service, the place just left excluded. ``context`` (already without the choice) gets the
    term as its test or service, so a choice from the new list looks it up there.
    """
    from medmind.engine.discovery.replies.doctor import display_name
    from medmind.engine.discovery.replies.services import leaving_terms, left_for_others

    terms = leaving_terms(left)
    entry = left.selected_provider
    left_id = left.criteria.provider_id or (entry.provider_id if entry is not None else None)
    lab = context.criteria.booking_type == "lab" or (entry is not None and entry.org_type == "diagnostic_lab")
    org_types = ["diagnostic_lab"] if lab else (
        [t for t in (getattr(context.criteria, "org_types", None) or ())] or ([entry.org_type] if entry is not None and entry.org_type
                                                                              else ["clinic", "hospital", "medical_center"])
    )
    if context.criteria.booking_type == "lab":
        context.update_criteria(lab_tests=tuple(terms))
    elif context.criteria.booking_type == "discovery" and len(terms) == 1:
        context.update_criteria(service_query=terms[0])

    plan = GlobalDiscoveryPlan(action="search", org_types=org_types)
    try:
        result = await service.search_offering(plan, context.criteria, terms=terms, exclude=str(left_id) if left_id else None)
    except TurnRefused:
        raise
    except Exception as exc:
        logger.exception("global_ai_discovery_failed")
        raise TurnRefused(status_code=503, detail="Global discovery unavailable.") from exc

    joined = "، ".join(terms) if language == "ar" else ", ".join(terms)
    place = display_name(entry.model_dump(mode="json"), language) if entry is not None else ("المكان ده" if language == "ar" else "that place")
    described = describe_providers(language, org_types=org_types, sector_type=context.criteria.sector_type,
                                   location=context.criteria.location, service_query=joined)
    if result.matching_providers:                          # a day is known: only the laboratories with a free time that day
        from medmind.engine.discovery.turn.in_place import labs_that_day

        if not result.providers:
            result.providers = list(result.later_providers)
        listing = labs_that_day(result, day=context.criteria.target_date, tests=joined, language=language,
                                in_these_hours=context.criteria.time_constraint is not None, only_this_day=context.criteria.date_only)
    elif result.providers:
        listing = providers_found_reply(language, result.providers, described,
                                        incomplete="service_results_incomplete" in result.pending_filters,
                                        closing=lab_list_closing(language) if lab else None)
    else:
        listing = no_results_reply(language, described, {})
    return Elsewhere(left_for_others(place, joined, language) + "\n" + listing, result)


async def provider_info_turn(*, ask, payload, request, stored_context, version, store, adapter, service,
                             places=None) -> GlobalChatResponse:
    """
    p50: one information answer (see medmind.engine.discovery.search.info). Read-only public catalog lookups; the reply is the server's own text built
    from them (never rewritten by the reply model, which could add a fact). Saved: the subject of the conversation and its language,
    compare-and-set on the version read; the criteria, the chosen place, the shown lists and every booking step stay exactly as they
    were. A failed lookup is a 503 that changed nothing.
    """
    from medmind.engine.discovery.session.context import ConversationSubject, SubjectProvider
    from medmind.engine.discovery.search.info import (
        SEVERAL_OK, Targets, compose_answer, find_by_name, no_place_text, resolve_targets, which_place_text,
    )

    language = conversation_language(payload.message, getattr(stored_context, "conversation_language", None))
    context = (
        stored_context.model_copy(deep=True)
        if stored_context is not None
        else GlobalDiscoveryContext(session_id=payload.session_id, criteria=GlobalSearchCriteria(booking_type="discovery"))
    )
    targets = resolve_targets(ask, payload.message, context) if places is None else Targets("places", list(places))

    backend = service
    answer = None
    try:
        if targets.kind == "unknown_name":
            connect = getattr(service, "connect", None)
            backend = await connect() if callable(connect) else service
            targets = await find_by_name(backend, ask.named if ask.named else payload.message)
            unknown = targets.kind == "none"
        else:
            unknown = False
        if targets.kind == "places" and len(targets.places) > 1 and ask.topic not in SEVERAL_OK:
            targets = Targets("which", targets.places)
        if targets.kind == "places":
            if backend is service:
                connect = getattr(service, "connect", None)
                backend = await connect() if callable(connect) else service
            answer = await compose_answer(backend, ask, targets.places, language, payload.message)
    except TurnRefused:
        raise
    except Exception as exc:
        logger.exception("global_ai_info_failed topic=%s", ask.topic)
        raise TurnRefused(status_code=503, detail="Global discovery unavailable.") from exc

    if answer is not None:
        reply = answer.text
        context.subject = ConversationSubject(
            entries=tuple(SubjectProvider(**place.stored()) for place in answer.places[:8]),
            topic=ask.topic, specialty=answer.specialty, specialty_id=answer.specialty_id,
        )
        info = {"topic": ask.topic, "provider_ids": [place.provider_id for place in answer.places], "complete": answer.complete}
        if answer.topic == "doctors":                 # increment 1: the verified ids behind the list (the same rows as the count)
            info.update(specialty_id=answer.specialty_id, doctor_ids=answer.doctor_ids)
    elif targets.kind == "which":
        reply, info = which_place_text(targets.places, language, ask.topic), {"topic": ask.topic, "provider_ids": [], "complete": False}
        context.subject = ConversationSubject(
            entries=tuple(SubjectProvider(**place.stored()) for place in targets.places[:8]),
            topic=ask.topic, specialty=ask.specialty, awaiting_choice=True,
        )
    else:
        reply, info = no_place_text(language, ask.topic, unknown), {"topic": ask.topic, "provider_ids": [], "complete": False}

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

    # categories and counts only: never the patient's words or a place name
    logger.info("global_info_answer topic=%s source=%s targets=%s places=%d complete=%s", ask.topic, ask.source, targets.kind,
                len(info["provider_ids"]), info["complete"])
    request.state.global_reply_fixed = True
    return GlobalChatResponse(session_id=payload.session_id, action="answer", reply=reply, providers=[], applied_filters=[],
                              pending_filters=[], info=info)


async def remember_displayed_providers(
    *,
    request: TurnRequest,
    payload: GlobalChatRequest,
    response: GlobalChatResponse,
) -> GlobalChatResponse:
    """
    Stage 3B: store the providers the FINAL reply showed (model or deterministic), in the order shown, in this session only.

    Only a search turn replaces the snapshot (an empty one when it showed no provider); a clarification turn leaves it alone, and a
    failed request never reaches this point. The write is a compare-and-set on the version just read: if another turn of the same
    session saved in between, nothing is written (that turn records its own list). Never raises: the reply is already final.
    """

    if response.action != "search":
        return response
    if getattr(request.state, "global_slots_shown", None) is not None:
        return response              # Stage 3F: the patient now reads the times; the provider list stays as it was

    store = getattr(request.app.state, "medmind_global_state_store", None)
    if store is None:
        return response

    from medmind.engine.discovery.choice.identity import build_displayed_providers
    from medmind.engine.discovery.turn.named import remember_doctors

    try:
        context, version = await store.get_global_context(session_id=payload.session_id)
        if context is None:
            return response

        llm_places = getattr(request.state, "global_reply_places", None) if response.reply_source == "llm" else None
        places, untracked = llm_places if llm_places is not None else (None, False)

        if llm_places is None:
            # p33: a deterministic reply carries the server's numbered list; it is stored as that list once the text is checked to
            # show every number in front of its own provider (otherwise the 3B reading of the text applies).
            from medmind.engine.discovery.replies.doctor import selection_ids
            from medmind.engine.discovery.choice.identity import numbered_list_is_shown

            dumped = response.model_dump(mode="json")
            numbered = [(pid, number) for number, pid in enumerate(selection_ids(dumped), start=1)]
            if numbered and numbered_list_is_shown(response.reply, numbered, dumped):
                places = numbered

        snapshot = build_displayed_providers(
            response=response.model_dump(mode="json"),
            places=places,
            untracked_name=untracked,
            source=response.reply_source,
            revision=context.revision,
            booking_type=context.criteria.booking_type,
            target_date=context.criteria.target_date,
            language=context.conversation_language,
        )

        context.displayed_providers = snapshot
        if response.doctors:                       # Folder 21 Gate 1: "دكتور سامر" next means one of these
            context.known_doctors = remember_doctors(context.known_doctors, response.doctors)
        context.subject = None                     # p50: "they" / "it" now refer to this newer list
        context.displayed_services = None          # Stage 3D: this newer list is the one the patient looks at now
        context.displayed_choices = None           # Stage 3E: so is it over a doctor / service / branch list
        context.last_list = "providers"
        await store.save_global_context(
            session_id=payload.session_id,
            context=context,
            expected_version=version,
        )

    except RuntimeError:
        logger.warning("global_displayed_providers_skipped reason=concurrent")
        return response

    except Exception as exc:  # noqa: BLE001 - the reply is final; the snapshot is only not stored
        logger.warning("global_displayed_providers_skipped reason=%s", type(exc).__name__)
        return response

    logger.info(
        "global_displayed_providers count=%d source=%s numbering=%s ordinal_safe=%s",
        len(snapshot.entries), snapshot.source, snapshot.numbering, snapshot.ordinal_safe,
    )

    return response.model_copy(
        update={
            "displayed_providers": [
                entry.model_dump(mode="json") for entry in snapshot.entries
            ],
        }
    )
