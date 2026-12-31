"""C-2 (the conversation audit, your decision D-UX3; 21 Nov): the reply model words the server's choice steps, the lists stay the server's.

A choice step (the provider's doctors, a doctor's services, the branches, the numbered times) is written by the server (C-1) and is the
ONLY truth: its numbered lines carry the ids the next turn picks from. Here the reply model may re-word the sentences AROUND that list:
the lead (what was chosen, what is next) and the question, like an Egyptian receptionist says them. Nothing else changes:

  * the model never sees a name: every name of the step (place, doctor, specialty, services, branch, day) is a token ({PLACE}, {DOCTOR},
    {SERVICE}, {BRANCH}, {DATE}, ...); it writes tokens, the server puts the names back;
  * the numbered lines, any server line between them and the question, and «ولسه مفيش حاجة اتحجزت.» are put back EXACTLY;
  * checks (any failure: the C-1 text, unchanged): every token of the server's lead is kept and no other appears; no digit; no Latin
    word in Arabic and no Arabic in English; no booking, payment or price claim, gendered address, slash form, internal word or search
    jargon (the reply generator's own rules); no availability talk before the times; ONE question, not asked in the same words in the
    last two replies (C-3), and at most one «حضرتك»; short.
  * a one-entry list is never re-worded (its plain "yes" matches the server's question).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

logger = logging.getLogger("uvicorn.error")

_LIST_LINE = re.compile(r"^\s*\d{1,2}\.\s")
_TAILS = ("ولسه مفيش حاجة اتحجزت.", "لسه مفيش حاجة اتحجزت.", "Nothing has been booked yet.", "Nothing is booked yet.")
_TOKEN = re.compile(r"\{[A-Z_]+\d*\}")
# p103: before the times only a CLAIM of availability is refused ("متاح", "available"); naming the next step ("نشوف المواعيد") is fine
_AVAILABILITY = re.compile(r"متاح|فاضي|متوفر|\bavailable\b|\bfree\b|\bopen\b|\bvacan", re.I)
# p103 (the places step): the model never counts and never says what ALL the places have (each place's own line says it)
_COUNT_WORDS = re.compile(r"(?<![\u0621-\u064A])(?:واحد|واحدة|اتنين|تلات|تلاتة|أربع|اربع|أربعة|خمس|خمسة|ستة|سبع|سبعة|تمان|تسع|عشر|"
                          r"مكانين|دكتورين|ميعادين|كلهم|كلها|كل\s+الأماكن)(?![\u0621-\u064A])|"
                          r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|both|all\s+of\s+them|every\s+place)\b", re.I)
_OPTIONAL_TOKENS = {"{SPECIALTY}"}                       # a detail of the doctor's line: the doctor is the fact
_ARABIC_LETTER = re.compile(r"[ء-ي]")
_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
# a doctor's title followed by a name the model typed (a token after the title is fine: it was removed from ``bare`` first)
_TYPED_NAME = re.compile("(?<![\u0621-\u064A])د\\.\\s*[\u0621-\u064A]|\\bDr\\.?\\s+[A-Za-z]")   # «د. <name>» / "Dr. <name>": only tokens
_CAPITALISED = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]+")
# p103: a day is said only with {DATE} (the model never names a day itself: it could be the wrong one)
_DAY_WORDS = re.compile(r"(?<![\u0621-\u064A])(?:النهارده|النهاردة|بكره|بكرة|الحد|الأحد|الاحد|الاتنين|الإثنين|التلات|الثلاثاء|الأربع|"
                        r"الاربع|الخميس|الجمعة|الجمعه|السبت)(?![\u0621-\u064A])|\b(?:today|tomorrow|sunday|monday|tuesday|"
                        r"wednesday|thursday|friday|saturday)\b", re.I)

FRAMING_PROMPT = """
You are the voice of an experienced, warm Egyptian clinic receptionist at MedMind. The server has ALREADY decided this step and wrote
it plainly; you only say its two framing parts better, as a real receptionist would, in FACTS.reply_language
(ar = natural Egyptian colloquial in Arabic letters, never Modern Standard Arabic; en = plain English).

FACTS.server_lead says what was just chosen or found and what comes next; FACTS.server_question is the question after the list.
The numbered list (FACTS.list_size entries) is shown between your lead and your question by the server: never write it, never number
anything, never repeat its entries.

Rules:
- Same facts, nothing added: keep EVERY token of server_lead ({PLACE}, {DOCTOR}, {SERVICE}, {BRANCH}, {DATE} ...), exactly as written,
  and use no other token. Never type a name, a number, a day, a time, a price or an availability yourself.
