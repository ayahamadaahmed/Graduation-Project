"""A question about the catalog, answered beside whatever else is going on: who a doctor is, a fee, a price, a duration, the preparation, what a
specialty is. Nothing is searched for a booking, chosen or changed: an open search keeps its doctor, place, service, day and time, and its own
question is asked again after the answer. Free times are offered, never started.

General medical education ("إيه هو CBC؟", symptoms, causes) is the Medical Information Agent's: this only brings it the questions its own
router leaves to the booking conversation, so they do not end in "which doctor would you like?".
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from medmind.engine.discovery.planning.planner import DOCTOR_ORG_TYPES, GlobalDiscoveryPlan
from medmind.engine.discovery.replies.doctor import conversation_language
from medmind.engine.discovery.search import catalog_facts as facts_text
from medmind.engine.discovery.search.catalog_facts import Facts, Unreadable, titled
from medmind.engine.discovery.search.catalog_questions import _TEST_WORD as TEST_WORDS
from medmind.engine.discovery.search.catalog_questions import Ask, goes_on, in_franco, only_names, points_back, read, wants_to_go_on
from medmind.engine.discovery.search.names import doctors_named
from medmind.engine.discovery.session.context import AskedAbout, GlobalDiscoveryContext, ListedDoctor
from medmind.engine.discovery.session.line import line_of
from medmind.engine.discovery.turn.api import GlobalChatResponse
from medmind.engine.discovery.turn.common import last_assistant_reply
from medmind.engine.discovery.turn.listed import _answer, _own, doctors_list_turn, listed_doctor, picked_doctor, which_test
from medmind.engine.discovery.turn.operation import explained_beside_a_step
from medmind.engine.discovery.turn.outcomes import TurnRefused

try:                                                                          # as in pipeline.py: without the package there is no medical education here
    from rag_agent.medical_information import chat as medical
    from rag_agent.medical_information.router import Decision
except ImportError:
    medical = None

logger = logging.getLogger("uvicorn.error")

OF_A_DOCTOR = ("experience", "rating", "field", "services", "accepting", "profile")
OF_A_SERVICE = ("price", "preparation", "duration")
KINDS = ("hospital", "clinic", "medical_center", "diagnostic_lab")
SHOWN = 6


@dataclass(frozen=True)
class Go:
    """The patient took the offer of the last answer: the search it named."""
    plan: GlobalDiscoveryPlan
    list_doctors: bool = False


def _pick(language: str, arabic: str, english: str) -> str:
    return english if language == "en" else arabic


# ------------------------------------------------------------------------------------------------ what this message asks
def about_now(context: Any, last_reply: str | None) -> AskedAbout | None:
    """What the reply the patient read last was about, when it was an answer of this module."""
    about = getattr(context, "asked_about", None) if context is not None else None
    return about if about is not None and about.said and str(last_reply or "").startswith(about.said) else None


def _one_of(message: str, about: AskedAbout) -> ListedDoctor | str | None:
    """The one of several doctors or tests the message picks, by its number or its name."""
    from medmind.engine.discovery.replies.services import name_matches, term_words
    from medmind.engine.discovery.session.answers import read_list_answer
    from medmind.engine.discovery.turn.handover import _numbered_or

    entries: Sequence[Any] = about.doctors or about.options
    records = [d.model_dump(mode="json") for d in about.doctors]

    def by_name(words):
        said = " ".join(words)
        if about.doctors:
            found = {str(d["doctor_id"]) for d in doctors_named(said, records)}
            return {n for n, d in enumerate(about.doctors, start=1) if str(d.doctor_id) in found} or None
        return {n for n, name in enumerate(about.options, start=1) if name_matches({"name": name}, term_words(said))} or None

    reading = read_list_answer(message, len(entries), _numbered_or(by_name, len(entries)), any_is_unsure=False)
    return entries[reading.position - 1] if reading is not None and reading.kind == "pick" else None


def asked(message: str, context: Any, last_reply: str | None) -> Ask | Go | ListedDoctor | str | None:
    """The question of this message, the answer to what the last information reply asked or offered, or None."""
    about = about_now(context, last_reply)
    ask = read(message)
    if ask is not None:
        return ask
    if about is None or about.beside:                                            # beside an open search a name or a number answers its question
        return None
    going = _goes_on(message, about, context)
    if going is not None:
        return going
    if about.offer is not None:
        from medmind.engine.discovery.replies.receptionist import offer_answer

        said = offer_answer(message)
        if said == "accept":
            if about.offer == "test":
                return Go(GlobalDiscoveryPlan(action="search", booking_type="lab", org_types=["diagnostic_lab"], lab_tests=[about.service]))
            if about.offer == "doctors":
                return Go(GlobalDiscoveryPlan(action="clarify", specialty=about.specialty), list_doctors=True)
            return Go(GlobalDiscoveryPlan(action="search", booking_type="doctor", org_types=list(DOCTOR_ORG_TYPES)))
        if said == "reject":
            return "declined"
    if len(about.doctors) > 1 or about.options:
        one = _one_of(message, about)
        if one is not None:
            return one if isinstance(one, ListedDoctor) else Ask(about.topic, service=one)
    ask = only_names(message, about.topic)
    return replace(ask, place=about.place) if ask is not None and ask.place is None and about.place else ask


def _goes_on(message: str, about: AskedAbout, context: Any) -> Go | None:
    """"احجزلي معاه بكرة", "عايز أحجزه": the doctor or the test of the last answer, read without a model."""
    from medmind.consultation_policy import explicit_consultation_mode, explicit_day_text

    if len(about.doctors) != 1 and not about.service:
        return None
    day = explicit_day_text(message)
    if not goes_on(message, day):
        return None
    when = {"date_text": day} if day else {}
    if len(about.doctors) == 1:
        mode = explicit_consultation_mode(message)
        return Go(GlobalDiscoveryPlan(action="search", booking_type="doctor", org_types=list(DOCTOR_ORG_TYPES), **when, **({"consultation_mode": mode} if mode else {})))
    if about.laboratory:
        return Go(GlobalDiscoveryPlan(action="search", booking_type="lab", org_types=["diagnostic_lab"], lab_tests=[about.service], **when))
    return Go(GlobalDiscoveryPlan(action="search", booking_type="doctor", org_types=list(DOCTOR_ORG_TYPES), service_query=about.service, **when))


def from_plan(plan: Any, message: str) -> Ask | None:
    """The planner's reading of a question these words did not show ("هو الدكتور ده غالي؟"): the same facts, asked about what it named."""
    topic = {"prices": "price", "expertise": "profile", "preparation": "preparation", "duration": "duration", "description": "about"}.get(
        getattr(plan, "info_topic", None) or "")
    if topic is None or getattr(plan, "date_text", None) or getattr(plan, "time_text", None):
        return None
    tests = getattr(plan, "lab_tests", None) or []
    service = tests[0] if tests else getattr(plan, "service_query", None)
    ask = Ask(topic, doctor=plan.doctor_name, specialty=None if service else plan.specialty, service=service, place=plan.provider_reference,
              online={"online": True, "in_person": False}.get(plan.consultation_mode or ""), titled=bool(plan.doctor_name))
    return None if topic in ("profile", "about") and not ask.named else ask


