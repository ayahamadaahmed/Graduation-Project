"""Folder 21, Gate 1: a doctor or a place the patient names in the Global conversation, whether or not a list was shown before.

The planner only quotes the patient's words. Here those words are cleaned (a title is not a name, "مستشفى ..." is not a doctor), matched
against the verified public catalog (medmind.engine.discovery.search.names) and turned into the server's own ids. One place that fits
is chosen and said back to the patient; several, or one that fits only approximately, are asked about; none is said plainly. Choosing
only scopes the next read-only search: nothing is reserved or booked, and no provider's booking service is contacted.
"""
from __future__ import annotations

import logging
from typing import Any, Mapping, Sequence

from medmind.engine.discovery.choice.identity import (
    DOCTOR_PROVIDER_TYPES, ProviderPick, reference_is_in_message, refers_to_chosen_place, resolve_provider_reference,
)
from medmind.engine.discovery.planning.planner import DOCTOR_ORG_TYPES, LAB_ORG_TYPES, GlobalDiscoveryPlan
from medmind.engine.discovery.replies.doctor import conversation_language, selection_clarification
from medmind.engine.discovery.search.names import (
    PlaceMatch, area_words, doctors_named, find_place, has_kind_word, has_title, is_an_area, names_a_person, names_a_place, quoted_place, without_title,
)
from medmind.engine.discovery.session.adapter import GlobalTurnAdapter
from medmind.engine.discovery.session.carry import known_records, starts_over
from medmind.engine.discovery.session.context import (
    DisplayedProvider, DisplayedProviders, GlobalDiscoveryContext, GlobalSearchCriteria, KnownDoctor,
)
from medmind.engine.discovery.turn.api import GlobalChatResponse
from medmind.engine.discovery.turn.common import choice_language_text
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.entity_resolution.normalize import normalize
from medmind.entity_resolution.references import number_reference

logger = logging.getLogger(__name__)


# ================================================================================================ what the planner quoted
def clean_names(plan: Any, message: str, context: Any) -> Any:
    """
    The plan with the names in the right field: a doctor's name without its title; "مستشفى النخيل" given as a doctor or an area becomes
    the place reference; "دكتور سامر" (or a doctor this conversation found) given as a place reference becomes the doctor. Information
    questions keep their reference. "من الأول" / "start over" is a new search, whatever the planner said.
    """
    if not hasattr(plan, "model_copy"):
        return plan
    update: dict[str, Any] = {}
    doctor, reference, location = plan.doctor_name, plan.provider_reference, plan.location
    if doctor and has_kind_word(doctor) and names_a_place(doctor):
        doctor, reference = None, reference or doctor
    if location and has_kind_word(location) and names_a_place(location) and not is_an_area(location):
        location, reference = None, reference or location
    if reference and plan.info_topic is None and plan.manage is None and doctor is None and not has_kind_word(reference):
        if number_reference(normalize(reference), 1)[0] is None and _is_a_doctor(reference, context):
            doctor, reference = reference, None
            if plan.action == "clarify":
                update.update(action="search", org_types=list(DOCTOR_ORG_TYPES))
            update["booking_type"] = "doctor"
            logger.info("global_reference_is_a_doctor")
    doctor = without_title(doctor)
    if starts_over(message) and plan.search_scope != "new":
        update["search_scope"] = "new"
    for name, value in (("doctor_name", doctor), ("provider_reference", reference), ("location", location)):
        if value != getattr(plan, name):
            update[name] = value
    return plan.model_copy(update=update) if update else plan


def _is_a_doctor(reference: str, context: Any) -> bool:
    """A title in front of a name ("دكتور جلدية هناك" has a title and no name), or a doctor of this conversation - unless the words
    are the whole name of a place the patient was shown."""
    if has_title(reference):
        return names_a_person(without_title(reference))
    if context is None:
        return False
    shown = getattr(context, "displayed_providers", None)
    if shown is not None:
        place = resolve_provider_reference(reference, [e.model_dump(mode="json") for e in shown.entries])
        if place.status == "resolved" and place.whole_name:
            return False
    return bool(doctors_named(reference, known_records(getattr(context, "known_doctors", ()))))


