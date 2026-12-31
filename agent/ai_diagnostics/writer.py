"""The wording of an answer by the language model: Qwen first, GPT as the fallback, through the application's one model gateway.

The model receives the composed answer, the structured facts and, when there is any, a passage of the medical information; never an image, a
file name, a model's score or an identifier (the clients themselves also mask identifiers in the patient's own words). It may reword; it may not
add. ``checked`` refuses an answer that has another number, loses a value or its direction, names another finding, sounds certain, suggests a
treatment, talks about the technology or changes the language. A refused answer counts as unusable, so the other model is asked; when neither
can be used the composed text is sent as it is.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from typing import Any, Protocol

from ai_diagnostics.exams import EXAMS, LAB
from ai_diagnostics.explanation import Draft
from ai_diagnostics.followup import names

logger = logging.getLogger("uvicorn.error")

MAX_REPLY = 3200


class Rejected(ValueError):
    """The model's answer may not be used; the reason is one of this module's fixed words."""


class Models(Protocol):
    async def complete(self, system_prompt: str, user_content: str, parse: Any) -> Any: ...


SYSTEM = """You are the friendly medical assistant of a clinic, writing to a patient about results that were already produced by other systems.
You receive JSON: "language", "patient_message", "answer" (a complete, approved answer), "facts", and sometimes "medical_information".
Write the reply the patient reads. Rules:
- "task" is "reword": say what "answer" says. Reword it so it is warm, clear and natural, and fits the patient's message. Never add a finding, a number, a cause, a test, a medicine, a dose or advice that is not in the input. "medical_information" may be used to explain a term, without its numbers or its ranges.
- "task" is "question": answer only what the patient asks, in two to four sentences, from "answer" and "facts". When they do not hold the answer, say that this result does not show it and that a doctor can tell after an examination.
- Keep every number exactly as written, and whether a value is below or above its range. A value that was not compared is only stated: never call it high, low, good or bad. Keep one line starting with "•" for each value when "answer" has such lines.
- Keep uncertainty: a finding is only possible or preliminary. Never say the patient has a disease, that an examination is completely normal, or that something is confirmed.
- language "ar": natural spoken Egyptian Arabic, the way a kind doctor's assistant talks, not formal Arabic and not slang. Use words that suit a man or a woman when you can. language "en": simple, warm English. Never mix, except medical terms.
- No greeting, no name, no heading, no bold. Do not repeat a warning, and do not mention artificial intelligence, models, analysis systems, confidence or percentages of certainty.
- Do not make it longer than "answer". Do not ask a question that "answer" does not ask.
Return JSON only: {"reply": "..."}"""

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")
_NUMBER = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?")
_TECH = re.compile(r"موديل|نموذج|الخوارزم|ذكاء (?:ال)?اصطناعي|نسب[هة] (?:ال)?ثق[هة]|تصنيف|\bmodels?\b|\bconfidence\b|\balgorithm|\bAI\b|\bartificial intelligence|\bclassif|efficientnet|sha256|\bjson\b|\blatency|\bversion\b", re.I)
_CERTAIN = re.compile(r"طبيعي(?:ه|ة)? (?:تماما|تمامًا|خالص|100)|سليم(?:ه|ة)? (?:تماما|تمامًا|خالص|100|ميه)|مفيش (?:اي|أي) (?:مشكله|مشكلة|مرض|حاجه وحشه|قلق)|100 ?%|مؤكد إن|اتأكد إن عندك|أكيد عندك|انت مصاب|إنت مصاب|حضرتك مصاب|التشخيص هو|تشخيصك"
                      r"|\bcompletely (?:normal|healthy|clear)|\bperfectly (?:normal|healthy)|\btotally normal|\bnothing (?:is )?wrong|\byou (?:definitely |clearly )?have (?:a |an )?(?:glioma|meningioma|tumou?r|pneumonia|cyst|kidney stone|stone|cancer|anemia|diabetes)|\byour diagnosis is|\bdiagnosed with|\bconfirms? that you", re.I)
_TREAT = re.compile(r"مضاد حيوي|كورتيزون|مسكن|باراسيتامول|بروفين|أقراص|اقراص|كبسول|حقن[هة]|جرعه|جرعة|مكمل(?:ات)? (?:حديد|غذائي)|(?:خد|خدي|تاخد|تاخدي|ابدأ|ابدئي) (?:حديد|دوا|علاج|فيتامين)|\bantibiotic|\bibuprofen|\bparacetamol|\bcorticosteroid|\bstatin|\bmetformin|\binsulin"
                    r"|\btablets?\b|\bcapsules?\b|\bdos(?:e|age)\b|\bsupplements?\b|\bmg\b(?! ?/)|\btake (?:iron|vitamin|medic)", re.I)
_TENTATIVE = re.compile(r"احتمال|محتمل|ممكن|مبدئي|بتشير|يشير|تشير|\bpossib|\bmay\b|\bmight\b|\bpreliminary|\bsuggest|\bcould be", re.I)
_LOW = re.compile(r"[اأ]قل|منخفض|ناقص|نقص|قليل|تحت|\bbelow\b|\blow(?:er)?\b|\bunder\b", re.I)
_HIGH = re.compile(r"[اأ]على|[اأ]علي|مرتفع|عالي|زياد[هة]|زايد|ارتفاع|فوق|\babove\b|\bhigh(?:er)?\b|\bover\b|\braised\b|\belevated\b", re.I)


def _numbers(text: str) -> set[str]:
    return {n.rstrip("0").rstrip(".") if "." in n else n for n in _NUMBER.findall(text.translate(_ARABIC_DIGITS).replace(",", ""))}


def _findings_in(text: str) -> set[str]:
    named = {f"{e.key}:{f.key}" for e in EXAMS.values() if e.key != LAB for f in e.findings.values() if f.seen and names(text, f.words)}
    return {n for n in named if not n.endswith("kidney_ct:tumor")}               # "ورم" / "tumor" is also part of the brain findings' names


def checked(reply: Any, draft: Draft, language: str, question: str = "") -> str:
    """The reply, or ``Rejected``."""
    if not isinstance(reply, str) or not (text := reply.strip()):
        raise Rejected("empty")
    text = re.sub(r"\*\*|__|^#+ ", "", text, flags=re.M)
    if len(text) > min(MAX_REPLY, max(260, int(len(draft.text) * 1.6))):
        raise Rejected("too_long")
    arabic, latin = len(re.findall(r"[ء-ي]", text)), len(re.findall(r"[A-Za-z]", text))
    if (language == "en" and arabic) or (language != "en" and arabic < latin / 2):
        raise Rejected("language")
    given = " ".join((draft.text, json.dumps(draft.facts, ensure_ascii=False)))      # not the medical information: its general ranges are not this report's
    if _numbers(re.sub(r"(?m)^\s*\d{1,2}[.)-]\s", "", text)) - _numbers(given):        # "1. " at the start of a line is a list, not a value
        raise Rejected("new_number")
    if _TECH.search(text):
        raise Rejected("technology")
    if _CERTAIN.search(text):
        raise Rejected("certainty")
    if _TREAT.search(text) and not _TREAT.search(draft.text):
        raise Rejected("treatment")
    if _findings_in(text) - _findings_in(given) - _findings_in(question):
        raise Rejected("new_finding")
    if draft.tentative and not _TENTATIVE.search(text) and (draft.kind != "general" or _findings_in(text)):
        raise Rejected("not_tentative")
    lines = [line for line in re.split(r"\n+", text.translate(_ARABIC_DIGITS)) if line.strip()]
    for value, flag in draft.values if draft.kind != "general" else ():
        value = value.rstrip("0").rstrip(".") if "." in value else value
        about = [line for line in lines if value in _numbers(line)]
        if not about:
            raise Rejected("value_lost")
        if flag not in ("low", "high"):                                       # shown without a judgement: none may be added
            judged = {v.rstrip("0").rstrip(".") if "." in v else v for v, f in draft.values if f in ("low", "high")}
            printed = " ".join(line for line in draft.text.split("\n") if value in _numbers(line) and not judged & _numbers(line))
            for line in about:
                if not judged & _numbers(line) and any(p.search(line) and not p.search(printed) for p in (_LOW, _HIGH)):
                    raise Rejected("direction_added")
            continue
        right, wrong = (_LOW, _HIGH) if flag == "low" else (_HIGH, _LOW)
        if not any(right.search(line) for line in about) or (len(draft.values) > 1 and all(wrong.search(line) and not right.search(line) for line in about)):
            raise Rejected("direction_lost")
    if text.count("؟") + text.count("?") > draft.text.count("؟") + draft.text.count("?"):
        raise Rejected("new_question")
    return text


async def write(draft: Draft, *, models: Models | None, language: str, question: str = "", passages: Sequence[str] = ()) -> tuple[str, str]:
    """(the reply, who wrote it: "model" or "composed"). Never raises: without a usable model the composed answer is sent."""
    if draft.fixed or models is None:
        return draft.text, "composed"
    content = json.dumps({"language": language, "task": "question" if draft.kind == "general" else "reword", "patient_message": question[:600], "answer": draft.text, "facts": draft.facts, **({"medical_information": list(passages)} if passages else {})}, ensure_ascii=False)

    def parse(raw: str) -> str:
        data = json.loads(raw)
        return checked(data.get("reply") if isinstance(data, dict) else None, draft, language, question)

    try:
        return await models.complete(SYSTEM, content, parse), "model"
    except Exception as exc:  # noqa: BLE001 - both models failed or gave an unusable answer (the gateway logged why)
        logger.warning("diagnostic_wording_composed error_type=%s", type(exc).__name__)
        return draft.text, "composed"


__all__ = ["Models", "Rejected", "checked", "write"]