def medical_first(message: str) -> bool:
    """Whether the Medical Information Agent reads the message first: not a question about a specialty or a preparation, which the catalog holds."""
    ask = read(message)
    return ask is None or ask.topic == "education" or (ask.topic == "about" and not (ask.specialty and not ask.service))


# ------------------------------------------------------------------------------------------------ what is going on beside it
def _busy(context: Any) -> bool:
    """A search or a booking the patient is in the middle of: its own question waits for an answer."""
    criteria = getattr(context, "criteria", None)
    if criteria is None or criteria.booking_type not in ("doctor", "lab") or getattr(context, "pending_question", None) is None:
        return False
    return any(getattr(criteria, name, None) for name in ("specialty", "doctor_name", "doctor_id", "service_query", "lab_tests", "provider_id"))


def open_question(context: Any, last_reply: str | None) -> str | None:
    """The question of the open search, as the last reply asked it."""
    if not _busy(context):
        return None
    for line in reversed([line.strip() for line in str(last_reply or "").split("\n") if line.strip()]):
        if line.endswith(("؟", "?")):
            start = max(line.rfind(mark, 0, len(line) - 1) for mark in (". ", "! ", "، بس ", ".\u200f "))
            return line[start + 2:].strip() if start >= 0 else line
    return None


def _known_doctor(context: Any, last_reply: str | None) -> ListedDoctor | None:
    """The doctor being talked about: of the last answer, else the one chosen in the open search, else of an earlier answer."""
    if context is None:
        return None
    now, before = about_now(context, last_reply), getattr(context, "asked_about", None)
    if now is not None and len(now.doctors) == 1:
        return now.doctors[0]
    selection, place, criteria = context.provider_selection, context.selected_provider, context.criteria
    if place is not None:
        did = (selection.doctor_id if selection is not None else None) or getattr(criteria, "doctor_id", None)
        row = next((d for d in (selection.doctors if selection is not None else ()) if d.item_id == did), None) if did is not None else None
        names = (row.name_ar, row.name_en) if row is not None else next(
            ((d.doctor_name_ar, d.doctor_name_en) for d in (*context.known_doctors, *(context.displayed_doctors.entries if context.displayed_doctors else ()))
             if d.doctor_id == did), None) if did is not None else None
        if names is not None:
            return ListedDoctor(doctor_id=did, provider_id=place.provider_id, doctor_name_ar=names[0] or names[1], doctor_name_en=names[1] or names[0],
                                provider_name=place.provider_name, provider_name_ar=place.provider_name_ar, sector_type=place.sector_type,
                                org_type=place.org_type if place.org_type in DOCTOR_ORG_TYPES else None)
    if criteria.booking_type != "lab" and before is not None and len(before.doctors) == 1:
        return before.doctors[0]
    return None