# ================================================================================================ the doctor
async def named_doctor(plan: Any, context: Any, service: Any, language: str) -> dict[str, Any] | None:
    """
    The ONE catalog doctor the message names, when that can be known: among the doctors this conversation found, else (only when other
    conditions of an earlier search are still there and could hide him) in the whole public catalog. {"doctor_id", "doctor_name"} or
    None; a failed read is None: the ordinary search goes on.
    """
    name = getattr(plan, "doctor_name", None)
    if not name:
        return None
    criteria = context.criteria
    found = doctors_named(name, known_records(context.known_doctors))
    if len(found) > 1 and criteria.provider_id is not None:
        found = [d for d in found if str(d["provider_id"]) == str(criteria.provider_id)] or found
    earlier = any((criteria.specialty, criteria.service_query, criteria.location, criteria.sector_type, criteria.org_types))
    if not found and earlier and not getattr(plan, "specialty", None) and callable(getattr(service, "doctors_called", None)):
        try:
            rows = await service.doctors_called(name)
        except TurnRefused:
            raise
        except Exception as exc:  # noqa: BLE001 - only a help for the search below, which reports its own failure
            logger.warning("global_named_doctor_skipped reason=%s", type(exc).__name__)
            return None
        found = doctors_named(name, rows)
    if len(found) != 1:
        return None
    one = found[0]
    official = without_title((one.get("doctor_name_ar") if language == "ar" else None) or one.get("doctor_name_en") or one.get("doctor_name_ar"))
    logger.info("global_named_doctor kind=one")
    return {"doctor_id": str(one["doctor_id"]), "doctor_name": official or name} if official else None


def remember_doctors(known: Sequence[KnownDoctor], doctors: Sequence[Mapping[str, Any]], *, limit: int = 60) -> tuple[KnownDoctor, ...]:
    """The doctors of this turn's verified results in front of those known before, each once."""
    fresh = []
    for d in doctors:
        try:
            fresh.append(KnownDoctor(
                doctor_id=d["doctor_id"], provider_id=d["provider_id"], doctor_name_ar=str(d.get("doctor_name_ar") or "")[:400],
                doctor_name_en=str(d.get("doctor_name_en") or "")[:400], specialty_name_ar=(d.get("specialty_name_ar") or None),
                specialty_name_en=(d.get("specialty_name_en") or None)))
        except (KeyError, ValueError):
            continue
    seen: set[str] = set()
    kept = [k for k in (*fresh, *known) if not (str(k.doctor_id) in seen or seen.add(str(k.doctor_id)))]
    return tuple(kept[:limit])


# ================================================================================================ the place
def entry_of(row: Mapping[str, Any], *, position: int = 1, numbered: bool = False) -> DisplayedProvider:
    """A verified public provider row as the session's own record of a place."""
    return DisplayedProvider(
        position=position, shown_number=position if numbered else None, provider_id=row["id"],
        provider_name=" ".join(str(row["name"]).split())[:400],
        provider_name_ar=(" ".join(str(row["name_ar"]).split())[:400] or None) if row.get("name_ar") else None,
        org_type=row.get("org_type") if row.get("org_type") in (*DOCTOR_PROVIDER_TYPES, "diagnostic_lab") else None,
        sector_type=row.get("sector_type") if row.get("sector_type") in ("public", "private") else None,
    )


def _by_name(pick: ProviderPick, text: str) -> bool:
    return pick.position is None and number_reference(normalize(text), max(pick.size, 1))[0] is None


def place_words(plan: Any, message: str, context: Any) -> tuple[str | None, bool]:
    """(the words that name a place to look up, whether the planner quoted them) - or (None, False): nothing to look up."""
    if getattr(plan, "info_topic", None) is not None or getattr(plan, "manage", None):
        return None, False
    reference = getattr(plan, "provider_reference", None)
    if reference and reference_is_in_message(reference, message):
        if context is not None and refers_to_chosen_place(reference, context):
            return None, False
        return (reference, True) if names_a_place(reference) else (None, False)
    return quoted_place(message), False


async def look_up(service: Any, text: str) -> PlaceMatch:
    try:
        return await find_place(service, text)
    except TurnRefused:
        raise
    except Exception as exc:
        logger.exception("global_named_place_failed")
        raise TurnRefused(status_code=503, detail="Global discovery unavailable.") from exc


