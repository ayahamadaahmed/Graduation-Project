"""Lists that are answers by themselves: the doctors of a specialty, the rest of a long list, and a medical service that several names fit or
that cannot be booked from here.

A list here says who and what exists. It never says that anybody is free: times are read once the day is known.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from typing import Any

from medmind.engine.discovery.planning.planner import GlobalDiscoveryPlan
from medmind.engine.discovery.planning.readiness import QUESTIONS
from medmind.engine.discovery.planning.procedures import DOCTOR_PLACES, Unbookable, WhichOne
from medmind.engine.discovery.replies.doctor import conversation_language, display_name
from medmind.engine.discovery.search.catalog_facts import identity, one_name_each
from medmind.engine.discovery.session.adapter import GlobalTurnAdapter
from medmind.engine.discovery.session.context import (AskedAbout, DisplayedDoctors, DisplayedProvider, GlobalDiscoveryContext, GlobalSearchCriteria, ListedDoctor)
from medmind.engine.discovery.turn.api import GlobalChatResponse
from medmind.engine.discovery.turn.outcomes import TurnRefused
from medmind.entity_resolution.lexicon import concept_terms
from medmind.entity_resolution.normalize import key

logger = logging.getLogger(__name__)

PAGE = 10
_DOCTORS = frozenset(key(w) for w in ("دكاترة", "الدكاترة", "دكاتره", "الدكاتره", "أطباء", "الأطباء", "doctors", "dkatra", "dakatra", "dkatret", "dakatret", "eldakatra",
                                      "dermatologists", "cardiologists", "dentists", "specialists"))
_MORE = frozenset(key(w) for w in ("الباقي", "باقي", "كمان", "المزيد", "غيرهم", "غيرها", "more", "rest", "others", "elba2y", "ba2y", "baqi", "kaman"))
_WITH_MORE = frozenset(key(w) for w in ("ال", "وريني", "اعرض", "هات", "قول", "شوف", "نشوف", "عايز", "عايزة", "ممكن", "لو", "سمحت", "من", "فضلك", "فيه", "في", "ايه", "إيه", "مين", "و",
                                        "طب", "طيب", "كلهم", "كلها", "تاني", "تانيين", "تانية", "الأماكن", "اماكن", "المستشفيات", "مستشفيات", "المعامل", "معامل", "العيادات",
                                        "عيادات", "المراكز", "مراكز", "الدكاترة", "دكاترة", "القايمة", "show", "me", "the", "see", "list", "any", "are", "there", "please",
                                        "hospitals", "labs", "doctors", "places", "clinics", "el", "wareny", "momken"))


def wants_more(message: str) -> bool:
    """The whole message asks for the rest of the list ("الباقي", "باقي المستشفيات", "كمان", "show me more")."""
    words = key(message).split()
    return 0 < len(words) <= 6 and any(w in _MORE for w in words) and all(w in _MORE or w in _WITH_MORE for w in words)


_KINDS = {"doctor": frozenset(key(w) for w in ("دكتور", "دكتورة", "الدكتور", "لدكتور", "طبيب", "كشف", "الكشف", "كشوفات", "doctor", "doc", "dr", "doktor", "dktor", "kashf")),
          "lab": frozenset(key(w) for w in ("تحاليل", "تحليل", "التحاليل", "التحليل", "لتحاليل", "لتحليل", "معمل", "المعمل", "lab", "laboratory", "test", "tests", "analysis",
                                            "ta7lil", "ta7alil", "tahalil", "t7alil", "t7lil", "ma3mal"))}
_WITH_KIND = frozenset(key(w) for w in ("عايز", "عايزة", "عاوز", "عاوزة", "محتاج", "محتاجة", "احجز", "أحجز", "نحجز", "حجز", "الحجز", "اعمل", "أعمل", "نعمل", "اكشف", "أكشف", "عند", "في", "مع",
                                        "طب", "طيب", "لا", "خلاص", "لو", "سمحت", "من", "فضلك", "ممكن", "ميعاد", "معاد", "i", "want", "need", "to", "a", "an", "the", "book", "for", "see",
                                        "with", "please", "lab", "blood", "3ayez", "3ayz", "3ayza", "3awz", "a3mel", "a7gez", "appointment", "ok", "okay", "no")) - {key("blood")}


# ------------------------------------------------------------------------------------------------ which laboratory test
_NOT_BLOOD = frozenset(key(w) for w in ("بول", "البول", "براز", "البراز", "مسحة", "مزرعة", "لعاب", "urine", "stool", "swab", "culture", "saliva", "semen"))
_BLOOD = frozenset(key(w) for w in ("دم", "الدم", "blood", "dam", "bloodwork"))
EXAMPLES, LABS_ASKED = 5, 10


async def which_test(*, service: Any, context: GlobalDiscoveryContext, message: str, language: str) -> tuple[str, bool]:
    """"تحليل دم" is a kind of test: the ones the laboratories' own catalogs hold, the most offered first, numbered. Said again: more of them.
    (reply, whether a list is shown: ``context`` then holds it). Nothing is named that the catalog does not have."""
    asked, again = QUESTIONS["lab_tests"]["ar" if language == "ar" else "en"], context.last_list == "service_names" and bool(context.service_options)
    criteria, before = context.criteria, context.service_options
    blood = bool(set(key(message).split()) & _BLOOD)
    try:
        if criteria.provider_id is not None:
            labs = [criteria.provider_id]
        else:
            labs = [row["id"] for row in await service.public_providers(org_type="diagnostic_lab") if criteria.sector_type in (None, row.get("sector_type"))]
        found = await asyncio.gather(*(service.provider_services(provider_id=lab) for lab in labs[:LABS_ASKED]), return_exceptions=True)
    except Exception as exc:  # noqa: BLE001 - then it is only asked
        logger.warning("global_test_examples_skipped reason=%s", type(exc).__name__)
        found = []
    offered: dict[str, int] = {}
    written: list[tuple[str, str]] = []
    for lookups in found:
        if isinstance(lookups, BaseException):
            continue
        for row in (row for lookup in lookups for row in lookup.rows):
            names = [str(row.get(n) or "") for n in ("service_name_ar", "service_name_en")]
            if row.get("service_type") != "diagnostic" or blood and set(key(" ".join(names)).split()) & _NOT_BLOOD:
                continue
            pair = tuple(" ".join(name.split()) for name in names)
            written.append(pair)
            offered[identity(*pair)] = offered.get(identity(*pair), 0) + 1
    called = {one: (en or ar) if language == "en" else (ar or en) for one, (ar, en) in one_name_each(written).items()}       # one line for one test
    names = [called[one] for one in sorted(offered, key=lambda one: (-offered[one], called[one]))]
    if not names:
        return asked, False
    shown = tuple(names[:10] if again and before == tuple(names[:EXAMPLES]) else names[:EXAMPLES])
    context.service_options, context.last_list = shown, "service_names"
    logger.info("global_test_examples shown=%d of=%d", len(shown), len(names))
    lines = [f"{n}. {name}" for n, name in enumerate(shown, start=1)]
    if len(shown) == 1:
        return f"المتاح عندنا {shown[0]}. ده المطلوب؟" if language == "ar" else f"We have {shown[0]}. Is that the one?", True
    if language == "ar":
        head = "التحاليل المتاحة:" if again else "فيه أكتر من نوع، زي:"
        return "\n".join([head, *lines, "أنهي تحليل فيهم؟ ولو غيرهم، اسم التحليل يكفي."]), True
    return "\n".join(["The tests we have:" if again else "There are several kinds, for example:", *lines, "Which one is it? For any other test, its name is enough."]), True


def only_a_kind(message: str, stored: GlobalDiscoveryContext | None) -> str | None:
    """"دكتور" or "تحاليل", the answer to "الحجز لدكتور ولا تحاليل؟" (or a change from one to the other), with nothing else said. None while a
    booking or a place is open: there the word belongs to that conversation."""
    words = key(message).split()
    if not 0 < len(words) <= 8 or (stored is not None and (stored.handoff is not None or stored.manage is not None or stored.selected_provider is not None)):
        return None
    kinds = [kind for kind, names in _KINDS.items() if any(w in names for w in words)]
    if len(kinds) != 1 or not all(w in _KINDS[kinds[0]] or w in _WITH_KIND for w in words):
        return None
    if stored is not None and stored.criteria.booking_type == kinds[0] and any(
            getattr(stored.criteria, name) for name in ("specialty", "doctor_name", "service_query", "lab_tests", "provider_id")):
        return None                                              # already looking for one: the search goes on
    return kinds[0]


async def kind_turn(kind: str, *, payload: Any, request: Any, stored: GlobalDiscoveryContext | None, version: int, store: Any, language: str,
                    service: Any) -> GlobalChatResponse:
    """The one thing that is needed next: which specialty, or which test. Nothing of another kind of booking is carried over."""
    context = _own(stored, payload.session_id)
    context.criteria = (GlobalSearchCriteria(booking_type="lab", org_types=("diagnostic_lab",)) if kind == "lab"
                        else GlobalSearchCriteria(booking_type="doctor", org_types=tuple(DOCTOR_PLACES)))
    context.revision += 1
    _no_list(context)
    context.displayed_providers = None
    logger.info("global_booking_kind_said kind=%s", kind)
    arabic = language == "ar"
    if kind == "lab":
        reply, listed = await which_test(service=service, context=context, message=payload.message, language=language)
        return await _answer(payload=payload, request=request, context=context, version=version, store=store, language=language, action="clarify", reply=reply,
                             waiting=["service_name"] if listed else ["lab_tests"])
    reply = "في أنهي تخصص؟" if arabic else "In which specialty?"
    return await _answer(payload=payload, request=request, context=context, version=version, store=store, language=language, action="clarify", reply=reply,
                         waiting=["search_target"])


def asks_for_doctors(plan: Any, message: str) -> bool:
    """"مين دكاترة الجلدية؟", "who are your cardiologists?": who they are, and no day, time, visit type, name or service."""
    if getattr(plan, "manage", None) or any(getattr(plan, name, None) for name in ("date_text", "time_text", "consultation_mode", "doctor_name", "service_query",
                                                                                   "lab_tests", "provider_reference")):
        return False
    return bool(set(key(message).split()) & _DOCTORS)


_WISHES = frozenset(key(w) for w in ("عايز", "عايزة", "عاوز", "عاوزة", "محتاج", "محتاجة", "احجز", "أحجز", "حجز", "want", "need", "book", "3ayez", "3ayz", "3ayza", "3awz", "3awza",
                                     "a7gez", "looking"))


def wishes(message: str) -> bool:
    return bool(set(key(message).split()) & _WISHES)


def specialty_said(plan: Any, message: str) -> str | None:
    """The planner's specialty, else a known specialty in the message, in the patient's own words."""
    if getattr(plan, "specialty", None):
        return plan.specialty
    words, keys = message.split(), key(message).split()
    if len(words) != len(keys):
        words = keys
    for forms in concept_terms("specialty").values():
        for form in forms:
            for start in range(len(keys) - len(form) + 1):
                if tuple(k.removeprefix("ال") for k in keys[start:start + len(form)]) == tuple(f.removeprefix("ال") for f in form):
                    return " ".join(words[start:start + len(form)]).strip("؟?!.،, ")
    return None


# ------------------------------------------------------------------------------------------------ saving an answer
async def _answer(*, payload: Any, request: Any, context: GlobalDiscoveryContext, version: int, store: Any, reply: str, language: str, waiting: Sequence[str] = (),
                  action: str = "answer", still_open: str | None = None) -> GlobalChatResponse:
    """``still_open``: the question of the open search, not shown under this reply but remembered with it, so that its answer is understood afterwards."""
    context.conversation_language = language
    try:
        await store.save_global_context(session_id=payload.session_id, context=context, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
    request.state.global_reply_fixed = True
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await GlobalTurnAdapter(memory=memory).remember_exchange(trusted_session_id=payload.session_id, context=context, user_message=payload.message,
                                                                     assistant_reply=f"{reply}\n{still_open}" if still_open else reply)
        except Exception:  # noqa: BLE001 - the answer does not depend on the history
            logger.exception("global_conversation_history_write_failed")
    return GlobalChatResponse(session_id=payload.session_id, action=action, reply=reply, providers=[], applied_filters=[], pending_filters=list(waiting))


def _own(stored: GlobalDiscoveryContext | None, session_id: str) -> GlobalDiscoveryContext:
    if stored is not None:
        return stored.model_copy(deep=True)
    return GlobalDiscoveryContext(session_id=session_id, criteria=GlobalSearchCriteria(booking_type="discovery"))


def _no_list(context: GlobalDiscoveryContext) -> None:
    """What was shown or chosen before belongs to another question."""
    context.displayed_choices = context.displayed_slots = context.displayed_days = context.displayed_services = context.displayed_doctors = None
    context.provider_selection = context.chosen_service = context.last_list = context.selected_option_id = None
    context.service_options = ()


# ------------------------------------------------------------------------------------------------ the doctors of a specialty
def doctors_text(shown: DisplayedDoctors, language: str, *, place: str | None, incomplete: bool) -> str:
    arabic = language == "ar"
    entries = shown.entries[shown.start:shown.start + PAGE]
    one_place = place is not None
    lines = [f"{n}. {d.name(language)}" + ("" if one_place else f" — {d.place_name(language)}") for n, d in enumerate(entries, start=shown.start + 1)]
    of = f" {shown.specialty}" if shown.specialty else ""
    if shown.start:
        head = "باقي الدكاترة:" if arabic else "The rest of the doctors:"
    elif arabic:
        head = f"دكاترة{of}{f' في {place}' if one_place else ''}:" if of else f"الدكاترة في {place}:"
    else:
        head = f"The{of} doctors{f' at {place}' if one_place else ''}:"
    left = len(shown.entries) - shown.start - len(entries)
    if left > 0:
        lines.append(f"وفيه كمان {left}، وممكن نعرضهم بكلمة «الباقي»." if arabic else f"{left} more: just say \"more\".")
    elif incomplete:
        lines.append("وممكن يكون فيه دكاترة تانيين مش ظاهرين هنا." if arabic else "There may be more doctors than shown here.")
    return "\n".join([head, *lines, "أنهي دكتور يناسب حضرتك؟" if arabic else "Which doctor would you like?"])


async def doctors_list_turn(*, plan: Any, payload: Any, request: Any, stored: GlobalDiscoveryContext | None, version: int, store: Any, service: Any,
                            language: str) -> GlobalChatResponse | GlobalDiscoveryPlan | None:
    """The doctors of the specialty (in the chosen place, sector and area). A plan: only one doctor, chosen at once. None: not for this."""
    specialty = specialty_said(plan, payload.message)
    old = stored.criteria if stored is not None and getattr(plan, "search_scope", None) != "new" else None
    chosen = stored.selected_provider if old is not None and stored.selected_provider is not None and old.provider_id is not None else None
    if chosen is not None and chosen.org_type == "diagnostic_lab":
        return None
    if specialty is None and chosen is None:
        context = _doctor_context(stored, payload.session_id, old, None)
        return await _answer(payload=payload, request=request, context=context, version=version, store=store, language=language, action="clarify",
                             reply="في أنهي تخصص؟" if language == "ar" else "In which specialty?", waiting=["search_target"])
    if old is not None and old.booking_type == "doctor" and old.target_date is not None and old.consultation_mode is not None:
        return None                                              # the day is known: who is free that day (the ordinary search)
    where = {name: getattr(plan, name, None) or (getattr(old, name, None) if old is not None and name not in (getattr(plan, "clear_filters", None) or ()) else None)
             for name in ("sector_type", "location")}
    try:
        found, incomplete = await service.doctors_of(specialty=specialty, provider_id=old.provider_id if chosen is not None else None, **where)
    except TurnRefused:
        raise
    except Exception as exc:
        logger.exception("global_doctor_list_failed")
        raise TurnRefused(status_code=503, detail="Global discovery unavailable.") from exc
    if not found:
        return None                                              # the ordinary search says what was not found, and which condition excluded it
    context = _doctor_context(stored, payload.session_id, old, specialty, **where)
    entries = tuple(listed_doctor(d) for d in found[:60])
    named = {(d.get("specialty_name_ar") if language == "ar" else d.get("specialty_name_en")) for d in found}
    context.displayed_doctors = DisplayedDoctors(entries=entries, specialty=specialty_label(named, specialty))
    context.last_list = "doctors"
    if len(entries) == 1:
        return await _only_doctor(entries[0], payload=payload, request=request, context=context, version=version, store=store, language=language)
    logger.info("global_doctor_list count=%d", len(entries))
    place = display_name(chosen.model_dump(mode="json"), language) if chosen is not None else None
    reply = doctors_text(context.displayed_doctors, language, place=place, incomplete=incomplete or len(found) > 60)
    return await _answer(payload=payload, request=request, context=context, version=version, store=store, reply=reply, language=language, waiting=["doctor_of_list"])


def specialty_label(names: set[Any], said: str | None) -> str | None:
    """The catalog's name when every doctor has the same one, else the patient's word."""
    names = {" ".join(str(n).split()) for n in names if n}
    return (next(iter(names)) if len(names) == 1 else said) if said else None


def _doctor_context(stored: Any, session_id: str, old: Any, specialty: str | None, **where: Any) -> GlobalDiscoveryContext:
    context = _own(stored, session_id)
    place = old.provider_id if old is not None and context.selected_provider is not None else None
    if place is None:
        context.selected_provider = None
    keep = {name: getattr(old, name) for name in ("target_date", "consultation_mode", "org_types") if old is not None and old.booking_type == "doctor"}
    context.criteria = GlobalSearchCriteria(booking_type="doctor", specialty=specialty, provider_id=place, **{k: v for k, v in where.items() if v}, **keep)
    context.revision += 1
    _no_list(context)
    context.displayed_providers = None
    return context


def listed_doctor(row: Mapping[str, Any]) -> ListedDoctor:
    return ListedDoctor(doctor_id=row["doctor_id"], provider_id=row["provider_id"], doctor_name_ar=row["doctor_name_ar"], doctor_name_en=row["doctor_name_en"],
                        provider_name=row["provider_name"], provider_name_ar=row.get("provider_name_ar") or None,
                        sector_type=row.get("sector_type") if row.get("sector_type") in ("public", "private") else None,
                        org_type=row.get("org_type") if row.get("org_type") in DOCTOR_PLACES else None)


def picked_doctor(request: Any, entry: ListedDoctor, language: str) -> GlobalDiscoveryPlan:
    """The doctor chosen from the list, with the place where he was listed: the search goes on for him alone."""
    request.state.global_doctor_picked = {"doctor_id": str(entry.doctor_id), "doctor_name": entry.plain_name()}
    request.state.global_provider_picked = DisplayedProvider(position=1, provider_id=entry.provider_id, provider_name=entry.provider_name,
                                                             provider_name_ar=entry.provider_name_ar, sector_type=entry.sector_type, org_type=entry.org_type)
    who, where = entry.name(language), entry.place_name(language)
    request.state.global_choice_note = f"تمام، {who} في {where}." if language == "ar" else f"Okay, {who} at {where}."
    logger.info("global_doctor_picked kind=list")
    return GlobalDiscoveryPlan(action="search", booking_type="doctor", org_types=DOCTOR_PLACES, doctor_name=entry.plain_name())


async def _only_doctor(entry: ListedDoctor, *, payload, request, context, version, store, language) -> GlobalChatResponse:
    """One doctor: chosen at once, and the day is the next question."""
    context.criteria = context.criteria.model_copy(update={"doctor_id": entry.doctor_id, "doctor_name": entry.plain_name(), "provider_id": entry.provider_id})
    context.selected_provider = DisplayedProvider(position=1, provider_id=entry.provider_id, provider_name=entry.provider_name,
                                                  provider_name_ar=entry.provider_name_ar, sector_type=entry.sector_type, org_type=entry.org_type)
    specialty = context.displayed_doctors.specialty
    context.displayed_doctors = context.last_list = None
    if not wishes(payload.message):                              # "مين دكاترة المسالك؟" asks who, not for a day: his times are offered
        return await _offered(entry, specialty, payload=payload, request=request, context=context, version=version, store=store, language=language)
    who, where = entry.name(language), entry.place_name(language)
    arabic = language == "ar"
    reply = (f"{f'في {specialty}: ' if specialty else ''}{who} في {where}. أنهي يوم يناسب حضرتك؟" if arabic
             else f"{f'For {specialty}: ' if specialty else ''}{who} at {where}. Which day suits you?")
    return await _answer(payload=payload, request=request, context=context, version=version, store=store, reply=reply, language=language, action="clarify",
                         waiting=["target_date"])


async def _offered(entry: ListedDoctor, specialty: str | None, *, payload, request, context, version, store, language) -> GlobalChatResponse:
    who, where = entry.name(language), entry.place_name(language)
    reply = (f"{f'في {specialty}: ' if specialty else ''}{who} في {where}. نشوف المواعيد المتاحة؟" if language == "ar"
             else f"{f'For {specialty}: ' if specialty else ''}{who} at {where}. Shall we look at the free times?")
    context.asked_about = AskedAbout(topic="profile", doctors=(entry,), offer="times", said=reply[:80])
    return await _answer(payload=payload, request=request, context=context, version=version, store=store, reply=reply, language=language, action="clarify",
                         waiting=["target_date"])


async def more_doctors_turn(*, payload, request, context, version, store, language) -> GlobalChatResponse:
    shown = context.displayed_doctors
    updated = context.model_copy(deep=True)
    if shown.start + PAGE < len(shown.entries):
        updated.displayed_doctors = shown.model_copy(update={"start": shown.start + PAGE})
        chosen = context.selected_provider
        reply = doctors_text(updated.displayed_doctors, language, place=display_name(chosen.model_dump(mode="json"), language) if chosen else None, incomplete=False)
    else:
        reply = nothing_more(language, doctors=True)
    return await _answer(payload=payload, request=request, context=updated, version=version, store=store, reply=reply, language=language, waiting=["doctor_of_list"])


def nothing_more(language: str, *, doctors: bool = False) -> str:
    if language == "ar":
        return "دول كل الدكاترة. أنهي دكتور يناسب حضرتك؟" if doctors else "دي كل الأماكن. أنهي مكان يناسب حضرتك؟"
    return "Those are all the doctors. Which one suits you?" if doctors else "Those are all the places. Which one suits you?"


# ------------------------------------------------------------------------------------------------ a medical service
def _places(service: Any, language: str, names: Mapping[str, str]) -> str:
    found = [names.get(pid) or name for pid, name in service.places.items()]
    shown = found[:5]
    more = len(found) - len(shown)
    joined = ("، " if language == "ar" else ", ").join(shown)
    return joined + ((f" و{more} كمان" if language == "ar" else f" and {more} more") if more > 0 else "")


async def service_answer_turn(outcome: Unbookable | WhichOne, *, payload, request, stored, version, store, service, language) -> GlobalChatResponse:
    """Which of several services, or the honest limit: who offers it although it is not booked here, or that nobody does."""
    context, arabic = _own(stored, payload.session_id), language == "ar"
    if isinstance(outcome, WhichOne):
        options = tuple(dict.fromkeys(p.name(language) for p in outcome.options))[:10]
        _no_list(context)
        context.service_options = options
        context.last_list = "service_names"
        lines = [f"{n}. {name}" for n, name in enumerate(options, start=1)]
        head = f"«{outcome.said}» فيه منه أكتر من نوع:" if arabic else f"There is more than one kind of \"{outcome.said}\":"
        return await _answer(payload=payload, request=request, context=context, version=version, store=store, language=language, action="clarify",
                             reply="\n".join([head, *lines, "أنهي واحد المطلوب؟" if arabic else "Which one is needed?"]), waiting=["service_name"])
    if outcome.service is None:
        reply = (f"للأسف «{outcome.said}» مش موجود في الأماكن اللي بنحجز فيها." if arabic else f"Unfortunately \"{outcome.said}\" is not offered at the places we book for.")
        return await _answer(payload=payload, request=request, context=context, version=version, store=store, reply=reply, language=language)
    names = await _arabic_names(service, set(outcome.service.places)) if arabic else {}
    named, where = outcome.service.name(language), _places(outcome.service, language, names)
    reply = (f"«{named}» موجود في: {where}.\nبس مش بيتحجز من هنا، والحجز بيكون مع المكان مباشرة." if arabic
             else f"\"{named}\" is offered at: {where}.\nIt can't be booked from here, so please book it with the place directly.")
    return await _answer(payload=payload, request=request, context=context, version=version, store=store, reply=reply, language=language)


async def _arabic_names(service: Any, wanted: set[str]) -> dict[str, str]:
    """The official Arabic names of those places (the service search returns only the registered name)."""
    found: dict[str, str] = {}
    try:
        for kind in ("hospital", "medical_center", "clinic"):
            if wanted - set(found):
                found.update({str(p["id"]): " ".join(str(p["name_ar"]).split()) for p in await service.public_providers(org_type=kind)
                              if str(p.get("id")) in wanted and p.get("name_ar")})
    except Exception as exc:  # noqa: BLE001 - the registered names are right too
        logger.warning("global_place_names_skipped reason=%s", type(exc).__name__)
    return found