# ------------------------------------------------------------------------------------------------ medical education
async def medical_text(message: str, *, request: Any, session_id: str, language: str, reason: str) -> tuple[str | None, bool]:
    """(the Medical Information Agent's words, whether it had an answer); (None, False) when it is off or cannot answer now."""
    bridge = medical.current() if medical is not None else None
    if bridge is None or bridge.runtime is None:
        logger.warning("information_medical_unavailable reason=%s", "switched_off_or_not_installed" if bridge is None else "knowledge_base_not_loaded")
        return None, False
    try:
        turn = await bridge.answer("global:" + str(session_id), Decision("medical", message, reason), established_language=language, tenant_key=None, pending=None)
    except Exception as exc:  # noqa: BLE001 - said as "not available"
        logger.warning("information_medical_failed error_type=%s", type(exc).__name__)
        return None, False
    logger.info("information_medical status=%s", turn.answer.status)
    request.state.global_explained = turn.answer.status in ("answered", "boundary")          # read alone: an open question is kept, not written under it
    return turn.answer.message, turn.answer.status in ("answered", "boundary", "emergency")


async def after_medical(work: Any, response: GlobalChatResponse) -> GlobalChatResponse:
    """The Medical Information Agent answered by its own router. The patient reads its explanation alone; the conversation keeps what is open (the search and its
    question, or the booking step) and remembers the test the answer was about ("بكام؟", "إيه التعليمات قبله؟", "احجزه")."""
    store = getattr(work.request.app.state, "medmind_global_state_store", None)
    work.request.state.global_medical_answer = {"response_type": response.response_type, "sources": list(response.sources)}         # for a channel whose own response has no field for them
    try:
        context, version = await store.get_global_context(session_id=work.payload.session_id)
        if context is not None and context.handoff is not None:
            await explained_beside_a_step(store, work.payload.session_id)
            return response
        reply, question = response.reply, open_question(context, last_assistant_reply(work.request))
        ask = read(work.payload.message)
        laboratory = any(action.get("type") == "book_service" for action in response.suggested_actions)
        updated = _own(context, work.payload.session_id)
        if ask is not None and ask.service:
            updated.asked_about = AskedAbout(topic="about", service=ask.service[:300], laboratory=laboratory, beside=bool(question), said=reply[:80])
        await _answer(payload=work.payload, request=work.request, context=updated, version=version, store=store, reply=reply, still_open=question,
                      language=conversation_language(work.payload.message, getattr(context, "conversation_language", None)))
        return response
    except Exception as exc:  # noqa: BLE001 - the medical answer stands by itself
        logger.warning("information_after_medical_skipped error_type=%s", type(exc).__name__)
        return response


# ------------------------------------------------------------------------------------------------ the turn
@dataclass
class _Said:
    reply: str
    about: AskedAbout