async def named_place_turn(*, plan: Any, payload: Any, request: Any, stored_context: Any, version: int, store: Any, service: Any,
                           ) -> tuple[Any | None, Any]:
    """
    (an answer that ends the turn or None, the plan to go on with) for a place this message names. The list the patient was shown
    decides first (Stage 3C, unchanged); a name it does not hold is looked up in the public catalog.
    """
    from medmind.engine.discovery.turn.choices import provider_pick_turn

    words, quoted = place_words(plan, payload.message, stored_context)
    if words is None:
        return None, plan
    match = await look_up(service, words)
    logger.info("global_named_place kind=%s quoted=%s", match.kind, quoted)
    language = conversation_language(choice_language_text(payload.message, request, stored_context),
                                     getattr(stored_context, "conversation_language", None))
    if match.kind == "none":
        if is_an_area(words):                                 # "مستشفى الجيزة": a hospital in Giza, unless the plan says where already
            where = area_words(words) if quoted and plan.action == "search" and plan.location is None else plan.location
            return None, plan.model_copy(update={"provider_reference": None, "location": where})
        if not quoted:
            return None, plan                                  # words nobody called a place: read as before
        return await _question(PlaceMatch("none"), plan=plan, payload=payload, request=request, stored_context=stored_context,
                               version=version, store=store, language=language)
    if match.kind == "which":
        if not quoted:
            return None, plan
        return await _question(match, plan=plan, payload=payload, request=request, stored_context=stored_context, version=version,
                               store=store, language=language)

    entry = entry_of(match.rows[0])
    plan = _without_the_name(plan, match.rows[0])
    booking = getattr(stored_context, "criteria", None) and stored_context.criteria.booking_type
    laboratory = entry.org_type == "diagnostic_lab"
    doctor_wanted = plan.booking_type == "doctor" or bool(plan.specialty or plan.doctor_name)
    lab_wanted = plan.booking_type == "lab" or bool(plan.lab_tests)
    if (doctor_wanted and laboratory) or (lab_wanted and not laboratory):
        return await _question(PlaceMatch("wrong_type", match.rows), plan=plan, payload=payload, request=request,
                               stored_context=stored_context, version=version, store=store, language=language)

    goes_on = (booking == "lab") if laboratory else (booking == "doctor")
    when = any((plan.date_text, plan.time_text, plan.consultation_mode))
    if doctor_wanted or lab_wanted or when or (goes_on and booking == "doctor"):
        kind = "lab" if laboratory else "doctor"
        request.state.global_provider_picked = entry
        request.state.global_place_named = str(entry.provider_id)
        request.state.global_pick_language = language
        logger.info("global_provider_selected kind=catalog_name")
        return None, plan.model_copy(update={
            "action": "search", "booking_type": kind, "org_types": list(LAB_ORG_TYPES if laboratory else DOCTOR_ORG_TYPES),
            "search_scope": None if goes_on and plan.search_scope != "new" else plan.search_scope,
        })

    # only the place was named: it is chosen, and what is needed there is asked (or looked up, for a service already asked for)
    context = stored_context if goes_on or booking == "discovery" else GlobalDiscoveryContext(
        session_id=payload.session_id, criteria=GlobalSearchCriteria(booking_type="discovery"),
        conversation_language=language, known_doctors=getattr(stored_context, "known_doctors", ()), booked=getattr(stored_context, "booked", ()))
    if context.criteria.booking_type == "discovery":
        context = context.model_copy(update={"criteria": GlobalSearchCriteria(booking_type="discovery", service_query=plan.service_query)})
    return await provider_pick_turn(pick=ProviderPick("selected", entry=entry), payload=payload, request=request, stored_context=context,
                                    version=version, store=store, service=service), plan


def _without_the_name(plan: Any, row: Mapping[str, Any]) -> Any:
    """The words of the found place's name do not also filter by area, sector or kind of place."""
    own = set(normalize(f"{row.get('name') or ''} {row.get('name_ar') or ''}").split())
    location = getattr(plan, "location", None)
    update: dict[str, Any] = {"provider_reference": None, "sector_type": None}
    if location and set(normalize(location).split()) <= own:
        update["location"] = None
    return plan.model_copy(update=update)


async def _question(match: PlaceMatch, *, plan, payload, request, stored_context, version, store, language) -> tuple[Any | None, Any]:
    """The place could not be chosen: with a booking request in the same message its conditions are kept first (the question is asked
    at the end of the turn, see answer_place_question); otherwise it is asked at once."""
    request.state.global_place_question = match
    if plan.booking_type is not None and plan.action == "search":
        return None, plan.model_copy(update={"provider_reference": None})
    context = (stored_context.model_copy(deep=True) if stored_context is not None else GlobalDiscoveryContext(
        session_id=payload.session_id, criteria=GlobalSearchCriteria(booking_type="discovery")))
    context.conversation_language = language
    return await answer_place_question(payload=payload, request=request, context=context, version=version, store=store,
                                       language=language), plan


_NOT_FOUND = {"ar": "مش لاقي مكان بالاسم ده على MedMind. ممكن نكتب الاسم بشكل تاني، أو نقول «أي مكان» وندوّر في كل الأماكن.",
              "en": "I could not find a place with that name on MedMind. We can try the name written another way, or say \"any place\" to "
                    "search everywhere."}
_NOT_FOUND_ALONE = {"ar": "مش لاقي مكان بالاسم ده على MedMind. ممكن نكتب الاسم بشكل تاني، أو نقول التخصص أو التحليل المطلوب وندوّر عليه.",
                    "en": "I could not find a place with that name on MedMind. We can try the name written another way, or say which "
                          "specialty or test is needed and search for it."}
