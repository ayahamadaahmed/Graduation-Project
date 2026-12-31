"""One turn of a diagnostic conversation: images are recognised, read and explained; questions about them are answered from what was read.

This is not a second conversation engine. What is not about the patient's examinations (booking, places, prices, general medical questions) is
handed back to the caller for the Global Booking Agent, which owns the rest of the same conversation; a request to book "with a doctor" is handed
over with the specialty the result calls for.
"""
from __future__ import annotations

import asyncio
import logging
import time
import weakref
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from medmind.engine.discovery.replies.doctor import conversation_language
from medmind.engine.discovery.replies.receptionist import offer_answer

from ai_diagnostics.explanation import Draft, answer, ask_to_send, ask_what_it_is, explain, not_read, pick, specialty, summary, title
from ai_diagnostics.followup import MEANING, about_a_result, comes_back, exam_types_named, generic_booking, names, norm, read_followup, reads_consent, wants_booking
from ai_diagnostics.exams import LAB
from ai_diagnostics.pipeline import Consent, Image, Reader, Seen, at_once, look_at_all, max_images
from ai_diagnostics.records import MAX_WAITING, Conversation, ConversationStore, WaitingImage
from ai_diagnostics.routing import Route
from ai_diagnostics.safety_guard import DiagnosticSafetyGuardAgent, SafetyUrgency
from ai_diagnostics.writer import Models, write

logger = logging.getLogger("uvicorn.error")

ENGLISH = {"مخ وأعصاب": "neurology", "صدر": "chest", "مسالك بولية": "urology", "باطنة": "internal medicine", "غدد صماء": "endocrinology"}
_ALSO_ANSWERED = ("specialist", "serious", "treatment", "compare", "next")
_LOCKS: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


@dataclass(frozen=True)
class Passage:
    """A passage of the Medical Information Agent's own knowledge."""
    text: str
    title: str
    reviewed: bool


Knowledge = Callable[[str, str], Awaitable[Sequence[Passage]]]


@dataclass
class Reply:
    kind: Literal["results", "answer", "question", "safety", "handover"]
    text: str = ""
    language: str = "ar"
    images: list[Seen] = field(default_factory=list)
    urgent: bool = False                            # safety: an emergency, not the question before it
    handed: str | None = None                       # handover: the message for the Global Booking Agent
    waiting: bool = False                           # a question about an image is open
    waiting_for: str | None = None                  # image_type | lab_consent, when this reply asks it
    writer: str = "composed"
    sources: list[str] = field(default_factory=list)
    sources_reviewed: bool | None = None            # whether a clinician reviewed all of them; None without sources
    timings_ms: dict[str, float] = field(default_factory=dict)