class _Information:
    def __init__(self, *, ask: Ask, payload: Any, request: Any, stored: Any, service: Any, language: str, busy: bool, last_reply: str | None) -> None:
        self.ask, self.message, self.request, self.stored, self.service = ask, payload.message, request, stored, service
        self.session_id, self.language, self.busy, self.last_reply = payload.session_id, language, busy, last_reply
        self.facts, self._names = Facts(request), None

    # ---------------------------------------------------------------- places
    async def names(self) -> dict[str, dict[str, Any]]:
        if self._names is None:
            self._names = {}
            for kind in KINDS:
                for row in await self.service.public_providers(org_type=kind):
                    self._names[str(row["id"])] = {**row, "org_type": row.get("org_type") or kind}
        return self._names

    async def place(self) -> tuple[str | None, str | None]:
        """(the place the question is about, a reply when the place named is not known)."""
        from medmind.engine.discovery.search.info import find_by_name, no_place_text, which_place_text

        if self.ask.place:
            found = await find_by_name(self.service, self.ask.place)
            if found.kind == "places":
                return found.places[0].provider_id, None
            return None, which_place_text(found.places, self.language, "prices") if found.kind == "which" else no_place_text(self.language, "prices", True)
        chosen = getattr(self.stored, "selected_provider", None) if self.stored is not None else None
        return (str(chosen.provider_id) if chosen is not None else None), None

    async def listed(self, row: dict[str, Any]) -> ListedDoctor:
        place = (await self.names()).get(str(row["provider_id"]), {})
        return listed_doctor({**row, "provider_name_ar": row.get("provider_name_ar") or place.get("name_ar"), "org_type": row.get("org_type") or place.get("org_type")})

    def said(self, reply: str, **about: Any) -> _Said:
        about.setdefault("online", self.ask.online)
        return _Said(reply, AskedAbout(topic=self.ask.topic, place=self.ask.place, beside=self.busy, **about))

    # ---------------------------------------------------------------- a doctor
    async def named_doctors(self, name: str) -> list[ListedDoctor]:
        rows = {str(row["doctor_id"]): row for row in await self.service.doctors_called(name)}
        if self.ask.place:
            place, _ = await self.place()
            rows = {did: row for did, row in rows.items() if place is None or str(row["provider_id"]) == place}
        else:                                                                    # the place talked about, when somebody of that name is there
            here, _ = await self.place()
            inside = {did: row for did, row in rows.items() if str(row["provider_id"]) == here}
            rows = inside or rows
        return [await self.listed(row) for row in list(rows.values())[:10]]

    async def of_doctor(self, doctor: ListedDoctor) -> _Said:
        language, ask = self.language, self.ask
        who, place = titled(doctor, language), " ".join(doctor.place_name(language).split())
        try:
            row, currency = await self.facts.doctor(doctor)
            offered = await self.facts.services_of(doctor) if ask.topic in ("services", "duration") else []
        except Unreadable:
            return self.said(_pick(language, f"بيانات {who} مش ظاهرة عندي دلوقتي. ممكن نجرب تاني بعد شوية.", f"I cannot read the details of {who} right now. Please try again shortly."),
                             doctors=(doctor,))
        if ask.topic == "price":
            text = facts_text.fee_text(who, row, currency, language, ask.online)
        elif ask.topic == "duration":
            lasting = [facts_text.minutes(r.get("duration_minutes"), language) for r in offered if r.get("service_type") == "consultation"]
            lasting = list(dict.fromkeys(filter(None, lasting)))
            text = (_pick(language, f"مدة الكشف مع {who} {' أو '.join(lasting)}.", f"A visit with {who} takes {' or '.join(lasting)}.") if lasting
                    else _pick(language, f"مدة الكشف مع {who} مش متسجلة عندي.", f"The duration of a visit with {who} is not recorded here."))
        else:
            text = {"experience": lambda: facts_text.experience_text(who, row, language), "rating": lambda: facts_text.rating_text(who, row, language),
                    "accepting": lambda: facts_text.accepting_text(who, row, language), "field": lambda: facts_text.field_text(who, row, language),
                    "services": lambda: facts_text.services_text(who, offered, language)}.get(
                        ask.topic, lambda: facts_text.profile_text(who, place, row, currency, language))()
        offer = None if self.busy or row.get("accepting_new_patients") is False else "times"
        before = about_now(self.stored, self.last_reply)
        if offer and not (before is not None and before.offer == "times" and before.doctors == (doctor,)):         # asked once, not after every answer
            female = facts_text._female(row)
            text += ("\n" if "\n" in text else " ") + _pick(language, f"نشوف المواعيد المتاحة{'' if female is None else ' عندها' if female else ' عنده'}؟", "Shall we look at the free times?")
        return self.said(text, doctors=(doctor,), offer=offer)

    async def several(self, doctors: Sequence[ListedDoctor]) -> _Said:
        """More than one doctor has that name: which one is asked, with what tells them apart."""
        language = self.language
        lines = [f"{'•' if self.busy else f'{n}.'} {titled(d, language)} — {d.place_name(language)}" for n, d in enumerate(doctors, start=1)]
        return self.said("\n".join([_pick(language, "فيه أكتر من دكتور بالاسم ده:", "There is more than one doctor with this name:"), *lines,
                                    _pick(language, "المقصود أنهي واحد فيهم؟", "Which one do you mean?")]), doctors=tuple(doctors))

    async def by_name(self, name: str) -> _Said | None:
        found = await self.named_doctors(name)
        if len(found) == 1:
            return await self.of_doctor(found[0])
        return await self.several(found) if found else None

    # ---------------------------------------------------------------- the visits of a specialty
    async def fees_of(self, specialty: str) -> _Said | None:
        language = self.language
        place, unknown = await self.place()
        if unknown:
            return self.said(unknown, specialty=specialty)
        criteria = getattr(self.stored, "criteria", None)
        inside = {name: getattr(criteria, name) for name in ("location", "sector_type") if self.busy and getattr(criteria, name, None)}
        rows, _ = await self.service.doctors_of(specialty=specialty, provider_id=place, **inside)
        if not rows and place is not None and not self.ask.place:
            rows, _ = await self.service.doctors_of(specialty=specialty)
        if not rows:
            return None
        doctors = [listed_doctor(row) for row in rows]
        if len(doctors) == 1:
            return await self.of_doctor(doctors[0])
        online, field = bool(self.ask.online), "teleconsultation_fee" if self.ask.online else "consultation_fee"
        fees: list[tuple[ListedDoctor, str | None]] = []
        failed = False
        await self.facts.read_together(dict.fromkeys(d.provider_id for d in doctors[:20]))
        for doctor in doctors[:20]:
            if len({d.provider_id for d, _ in fees} | {doctor.provider_id}) > facts_text.PLACES:
                continue
            try:
                row, currency = await self.facts.doctor(doctor)
                fees.append((doctor, facts_text.money(row.get(field), currency, language)))
            except Unreadable:
                failed = True
        known = [one for one in fees if one[1]]
        names = {" ".join(str(row.get("specialty_name_en" if language == "en" else "specialty_name_ar") or "").split()) for row in rows}
        label = next(iter(names)) if len(names) == 1 else specialty
        kind = _pick(language, "الاستشارة الأونلاين" if online else "الكشف", "an online consultation" if online else "a visit")
        if not known:
            text = (_pick(language, f"أسعار {kind} في {label} مش ظاهرة عندي دلوقتي. ممكن نجرب تاني بعد شوية.", f"I cannot read the fees for {label} right now. Please try again shortly.")
                    if failed and not fees else _pick(language, f"سعر {kind} في {label} مش متسجل عندي، والمكان نفسه يقدر يأكده.",
                                                      f"The fee of {kind} in {label} is not recorded here; the place itself can confirm it."))
            return self.said(text, specialty=specialty, doctors=tuple(d for d, _ in fees[:10]) if len(fees) > 1 else ())
        shown = known[:SHOWN]
        lines = [f"{'•' if self.busy else f'{n}.'} {titled(d, language)} — {d.place_name(language)}: {fee}" for n, (d, fee) in enumerate(shown, start=1)]
        more = None
        if len(known) > len(shown) or len(doctors) > len(fees):
            more = _pick(language, "وفيه دكاترة تانيين كمان، واسم الدكتور يكفي.", "There are more doctors; a name is enough.")
        elif len(fees) > len(known):
            more = _pick(language, "وسعر باقي الدكاترة مش متسجل عندي.", "The fees of the other doctors are not recorded here.")
        head = _pick(language, f"سعر {kind} في {label} حسب الدكتور:", f"The fee of {kind} in {label} depends on the doctor:")
        return self.said("\n".join(filter(None, (head, *lines, more))), specialty=specialty, doctors=tuple(d for d, _ in shown))

    async def about_specialty(self, specialty: str) -> _Said:
        """The catalog's description; the Medical Information Agent when the catalog has none; else it is said to be missing."""
        from medmind.engine.discovery.turn.listed import specialty_label

        language = self.language
        rows, _ = await self.service.doctors_of(specialty=specialty)
        place = (await self.place())[0]
        label = specialty_label({r.get("specialty_name_en" if language == "en" else "specialty_name_ar") for r in rows}, specialty) or specialty
        text = None
        providers = sorted(dict.fromkeys(str(r["provider_id"]) for r in rows), key=lambda pid: pid != place)
        names = {str(n).strip() for r in rows for n in (r.get("specialty_name_ar"), r.get("specialty_name_en")) if n}
        for pid in providers[:facts_text.PLACES]:
            try:
                kept = await (await self.facts.shop(pid)).rows("list_specialties")
            except Unreadable:
                continue
            text = next((t for r in kept if str(r.get("name_ar")).strip() in names or str(r.get("name_en")).strip() in names
                         if facts_text.explains(r, t := facts_text.text_of(r, "description", language))), None)
            if text:
                text = facts_text.described(label if language == "en" or facts_text.key(label).startswith("تخصص") else f"تخصص {label}", text, language)
                break
        source = "catalog" if text else "medical"
        if text is None:
            said, known = await medical_text(self.message, request=self.request, session_id=self.session_id, language=language, reason="specialty")
            text = said if known else None
        if text is None:
            source, text = "none", _pick(language, f"وصف تخصص {label} مش متسجل عندي.", f"A description of {label} is not recorded here.")
        logger.info("information_specialty source=%s", source)
        offer = "doctors" if rows and not self.busy and source == "catalog" else None        # nothing is offered under a medical explanation
        if offer:
            text += _pick(language, " نشوف دكاترة التخصص ده؟", " Shall we see its doctors?")
        return self.said(text, specialty=specialty, offer=offer)

    # ---------------------------------------------------------------- a service or a test
    async def offers_of(self, name: str, place: str | None) -> list[Any]:
        """The services that name means; a test said another way ("تحليل صورة الدم") as the booking reads it."""
        from medmind.engine.discovery.planning.lab_tests import no_article, read_terms, reading_terms

        found = []
        for written in dict.fromkeys((name, no_article(name), no_article(" ".join(w for w in facts_text.key(name).split() if w not in TEST_WORDS)))):
            found = found or (await self.service.procedures(written, provider_id=place, doctors=False) if written else [])
        if not found:
            read_as = await read_terms(self.service, reading_terms(name)) or {}
            tests = [r.test for r in read_as.values() if r.status == "test"]
            if len(read_as) == 1 and tests:
                found = await self.service.procedures(tests[0].name_ar or tests[0].name_en, provider_id=place, doctors=False)
        return found

    async def of_service(self, name: str) -> _Said | None:
        language, ask = self.language, self.ask
        place, unknown = await self.place()
        if unknown:
            return self.said(unknown, service=name)
        found = await self.offers_of(name, place)
        if not found and place is not None and not ask.place:
            found = await self.offers_of(name, None)
        found = [one for one in found if one.types != {"consultation"}]
        exact = [one for one in found if facts_text.key(name) in {facts_text.key(n) for n in one.names}]
        found = exact or found
        if not found:
            return None
        names = {pid: (str(row.get("name_ar") or ""), str(row.get("name") or "")) for pid, row in (await self.names()).items()}
        rows, failed, left = await facts_text.offered(self.facts, found, names, language)
        label = found[0].name(language)
        known = {"service": label[:300], "laboratory": all(one.kinds == {"diagnostic_lab"} for one in found)}
        if not rows:
            if not failed:
                return None
            return self.said(_pick(language, f"بيانات {label} مش ظاهرة عندي دلوقتي. ممكن نجرب تاني بعد شوية.", f"I cannot read the details of {label} right now. Please try again shortly."),
                             **known)
        if ask.topic == "price":
            text = facts_text.prices_text(rows, language, left)
        elif ask.topic == "duration":
            text = facts_text.durations_text(rows, language, left)
        elif ask.topic == "preparation":
            text = facts_text.preparation_text(rows, language) or facts_text.no_preparation_text(rows, language)
        else:                                                                    # "about": the catalog's own words, or nothing
            text = next((facts_text.described(facts_text.service_name(o.row, language), t, language) for o in rows
                         if facts_text.explains(o.row, t := facts_text.text_of(o.row, "description", language))), None)
            if text is None:
                return None
        return self.said(text, **known)

    async def kinds_of_tests(self) -> _Said:
        """"تحليل دم بكام؟": which one, with examples of the catalog."""
        scratch = _own(self.stored, self.session_id)
        scratch.last_list, scratch.service_options = None, ()
        text, shown = await which_test(service=self.service, context=scratch, message=self.message, language=self.language)
        return self.said(text, options=scratch.service_options if shown else ())

    # ---------------------------------------------------------------- the question
    async def answer(self) -> _Said | None:
        ask, language = self.ask, self.language
        if ask.topic == "education":
            text, _known = await medical_text(self.message, request=self.request, session_id=self.session_id, language=language, reason="education")
            return self.said(text or _pick(language, "المعلومات الطبية العامة مش متاحة عندي دلوقتي، والدكتور المختص هو الأنسب للسؤال ده.",
                                           "General medical information is not available here right now; a doctor is the right person to ask."))
        if ask.general:
            return await self.kinds_of_tests()
        if ask.doctor:
            place, unknown = await self.place() if ask.place else (None, None)
            if unknown:
                return self.said(unknown)
            return await self.by_name(ask.doctor) or self.said(
                _pick(language, "مش لاقي دكتور بالاسم ده. ممكن الاسم بالكامل؟", "I could not find a doctor with this name. What is the full name?"))
        if ask.topic == "about":
            if ask.specialty and not ask.service:
                return await self.about_specialty(ask.specialty)
            text, known = await medical_text(self.message, request=self.request, session_id=self.session_id, language=language, reason="about")
            if known:
                return self.said(text, service=ask.service)
            described = await self.of_service(ask.service) if ask.service else None
            if described is not None:
                return described
            if ask.specialty:
                return await self.about_specialty(ask.specialty)
            exists = await self.service.procedures(ask.service, doctors=False) if ask.service else []
            if text is None and not exists:
                return None                                                      # not of the catalog: the conversation reads it
            return self.said(text or _pick(language, f"معلومات عن {exists[0].name(language)} مش متاحة عندي دلوقتي، والدكتور أو المعمل يقدر يوضحها.",
                                           f"Information about {exists[0].name(language)} is not available here right now; the doctor or the laboratory can explain it."), service=ask.service)
        if ask.service and ask.topic in OF_A_SERVICE:
            from medmind.engine.discovery.planning.lab_tests import reading_terms

            several = list(reading_terms(ask.service).concept_forms)[:4]             # "CBC والسكر التراكمي بكام؟": each of them
            if len(several) > 1:
                each = [one for name in several if (one := await self.of_service(name)) is not None]
                if len(each) > 1:
                    return self.said("\n".join(one.reply for one in each), options=tuple(one.about.service for one in each))
            answered = await self.of_service(ask.service)
            if answered is not None:
                return answered
            if ask.topic == "price" and not ask.specialty:
                person = await self.by_name(ask.service)                         # "ماهر محمود كشفه بكام؟"
                if person is not None:
                    return person
            if ask.specialty and ask.topic == "price":
                fees = await self.fees_of(ask.specialty)
                if fees is not None:
                    return fees
            if ask.topic == "preparation":
                text, known = await medical_text(self.message, request=self.request, session_id=self.session_id, language=language, reason="preparation")
                if known:
                    return self.said(text, service=ask.service)
            return self.said(_pick(language, f"مش لاقي «{ask.service}» في الخدمات المتاحة. ممكن الاسم بطريقة تانية؟",
                                   f"I could not find \"{ask.service}\" among the services here. Is there another name for it?"))
        if ask.specialty and ask.topic == "price":
            return await self.fees_of(ask.specialty) or self.said(
                _pick(language, f"مفيش دكاترة متاحين في {ask.specialty} عندي دلوقتي.", f"There are no doctors in {ask.specialty} here right now."))
        return await self.of_the_one_talked_about()

    async def of_the_one_talked_about(self) -> _Said | None:
        """"وخبرته؟", "بكام؟", "محتاج صيام؟": the doctor or the test of this conversation."""
        ask, language, stored = self.ask, self.language, self.stored
        now, criteria = about_now(stored, self.last_reply), getattr(stored, "criteria", None)
        about = now or getattr(stored, "asked_about", None)
        laboratory = criteria is not None and criteria.booking_type == "lab" and bool(criteria.lab_tests)
        visit = ask.titled or ask.online is not None or any(w in ("كشف", "كشفه", "كشفها", "visit", "consultation", "kashf") for w in facts_text.key(self.message).split())
        if ask.topic in OF_A_SERVICE and not visit:
            if now is not None and now.service:
                return await self.of_service(now.service)
            if laboratory:
                return await self.of_service(str(criteria.lab_tests[0]))
            if criteria is not None and criteria.booking_type == "doctor" and criteria.service_query:
                return await self.of_service(criteria.service_query)
        if ask.topic != "preparation":
            doctor = _known_doctor(stored, self.last_reply)
            if doctor is not None:
                return await self.of_doctor(doctor)
        if ask.topic == "price":
            specialty = (now.specialty if now is not None else None) or (criteria.specialty if criteria is not None and criteria.booking_type == "doctor" else None) or (
                about.specialty if about is not None else None)
            if specialty:
                return await self.fees_of(specialty)
            return self.said(_pick(language, "سعر كشف أنهي دكتور أو تخصص؟" if visit else "سعر إيه بالظبط، كشف دكتور ولا تحليل معين؟",
                                   "The fee of which doctor or specialty?" if visit else "The price of what exactly: a doctor's visit or a test?"))
        if ask.topic == "preparation" and about is not None and about.service:
            return await self.of_service(about.service)
        if ask.topic in ("preparation", "duration") or ask.topic == "profile":
            return None
        return self.said(_pick(language, "المقصود أنهي دكتور؟", "Which doctor do you mean?")) if ask.titled else None