- Short and natural: the lead at most two short sentences, the question ONE short question. Not every reply starts with «تمام»;
  vary it or start straight with the content. Use «حضرتك» at most once, and only if it reads naturally.
- The question asks the same thing as server_question (which entry of the list), in your own words; never in the same words as one of
  FACTS.recent_questions.
- The patient's gender is unknown: no verb, adjective or pronoun aimed at the patient that changes with gender (not تحب, عايز, تختار,
  محتاج), no slash forms. Use a noun question ("أنهي فرع أنسب؟"), "we" wording ("نختار أنهي واحد؟") or «حضرتك» with a third-person verb.
- Never say anything is booked, reserved, confirmed or paid, and never mention the system, the list, results or matches.
- Say that something is available, free or open only when server_lead says it, about the same thing.
- FACTS.step "places": the server's list shows each place with its own day and time; never count the places and never say what all of
  them have; say what was searched for (only with the tokens given: never type a specialty, a place or a day) and ask which place
  suits the patient. If the patient just changed something (another day,
  another place), say it briefly and naturally.
Return JSON only: {"lead": "...", "question": "..."}
""".strip()


def framing_enabled() -> bool:
    """Off unless GLOBAL_REPLY_FRAMING=on: the server's own lists are short and natural now, and a second wording costs the patient a model call and
    can lose a condition the list states ("في الوقت المطلوب", "أقرب")."""
    from medmind.engine.discovery.replies.generator import reply_generation_enabled

    return reply_generation_enabled() and os.getenv("GLOBAL_REPLY_FRAMING", "off").strip().lower() not in ("off", "0", "false", "no")


@dataclass
class Parts:
    lead: list[str]
    block: list[str]
    middle: list[str]          # server lines between the list and the question (kept as they are)
    question: str
    tail: str                  # «ولسه مفيش حاجة اتحجزت.» / "Nothing has been booked yet." when the question carried it


def split_fixed(text: str) -> Parts | None:
    """The fixed reply as lead / numbered list / middle / question, or None when it is not one list with a question after it."""
    lines = [line for line in str(text or "").split("\n")]
    numbered = [n for n, line in enumerate(lines) if _LIST_LINE.match(line)]
    if len(numbered) < 2 or numbered != list(range(numbered[0], numbered[-1] + 1)) or numbered[-1] == len(lines) - 1:
        return None
    lead, block, after = lines[:numbered[0]], lines[numbered[0]:numbered[-1] + 1], lines[numbered[-1] + 1:]
    if not lead or not after:
        return None
    question, tail = after[-1].strip(), ""
    for marker in _TAILS:                                   # the longest first: «ولسه …» before «لسه …»
        if question.endswith(marker) and question != marker:
            question, tail = question[: -len(marker)].strip(), marker
            break
    if not question.endswith(("؟", "?")):
        return None
    return Parts(lead=lead, block=block, middle=after[:-1], question=question, tail=tail)


def tokenize(text: str, names: Mapping[str, str]) -> str:
    """Every name replaced by its token, the longest names first (a branch label before the branch name it contains)."""
    for token, name in sorted(names.items(), key=lambda item: -len(item[1])):
        if name:
            text = text.replace(name, token)
    return text


def untokenize(text: str, names: Mapping[str, str]) -> str:
    for token, name in names.items():
        text = text.replace(token, name)
    return text


_DOUBLE_TITLE = re.compile(r"(?<![\u0621-\u064A])(?:ال)?دكتور(?:ة)?\s+(\{DOCTOR\})|\b(?:the\s+)?(?:doctor|Dr\.?)\s+(\{DOCTOR\})", re.I)
# facts no step gives the model (live 15:0x: «عنوانه {PLACE_NAME}»: a place's name said to be its address)
_UNGIVEN_FACT = re.compile(r"عنوان|سعر|أسعار|تمن|بكام|تليفون|موبايل|واتساب|تحضير|صيام|تعليمات|\baddress\b|\bprice|\bcost|\bphone\b|"
                           r"\bfee|\bprepar|\bfast(?:ing)?\s+(?:for|before)|\binstructions?\b", re.I)


def _undouble_title(text: str) -> str:
    """«الدكتور {DOCTOR}» -> «{DOCTOR}» ({DOCTOR} already starts with «د.» / "Dr.")."""
    return _DOUBLE_TITLE.sub(lambda m: m.group(1) or m.group(2), text)


def _family(token: str) -> str:
    return token.replace("_NAME}", "}")


class FramingRejected(ValueError):
    """The model's framing broke a rule: the server's text is used (the reason is one of this module's fixed phrases)."""


_PHRASE_TOKEN = re.compile(r"\{[A-Z_]+\d*\}|[^\s:،,.؟?!—\-«»\"()]+")


def _availability_phrases(text: str) -> list[tuple[str, ...]]:
    """Each availability word with the two words or tokens after it (e.g. ('المتاح', 'هنا', '{DOCTOR}'))."""
    # «والمتاح» / «فالمتاح»: the conjunction joined to the word is not part of the phrase
    words = [re.sub(r"^[وف](?=ال|متاح|فاضي|متوفر)", "", w) for w in _PHRASE_TOKEN.findall(text or "")]
    return [tuple(w.casefold() for w in words[i:i + 3]) for i, w in enumerate(words) if _AVAILABILITY.fullmatch(w) or
            (not w.startswith("{") and _AVAILABILITY.search(w))]


def _new_availability(model_text: str, server_lead: str) -> bool:
    """p110 (fix 4, live 15:3x / 16:0x: every service-list wording refused for «المتاح هنا: {DOCTOR}», the SERVER's own words for the
    place's only doctor): before the times, an availability word is allowed ONLY where the model repeats the server's own phrase
    exactly (the word and the two words or tokens after it) and no more often than the server says it; anything else is a new claim."""
    allowed: dict[tuple[str, ...], int] = {}
    for phrase in _availability_phrases(server_lead):
        allowed[phrase] = allowed.get(phrase, 0) + 1
    for phrase in _availability_phrases(model_text):
        if allowed.get(phrase, 0) <= 0:
            return True
        allowed[phrase] -= 1
    return False


def _name_said_twice(text: str, server_text: str, names: Mapping[str, str] | None) -> bool:
    """p111 (p110 fix 3, live 18:0x: «في {BRANCH}. دي مواعيد {BRANCH} …»): a name is said at most as often as the server's own text says it
    (at least once); and a place is not named beside a branch whose name already holds it («معمل الشفاء العام» + «معمل الشفاء العام -
    مصر الجديدة»), unless the server's own text does that."""
    said = [_family(t) for t in _TOKEN.findall(text)]
    given = [_family(t) for t in _TOKEN.findall(server_text)]
    if any(said.count(f) > max(1, given.count(f)) for f in set(said)):
        return True
    if not names or not ({"{PLACE}", "{BRANCH}"} <= set(said)) or {"{PLACE}", "{BRANCH}"} <= set(given):
        return False
    places = [names.get(t, "") for t in ("{PLACE}", "{PLACE_NAME}")]
    branches = [names.get(t, "") for t in ("{BRANCH}", "{BRANCH_NAME}")]
    return any(p and b and p in b for p in places for b in branches)


def check_framing(lead: str, question: str, *, server_lead: str, tokens: Sequence[str], language: str, step: str,
                  recent: Sequence[str], server_question: str = "", names: Mapping[str, str] | None = None) -> None:
    from medmind.engine.discovery.replies.generator import (
        _BANNED, _GENDERED_RE, _INTERNAL, _SEARCH_JARGON, _SLASH_FORM, _question_key, questions_of,
    )

    text = f"{lead} {question}"
    if not lead.strip() or not question.strip():
        raise FramingRejected("empty part")
    if len(lead) > 260 or len(question) > 140 or "\n" in question:
        raise FramingRejected("too long")
    used, needed = set(_TOKEN.findall(text)), set(_TOKEN.findall(server_lead))
    if not used <= set(tokens):
        raise FramingRejected("a token that is not in the facts")
    # {BRANCH_NAME} names the same branch as {BRANCH} (without its area), {PLACE_NAME} the same place as {PLACE} (without its kind)
    if not {_family(t) for t in needed - _OPTIONAL_TOKENS} <= {_family(t) for t in used}:
        raise FramingRejected("a fact of the server's lead is missing")
    if _name_said_twice(text, f"{server_lead} {server_question}", names):
        raise FramingRejected("a name said twice")
    bare = _TOKEN.sub(" ", text)
    if re.search(r"\d", bare):
        raise FramingRejected("a number")
    if _LIST_LINE.search(lead) or any(_LIST_LINE.match(line) for line in lead.split("\n")):
        raise FramingRejected("a list")
    if language == "ar" and _LATIN_WORD.search(bare):
        raise FramingRejected("Latin words in Arabic")
    if language == "en" and _ARABIC_LETTER.search(bare):
        raise FramingRejected("Arabic in English")
    lowered = bare.casefold()
    if any(re.search(p, lowered) for p in _BANNED) or re.search(r"اتحجز|محجوز|حجزنا|\bbooked\b|\breserved\b|\bconfirmed\b", lowered):
        raise FramingRejected("booking claim")
    if _TYPED_NAME.search(bare) or (language == "en" and _CAPITALISED.search(bare)):
        raise FramingRejected("a name typed by the model")      # names come from tokens only
    if _DAY_WORDS.search(bare):
        raise FramingRejected("a day typed by the model")       # p103: days come from {DATE} only
    if _GENDERED_RE.search(bare) or _SLASH_FORM.search(bare):
        raise FramingRejected("gendered address form")
    if _INTERNAL.search(bare) or _SEARCH_JARGON.search(bare) or re.search(r"القايمة|القائمة|\bthe list\b|\bresults?\b", lowered):
        raise FramingRejected("internal word")
    if _UNGIVEN_FACT.search(bare):
        raise FramingRejected("a fact the step does not give")
    if step != "times" and _new_availability(lead + " " + question, server_lead):
        raise FramingRejected("availability before the times")
    if step == "places" and _COUNT_WORDS.search(bare):
        raise FramingRejected("a count or a claim about every place")
    asked = questions_of(question)
    if len(asked) != 1 or questions_of(lead):
        raise FramingRejected("not exactly one question")
    if _question_key(asked[0]) in {_question_key(q) for q in recent}:
        raise FramingRejected("a question of the last replies is repeated")
    if text.count("حضرتك") > 1:
        raise FramingRejected("more than one «حضرتك»")


async def frame(models: Any, *, text: str, names: Mapping[str, str], language: str, step: str, message: str,
                history: Sequence[Mapping[str, str]], outcome: dict | None = None) -> str | None:
    """The fixed ``text`` with its lead and question re-worded by the reply model; None (the text stays) on any failure."""
    from medmind.engine.discovery.replies.natural_text import tidy
    from medmind.engine.discovery.replies.generator import recent_questions

    parts = split_fixed(text)
    if parts is None or models is None:
        return None
    names = {token: name for token, name in names.items() if name}
    server_lead = tokenize("\n".join(parts.lead), names)
    server_question = tokenize(parts.question, names)
    recent = recent_questions(history)
    facts = {
        "reply_language": language, "step": step, "patient_message": str(message or "")[:300],
        "server_lead": server_lead, "server_question": server_question, "list_size": len(parts.block),
        "tokens": sorted(names), "recent_questions": recent,
    }
    tokens = list(names)
    rejected: list[str] = []                       # p103: this module's fixed reasons (never the model's words), for the report

    def parse(raw: str) -> tuple[str, str]:
        start, end = raw.find("{"), raw.rfind("}")
        data = json.loads(raw[start:end + 1]) if start >= 0 and end > start else {}
        lead, question = " ".join(str(data.get("lead") or "").split()), " ".join(str(data.get("question") or "").split())
        lead, question = _undouble_title(lead), _undouble_title(question)
        try:
            check_framing(lead, question, server_lead=server_lead, tokens=tokens, language=language, step=step, recent=recent,
                          server_question=server_question, names=names)
        except FramingRejected as exc:
            rejected.append(str(exc))
            raise
        return lead, question

    try:
        budget = float(os.getenv("GLOBAL_REPLY_BUDGET_SECONDS", "7") or 7)
    except ValueError:
        budget = 7.0
    try:
        lead, question = await asyncio.wait_for(
            models.complete(FRAMING_PROMPT, json.dumps({"FACTS": facts}, ensure_ascii=False, separators=(",", ":")), parse),
            timeout=max(1.0, min(budget, 30.0)))
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - the server's text is the answer
        reason = str(exc) if isinstance(exc, FramingRejected) else type(exc).__name__
        logger.warning("global_reply_framing_skipped step=%s reason=%s", step, reason)
        if outcome is not None:
            outcome["reason"] = ("rejected: " + "; ".join(dict.fromkeys(rejected))) if rejected else (
                "models_failed" if getattr(exc, "primary_reason", None) else type(exc).__name__)
        return None
    question_line = untokenize(question, names) + (f" {parts.tail}" if parts.tail else "")
    framed = "\n".join([untokenize(lead, names), *parts.block, *parts.middle, question_line])
    logger.info("global_reply_framed step=%s", step)
    return tidy(framed, language)