class DiagnosticAssistant:
    def __init__(self, *, store: ConversationStore, reader: Reader, models: Models | None = None, knowledge: Knowledge | None = None, max_bytes: int = 10 * 1024 * 1024, labs_allowed: bool = False,
                 stored: bool = False) -> None:
        self.store, self.reader, self.models, self.knowledge, self.max_bytes, self.labs_allowed, self.stored = store, reader, models, knowledge, max_bytes, labs_allowed, stored
        self.guard = DiagnosticSafetyGuardAgent()

    async def turn(self, key: str, message: str, images: Sequence[Image] = ()) -> Reply:
        lock = _LOCKS.setdefault(key, asyncio.Lock())
        async with lock:
            started = time.perf_counter()
            talk = await self.store.load(key)
            reply = await self._turn(key, talk, (message or "").strip(), list(images))
            talk.asked_image = reply.waiting_for is not None
            if reply.kind == "handover":
                talk.ours = False
            elif reply.text:
                talk.ours, talk.last_reply = True, reply.text[:6000]
            await self.store.save(key, talk)
            reply.timings_ms["total"] = round((time.perf_counter() - started) * 1000, 1)
            return reply

    async def left(self, key: str) -> None:
        """Another part of the conversation answered: a later "yes" or "the first" is not for this assistant's last question."""
        async with _LOCKS.setdefault(key, asyncio.Lock()):
            if await self.store.known(key):
                talk = await self.store.load(key)
                talk.ours, talk.asked_image, talk.asked, talk.choices = False, False, None, []
                await self.store.save(key, talk)

    # ------------------------------------------------------------------------------------------------ the order of a turn
    async def _turn(self, key: str, talk: Conversation, message: str, images: list[Image]) -> Reply:
        if message:
            talk.language = conversation_language(message, talk.language)
        language = talk.language or "ar"
        urgent = self._safety(talk, message, language)
        if urgent is not None:
            return urgent
        if images:
            return await self._images(key, talk, message, images, language)
        if not message:
            return Reply("question", pick(language, "ابعت صورة الأشعة أو التحليل، أو اكتب سؤالك.", "Send an image of the scan or the lab report, or type your question."), language)
        if talk.waiting and (talk.asked_image or talk.ours or comes_back(message)) and (settled := await self._about_waiting(key, talk, message, language)) is not None:
            return settled
        booked = self._booking(talk, message, language)
        if booked is not None:
            return booked
        asked = read_followup(message, talk)
        if asked is None and talk.waiting and talk.ours and about_a_result(message):
            return self._ask_again(talk, language)
        if asked is None:
            return Reply("handover", language=language, handed=message)
        return await self._say(talk, answer(asked, talk, language, stored=self.stored), message, language)

    # ------------------------------------------------------------------------------------------------ safety
    def _safety(self, talk: Conversation, message: str, language: str) -> Reply | None:
        """Emergencies first, as everywhere (the shared rules of ``medmind.safety.guard`` and this guard's own)."""
        if talk.asked == "still_now":
            talk.asked = None
            if offer_answer(message) == "accept" or names(message, ("مستمر", "دلوقتي", "still", "now")) and offer_answer(message) != "reject":
                return Reply("safety", self.guard._critical_message(language=language), language, urgent=True)
        if not message:
            return None
        found = self.guard.check_text(message=message, language=language)
        if found.urgency == SafetyUrgency.CRITICAL:
            return Reply("safety", found.message_to_patient, language, urgent=True)
        if found.urgency == SafetyUrgency.NEEDS_CONFIRMATION and not MEANING.search(norm(message)):
            talk.asked = "still_now"
            return Reply("safety", found.message_to_patient, language)
        return None

    # ------------------------------------------------------------------------------------------------ images
    async def _images(self, key: str, talk: Conversation, message: str, images: list[Image], language: str) -> Reply:
        extra, images = images[max_images():], images[:max_images()]
        new, first_of = [], {}
        for image in images:
            talk.images += 1
            seen, known = Seen(talk.images, image), talk.same_image(image.sha256)
            if known is not None or image.sha256 in first_of:
                seen.status, seen.exam, seen.same_as = "duplicate", known, known.number if known else first_of[image.sha256]
            first_of.setdefault(image.sha256, seen.number)
            talk.waiting = [w for w in talk.waiting if w.sha256 != image.sha256]                   # sent again while it waited: asked about once
            new.append(seen)
        await look_at_all([s for s in new if s.status != "duplicate"], reader=self.reader, named=exam_types_named(message), limit=self.max_bytes, labs_allowed=self.labs_allowed)
        for seen in new:
            if seen.status in ("question", "consent"):
                if len(talk.waiting) >= MAX_WAITING or not await self._keep(key, seen):
                    seen.status, seen.reason = "failed", "temporary"
                else:
                    talk.waiting.append(WaitingImage(number=seen.number, filename=seen.image.filename[:120], sha256=seen.image.sha256, content_type=seen.image.content_type,
                                                     candidates=list(seen.route.candidates), need="consent" if seen.status == "consent" else "type", sure=seen.route.action == "analyse"))
        reply = await self._results(talk, new, message, language)
        if extra:
            reply.text += "\n\n" + pick(language, f"قريت أول {len(images)} صور بس. ممكن تبعت الباقي في رسالة تانية.", f"I read the first {len(images)} images only. You can send the rest in another message.")
        return reply

    async def _keep(self, key: str, seen: Seen) -> bool:
        try:
            await self.store.keep_image(key, seen.image.sha256, seen.image.data)
            return True
        except Exception as exc:  # noqa: BLE001 - asked to send it again instead
            logger.warning("diagnostic_image_not_kept error_type=%s", type(exc).__name__)
            return False

    async def _results(self, talk: Conversation, new: list[Seen], message: str, language: str, *, continued: bool = False) -> Reply:
        """``continued``: these images were sent earlier and waited; the summary and the next question cover the examinations already explained too."""
        several, first_time = talk.images > 1, not talk.exams
        done = [s for s in new if s.status == "explained"]
        for seen in done:
            talk.add(seen.exam)
        repeated = [s for s in new if s.status == "duplicate" and s.exam is not None]
        shown = done + (repeated if not done else [])
        gate, started = asyncio.Semaphore(at_once()), time.perf_counter()

        async def said(seen: Seen) -> tuple[str, str]:
            async with gate:
                return await write(explain(seen.exam, language), models=self.models, language=language, question=message if len(new) == 1 else "")

        texts = dict(zip((s.number for s in shown), await asyncio.gather(*(said(s) for s in shown))))
        wording = round((time.perf_counter() - started) * 1000, 1)
        parts, heading = [], len(new) > 1
        for seen in new:
            if seen.number in texts:
                text = texts[seen.number][0]
                if seen.status == "duplicate":
                    text = pick(language, f"دي نفس صورة رقم {seen.same_as} اللي بعتها قبل كده.", f"This is the same as image {seen.same_as} that you sent before.") + "\n" + text
            elif seen.status == "duplicate":
                text = pick(language, f"دي نفس صورة رقم {seen.same_as}.", f"This is the same as image {seen.same_as}.")
            elif seen.status in ("question", "consent"):
                continue
            else:
                text = not_read(seen.reason or "temporary", language)
            label = pick(language, f"صورة {seen.number}", f"Image {seen.number}") + (f" - {title(seen.exam, language)}" if seen.exam is not None else "")
            parts.append(f"{label}\n{text}" if heading else text)
        both = summary(talk.exams if continued and done else [s.exam for s in done], language)
        if both:
            parts.append(both)
        if done:
            talk.focus, talk.topic = list(dict.fromkeys([s.number for s in done] + ([e.number for e in talk.exams] if continued else []))), None
            asked = read_followup(message, talk) if message else None
            talk.booking_wanted = talk.booking_wanted or wants_booking(message)
            if talk.booking_wanted and not talk.waiting:                       # "شوف الأشعة واحجزلي": the results first, then one question about the booking
                talk.booking_wanted = False
                talk.choices = list(dict.fromkeys(specialty(e, language)[1] for e in (talk.exams if continued else [s.exam for s in done])))
                parts.append(self._offer_booking(talk, language))
            elif asked is not None and asked.kind in _ALSO_ANSWERED and not talk.waiting:
                extra = answer(asked, talk, language)
                talk.choices = list(extra.offers)
                parts.append(extra.text)
            elif first_time and not talk.waiting:
                parts.append(pick(language, "لو فيه كلمة أو قيمة مش واضحة، ممكن السؤال عنها هنا.", "If any word or value is not clear, just ask."))
        elif message and wants_booking(message) and talk.waiting:
            talk.booking_wanted = True
        elif repeated:
            talk.focus = [s.exam.number for s in repeated]
        if talk.waiting:
            parts.append(self._ask(talk, language, several))
        writer = "model" if any(w == "model" for _, w in texts.values()) else "composed"
        return Reply("results" if shown else "question" if talk.waiting else "answer", "\n\n".join(parts), language, new, waiting=bool(talk.waiting), waiting_for=self._waiting_for(talk), writer=writer, timings_ms={"wording": wording})

    # ------------------------------------------------------------------------------------------------ images that wait for the patient
    @staticmethod
    def _to_send(talk: Conversation) -> list[WaitingImage]:
        return [w for w in talk.waiting if w.need == "consent"]

    def _waiting_for(self, talk: Conversation) -> str | None:
        return "lab_consent" if self._to_send(talk) else "image_type" if talk.waiting else None

    def _ask(self, talk: Conversation, language: str, several: bool) -> str:
        """One question: may these be sent (all of them together), else what the first of the others is."""
        send = self._to_send(talk)
        if send:
            return ask_to_send([w.number for w in send], language, several=several, sure=all(w.sure for w in send))
        first = talk.waiting[0]
        return ask_what_it_is([first.number], first.candidates, language, several=several)

    def _ask_again(self, talk: Conversation, language: str) -> Reply:
        lead = pick(language, "عشان أجاوبك محتاج ردك الأول. ", "To answer that, I need your reply first. ")
        return Reply("question", lead + self._ask(talk, language, talk.images > 1), language, waiting=True, waiting_for=self._waiting_for(talk))

    async def _about_waiting(self, key: str, talk: Conversation, message: str, language: str) -> Reply | None:
        """The patient's answer to the open question about the waiting images, or None when the message is about something else."""
        send = self._to_send(talk)
        if not send:
            return await self._what_it_is(key, talk, message, language)
        said = reads_consent(message, [w.number for w in send]) if talk.asked_image else None
        if said is None:
            return None if talk.exams and read_followup(message, talk) is not None and not self._names_a_lab(message) else self._ask_again(talk, language) if about_a_result(message) or self._names_a_lab(message) else None
        agreed, numbers = said
        chosen = [w for w in send if w.number in numbers]
        talk.waiting = [w for w in talk.waiting if w not in chosen]
        seen = []
        for image in chosen:
            data = await self.store.image(key, image.sha256) if agreed else None
            await self.store.drop_image(key, image.sha256)
            one = Seen(image.number, Image(image.filename, image.content_type, data or b""))
            if not agreed:
                one.status, one.reason = "refused", "no_consent"
            elif data is None:
                one.status, one.reason = "failed", "expired"
            else:
                one.route, one.consent = Route("analyse", LAB, by="image" if image.sure else "patient"), Consent(image.sha256)
            seen.append(one)
        await look_at_all([s for s in seen if s.route is not None], reader=self.reader, named=(), limit=self.max_bytes, labs_allowed=self.labs_allowed)
        return await self._results(talk, seen, "", language, continued=True)

    @staticmethod
    def _names_a_lab(message: str) -> bool:
        return LAB in exam_types_named(message) and offer_answer(message) is None and not generic_booking(message) and len(norm(message).split()) <= 5

    async def _what_it_is(self, key: str, talk: Conversation, message: str, language: str) -> Reply | None:
        first, said = talk.waiting[0], offer_answer(message) if talk.asked_image else None
        named = exam_types_named(message)
        chosen = [n for n in named if n in first.candidates]
        if len(chosen) != 1 and said == "accept" and len(first.candidates) == 1:
            chosen = list(first.candidates)
        unsure = names(message, ("مش عارف", "مش عارفه", "معرفش", "ماعرفش", "ولا واحده", "حاجه تانيه", "don't know", "not sure", "neither", "none", "something else"))
        if len(chosen) != 1 and not unsure and said != "reject" and (not named or len(chosen) > 1 or read_followup(message, talk) is not None):
            return None
        if chosen == [LAB]:                                                        # it is a lab report: it still may not be sent without the patient's agreement
            if self.labs_allowed:
                first.need, first.sure = "consent", True
                return Reply("question", self._ask(talk, language, talk.images > 1), language, waiting=True, waiting_for="lab_consent")
            chosen, blocked = [], "labs_not_allowed"
        else:
            blocked = "unsupported"
        talk.waiting.pop(0)
        data = await self.store.image(key, first.sha256) if len(chosen) == 1 else None
        await self.store.drop_image(key, first.sha256)
        seen = Seen(first.number, Image(first.filename, first.content_type, data or b""))
        if len(chosen) != 1:
            seen.status, seen.reason = "refused", blocked
        elif data is None:
            seen.status, seen.reason = "failed", "expired"
        else:
            seen.route = Route("analyse", chosen[0], by="patient")
            await look_at_all([seen], reader=self.reader, named=(), limit=self.max_bytes)
        return await self._results(talk, [seen], "", language, continued=True)

    # ------------------------------------------------------------------------------------------------ booking belongs to the Global Booking Agent
    def _booking(self, talk: Conversation, message: str, language: str) -> Reply | None:
        def hand(search: str) -> Reply:
            talk.choices = []
            return Reply("handover", language=language, handed=pick(language, f"عايز أحجز مع دكتور {search}", f"I want to book with a {ENGLISH.get(search, search)} doctor"))

        choices = talk.choices if talk.ours else []
        if choices:
            named = [c for c in choices if names(message, (c, c.split()[0], ENGLISH.get(c, c)))]
            said = offer_answer(message)
            if len(named) == 1 and len(norm(message).split()) <= 8:
                return hand(named[0])
            if said == "accept" and len(choices) == 1:
                return hand(choices[0])
            if said == "accept":
                return Reply("answer", self._which_doctor(talk, choices, language), language)
            if said == "reject":
                talk.choices = []
                return Reply("answer", pick(language, "تمام. لو احتجت أي توضيح عن النتيجة أنا موجود.", "Okay. If you need anything explained about the result, I'm here."), language)
        if talk.exams and talk.ours and generic_booking(message):
            exams = [e for n in talk.focus if (e := talk.exam(n))] or talk.exams
            wanted = list(dict.fromkeys(specialty(e, language)[1] for e in exams))
            if len(wanted) == 1:
                return hand(wanted[0])
            talk.choices = wanted
            return Reply("answer", self._which_doctor(talk, wanted, language), language)
        return None

    def _offer_booking(self, talk: Conversation, language: str) -> str:
        if len(talk.choices) > 1:
            return self._which_doctor(talk, talk.choices, language)
        doctor = talk.choices[0]
        return pick(language, f"وبالنسبة للحجز، الأنسب هنا دكتور {doctor}. أدورلك على ميعاد معاه؟", f"About the booking: the right doctor here is one in {ENGLISH.get(doctor, doctor)}. Shall I look for an appointment?")

    @staticmethod
    def _which_doctor(talk: Conversation, choices: Sequence[str], language: str) -> str:
        options = []
        for choice in choices:
            about = pick(language, " و", " and ").join(dict.fromkeys(title(e, language) for e in talk.exams if specialty(e, language)[1] == choice))
            options.append(pick(language, f"دكتور {choice} عشان {about}", f"{ENGLISH.get(choice, choice)} for the {about}"))
        return pick(language, "نبدأ بأنهي دكتور: " + "، ولا ".join(options) + "؟", "Which one first: " + ", or ".join(options) + "?")

    # ------------------------------------------------------------------------------------------------ an answer about the results
    async def _say(self, talk: Conversation, draft: Draft, message: str, language: str) -> Reply:
        started, passages = time.perf_counter(), []
        if draft.look_up and self.knowledge is not None and self.models is not None:
            try:
                passages = list(await self.knowledge(draft.look_up, language))
            except Exception as exc:  # noqa: BLE001 - the answer stands without it
                logger.warning("diagnostic_knowledge_failed error_type=%s", type(exc).__name__)
        looked = time.perf_counter()
        text, writer = await write(draft, models=self.models, language=language, question=message, passages=[p.text for p in passages if p.text])
        sources = list(dict.fromkeys(p.title for p in passages)) if writer == "model" else []
        # the sources are for the channel to show as it likes (``Reply.sources``); they are not written into the patient's text
        talk.focus = list(draft.exams) or talk.focus
        talk.topic, talk.choices = draft.topic, list(draft.offers)
        return Reply("answer", text, language, writer=writer, sources=sources, sources_reviewed=all(p.reviewed for p in passages) if sources else None,
                     timings_ms={"knowledge": round((looked - started) * 1000, 1), "wording": round((time.perf_counter() - looked) * 1000, 1)})