async def information_turn(said: Any, *, payload: Any, request: Any, stored: GlobalDiscoveryContext | None, version: int, store: Any, service: Any,
                           beside_step: bool = False) -> GlobalChatResponse | GlobalDiscoveryPlan | None:
    """The answer; the plan of the search the patient agreed to; None when this message is the conversation's after all."""
    last = last_assistant_reply(request)
    language = "ar" if in_franco(payload.message) else conversation_language(payload.message, getattr(stored, "conversation_language", None))
    common = {"payload": payload, "request": request, "version": version, "store": store, "language": language}
    if isinstance(said, Go):
        about = stored.asked_about
        if said.list_doctors:
            return await doctors_list_turn(plan=said.plan, stored=stored, service=service, **common) or GlobalDiscoveryPlan(
                action="search", booking_type="doctor", org_types=list(DOCTOR_ORG_TYPES), specialty=about.specialty)
        if len(about.doctors) != 1:                                              # a test or a service: by the name the catalog has for it
            look = _Information(ask=Ask("about"), payload=payload, request=request, stored=stored, service=service, language=language, busy=False, last_reply=last)
            named = [one.name(language) for one in await look.offers_of(about.service, None)] if about.service else []
            if not named:
                return said.plan
            return said.plan.model_copy(update={"lab_tests": named[:1]} if said.plan.booking_type == "lab" else {"service_query": named[0]})
        when = {name: getattr(said.plan, name) for name in ("date_text", "consultation_mode") if getattr(said.plan, name) is not None}
        return picked_doctor(request, about.doctors[0], language).model_copy(update=when)
    if said == "declined":
        return await _answer(context=_own(stored, payload.session_id), reply=_pick(language, "تمام، ولو فيه أي سؤال تاني نكمل.", "Okay. If there is anything else, just ask."), **common)
    question = None if beside_step else open_question(stored, last)
    busy = beside_step or question is not None
    ask = said if isinstance(said, Ask) else Ask(stored.asked_about.topic, online=stored.asked_about.online)
    work = _Information(ask=ask, payload=payload, request=request, stored=stored, service=service, language=language, busy=busy, last_reply=last)
    try:
        connect = getattr(service, "connect", None)
        if callable(connect):
            work.service = await connect()
        answered = await (work.of_doctor(said) if isinstance(said, ListedDoctor) else work.answer())
    except TurnRefused:
        raise
    except Exception as exc:
        logger.exception("information_failed topic=%s", ask.topic)
        raise TurnRefused(status_code=503, detail="Global discovery unavailable.") from exc
    if answered is None or line_of(request) is not None and not ask.named and not (answered.about.doctors or answered.about.service or answered.about.specialty):
        return None                                                              # one place's own line: what it published may answer it
    reply = answered.reply
    asks = reply.rstrip().endswith(("؟", "?"))
    explained = getattr(request.state, "global_explained", False)
    if question and not asks and not explained:
        reply += "\n" + question
    context = _own(stored, payload.session_id)
    context.asked_about = answered.about.model_copy(update={"said": reply[:80]})
    request.state.global_keep_pending = busy                                     # the open search's question is still the one to be answered
    logger.info("information_answer topic=%s busy=%s doctors=%d offer=%s", ask.topic, busy, len(answered.about.doctors), answered.about.offer)
    return await _answer(context=context, reply=reply, still_open=question if explained and not asks else None, **common)