_LAB_FOR_A_DOCTOR = {"ar": "{name} معمل تحاليل، مش مكان كشف. أنهي مستشفى أو عيادة أو مركز طبي يناسب حضرتك؟ أو نقول «أي مكان».",
                     "en": "{name} is a laboratory, not a place for doctor visits. Which hospital, clinic or medical center suits you? Or "
                           "say \"any place\"."}
_PLACE_FOR_TESTS = {"ar": "{name} مش معمل تحاليل. أنهي معمل يناسب حضرتك؟ أو نقول «أي مكان».",
                    "en": "{name} is not a laboratory. Which laboratory suits you? Or say \"any place\"."}
_ONE_MAYBE = {"ar": "تقصد المكان ده؟ لو هو، ممكن نقول «1».\n", "en": "Do you mean this place? If so, just say \"1\".\n"}


async def answer_place_question(*, payload, request, context, version, store, language) -> GlobalChatResponse:
    """Asks which place is meant (the candidates become the numbered list the next message picks from) or says the name was not found."""
    from medmind.engine.discovery.replies.doctor import display_name

    match: PlaceMatch = request.state.global_place_question
    entries: tuple[DisplayedProvider, ...] = ()
    if match.kind == "which":
        entries = tuple(entry_of(row, position=i, numbered=True) for i, row in enumerate(match.rows, start=1))
        reply = selection_clarification("ambiguous", language, candidates=entries)
        if len(entries) == 1:
            reply = _ONE_MAYBE[language] + reply.split("\n", 1)[1]
        context.displayed_providers = DisplayedProviders(
            entries=entries, source="template", numbering="numbered", ordinal_safe=True, for_revision=context.revision,
            booking_type=context.criteria.booking_type, target_date=context.criteria.target_date, language=language)
        context.last_list = "providers"
        context.displayed_services = None
        context.displayed_choices = None
    elif match.kind == "wrong_type":
        row = match.rows[0]
        name = display_name(entry_of(row).model_dump(mode="json"), language)
        reply = (_LAB_FOR_A_DOCTOR if row.get("org_type") == "diagnostic_lab" else _PLACE_FOR_TESTS)[language].format(name=name)
    else:
        reply = (_NOT_FOUND if anything_to_search(context.criteria) else _NOT_FOUND_ALONE)[language]
    try:
        await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await GlobalTurnAdapter(memory=memory).remember_exchange(trusted_session_id=payload.session_id, context=context,
                                                                     user_message=payload.message, assistant_reply=reply)
        except Exception:
            logger.exception("global_conversation_history_write_failed")
    request.state.global_reply_fixed = True
    logger.info("global_named_place_question kind=%s candidates=%d", match.kind, len(entries))
    return GlobalChatResponse(
        session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=[], pending_filters=["provider_choice"],
        displayed_providers=[e.model_dump(mode="json") for e in entries])


def anything_to_search(criteria: Any) -> bool:
    """The request already says which doctor, specialty, service or test: it can be searched at every place."""
    return criteria.booking_type in ("doctor", "lab") and any(
        (criteria.specialty, criteria.doctor_name, criteria.service_query, criteria.lab_tests))


def any_place_plan(message: str, context: Any) -> GlobalDiscoveryPlan | None:
    """"أي مكان" as the answer to "which place?" with a request waiting: that search, everywhere. Every kind of place too: the reply
    promised all places, and "hospital" was a word of the NAME that was not found, not "hospitals only"."""
    from medmind.engine.discovery.choice.identity import leaves_chosen_provider

    pending = getattr(context, "pending_question", None)
    if (pending is None or pending.kind != "clarify" or "provider_choice" not in pending.about or pending.for_revision != context.revision
            or not leaves_chosen_provider(message) or not anything_to_search(context.criteria)):
        return None
    kind = context.criteria.booking_type
    if kind == "lab":
        return GlobalDiscoveryPlan(action="search", booking_type=kind, org_types=list(LAB_ORG_TYPES))
    return GlobalDiscoveryPlan(action="search", booking_type=kind, org_types=list(DOCTOR_ORG_TYPES), clear_filters=["org_types"])


# ================================================================================================ a name said right after a list
def said_by_name(pick: ProviderPick, message: str) -> bool:
    """A place named in full that the list shown does not hold, or that belongs to an older list or another kind of booking: its name
    is looked up in the catalog (named_place_turn). A number said about such a list is still answered from the list."""
    return pick.kind in ("not_found", "stale", "wrong_type") and _by_name(pick, message) and names_a_place(message)


def place_only_plan(message: str) -> GlobalDiscoveryPlan:
    """The plan of a message that is only a place's name: no model is needed to read it."""
    return GlobalDiscoveryPlan(action="clarify", provider_reference=" ".join(message.split())[:100])