# ------------------------------------------------------------------------------------------------ "احجزلي معاه" after it
def with_the_one_asked_about(plan: Any, message: str, context: Any, request: Any) -> tuple[Any, bool]:
    """(the plan, whether a doctor was chosen by it). A booking or free times asked for right after an answer are of what it was about."""
    about = getattr(context, "asked_about", None) if context is not None else None
    if about is None or not hasattr(plan, "model_copy") or getattr(plan, "manage", None):
        return plan, False
    if any(getattr(plan, name, None) for name in ("specialty", "doctor_name", "service_query", "lab_tests", "provider_reference")):
        return plan, False
    current = about_now(context, last_assistant_reply(request)) is not None
    if not (points_back(message) or current and not about.beside):
        return plan, False
    if not (getattr(plan, "action", None) == "search" or getattr(plan, "info_topic", None) == "times" or wants_to_go_on(message)):
        return plan, False
    when = {name: getattr(plan, name) for name in ("date_text", "time_text", "date_only", "consultation_mode") if getattr(plan, name, None) is not None}
    if len(about.doctors) == 1 and plan.booking_type != "lab":
        chosen = context.provider_selection.doctor_id if context.provider_selection is not None else getattr(context.criteria, "doctor_id", None)
        if chosen is not None and chosen == about.doctors[0].doctor_id:
            return plan, False                                                   # already the doctor of the open search: it goes on as it is
        logger.info("information_goes_on kind=doctor")
        return picked_doctor(request, about.doctors[0], conversation_language(message, context.conversation_language)).model_copy(update=when), True
    if about.service and about.laboratory and plan.booking_type != "doctor":
        logger.info("information_goes_on kind=test")
        return plan.model_copy(update={"action": "search", "booking_type": "lab", "org_types": ["diagnostic_lab"], "lab_tests": [about.service], "info_topic": None}), False
    if about.service and plan.booking_type != "lab":
        return plan.model_copy(update={"action": "search", "booking_type": "doctor", "org_types": list(DOCTOR_ORG_TYPES), "service_query": about.service, "info_topic": None}), False
    if about.specialty and not about.doctors and plan.booking_type != "lab":
        return plan.model_copy(update={"action": "search", "booking_type": "doctor", "org_types": list(DOCTOR_ORG_TYPES), "specialty": about.specialty, "info_topic": None}), False
    return plan, False
