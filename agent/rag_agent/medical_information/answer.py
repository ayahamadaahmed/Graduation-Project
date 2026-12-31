"""Grounded answer writing: Qwen primary, GPT fallback, through the EXISTING model gateway (the same
``GlobalPlannerModels`` class, clients and circuit rules as the Global reply writer; its own label "medical", so its own circuit and logs).

The model receives ONLY the numbered passages and the question, and must return JSON {"sufficient", "answer", "sources"}. Code then
checks the answer (``check_answer``); any failure counts as an invalid answer, so the gateway asks the fallback, and if no usable answer
comes the agent writes an EXTRACTIVE answer from the passages themselves. A model answer can therefore never add a dose, a price, a
number that is not in the sources, an uncited claim, or text in the wrong language.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol

from rag_agent.knowledge.validate import _DOSE, _PRICE
from rag_agent.medical_information.prompts import EDUCATION_PROMPT, LANGUAGE_NAMES

MAX_ANSWER_CHARS = 900
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
# common medicine names: an answer may repeat one only when a source says it (the prompt forbids it; this is the check)
_MEDICINE = re.compile(
    r"\b(?:metformin|glucophage|insulin|paracetamol|acetaminophen|panadol|ibuprofen|brufen|aspirin|diclofenac|voltaren|cataflam|amoxicillin|"
    r"augmentin|azithromycin|ciprofloxacin|omeprazole|statins?|atorvastatin|warfarin|prednisone|cortisone|thyroxine|levothyroxine|eltroxin)\b"
    r"|ميتفورمين|جلوكوفاج|[أإا]نسولين|باراسيتامول|بنادول|بروفين|[أا]سبرين|فولتارين|كتافلام|[أا]وجمنتين|كورتيزون|وارفارين|[إا]لتروكسين", re.I)
_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_ARABIC = re.compile(r"[\u0621-\u064A]")
_LATIN = re.compile(r"[A-Za-z]")
_URL = re.compile(r"https?://|www\.", re.I)

# what an answer is ABOUT belongs to the patient; where it comes from, whether it was reviewed and that it is general information belong to the response's
# fields and to the window. A model or a passage may write them all the same: such a sentence is left out. Advice to see a doctor is never one of them.
_ABOUT_THE_ANSWER = re.compile(
    r"^\W*(?:المصدر|المصادر|مصادر|مصدر المعلومات|sources?|references?)\s*[:：]"
    r"|(?:معلومات|معلومة|محتوى|الكلام|الإجابة|الاجابة)[^.!؟?\n]{0,40}(?:مش|ليست?|لا يعتبر|لا تعتبر|لا تعد|لا يعد)\s[^.!؟?\n]{0,30}(?:بديل|تشخيص)"
    r"|(?:لا (?:تغني|يغني)|مش (?:بتغني|بيغني|هتغني)) عن (?:ال)?(?:دكتور|طبيب|كشف|استشار)|محتوى تعليمي تجريبي|لسه ما اتراجع\w* طبي"
    r"|\b(?:this|that|these|the above|information|content|answer)\b[^.!?\n]{0,60}\b(?:not|never)\b[^.!?\n]{0,20}\b(?:diagnosis|substitute|replacement|medical advice)\b"
    r"|\b(?:information|answer|content)\b[^.!?\n]{0,40}\b(?:does|do) not replace\b|\bgraduation[- ]demo educational\b|\bnot yet medically reviewed\b", re.I)
_OFFERS_A_BOOKING = re.compile(
    r"(?:تحب|حابب|أقدر|اقدر|ممكن)[^.!؟?\n]{0,30}(?:أحجز|احجز|تحجز|نحجز|أدور|ادور|أشوفلك|اشوفلك)|\b(?:would you like|shall i|i can|do you want)\b[^.!?\n]{0,40}\b(?:book|appointment|find you)\b", re.I)
_ACT = re.compile(r"طوار[ئي]|فور[اًا]|حال[اًا](?!ت)|[إا]سعاف|\b123\b|راجع|اكشف|لازم (?:دكتور|كشف)|\bemergency|\burgent|\bimmediately|\bright away|\bsee (?:a|your) (?:doctor|clinician)|\bseek\b", re.I)      # always kept
_SENTENCE = re.compile(r"(?:[^.!؟?\n]|\.(?=\d))*(?:[.!؟?]+|\n|$)")


def patient_text(text: str) -> str:
    """The answer alone. When nothing else is left the text stays as it was: an answer is never made empty here."""
    kept = [s for s in _SENTENCE.findall(re.sub(r"\((?:محتوى تعليمي تجريبي|Graduation-demo)[^)]*\)", "", text or "")) if _ACT.search(s) or not (_ABOUT_THE_ANSWER.search(s) or _OFFERS_A_BOOKING.search(s))]
    said = re.sub(r"[ \t]*\n\s*\n\s*", "\n\n", re.sub(r"[ \t]{2,}", " ", "".join(kept))).strip()
    return said or (text or "").strip()


class Completer(Protocol):
    async def complete(self, system_prompt: str, user_content: str, parse: Any) -> Any: ...


class AnswerRejected(ValueError):
    pass


@dataclass(frozen=True)
class Written:
    text: str
    sources: tuple[int, ...]
    sufficient: bool


def build_user_content(question: str, passages: list[dict]) -> str:
    return json.dumps({"question": question, "sources": [
        {"n": i + 1, "title": p["title"], "section": p["section"], "text": p["text"]} for i, p in enumerate(passages)]},
        ensure_ascii=False)


def _json_object(raw: str) -> str:
    """The JSON object inside a reply that wraps it in a code fence or a sentence (a formatting habit, not a wrong answer)."""
    text = str(raw or "").strip()
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if 0 <= start < end else text


def check_answer(raw: str, passages: list[dict], language: str) -> Written:
    try:
        data = json.loads(_json_object(raw))
    except json.JSONDecodeError as exc:
        raise AnswerRejected("not_json") from exc
    if not isinstance(data, dict) or not isinstance(data.get("sufficient"), bool):
        raise AnswerRejected("shape")
    if not data["sufficient"]:
        return Written("", (), False)
    text = str(data.get("answer") or "").strip()
    cited = data.get("sources")
    if not text or len(text) > MAX_ANSWER_CHARS:
        raise AnswerRejected("length")
    if not isinstance(cited, list) or not cited or not all(type(n) is int and 1 <= n <= len(passages) for n in cited):
        raise AnswerRejected("citations")
    if _DOSE.search(text) or _PRICE.search(text) or _URL.search(text):
        raise AnswerRejected("forbidden_content")
    evidence = " ".join(f"{p['title']} {p['section']} {p['text']}" for p in passages).translate(_DIGITS)
    source_numbers = set(_NUM.findall(evidence))
    if any(number not in source_numbers for number in _NUM.findall(re.sub(r"\[\d+\]", "", text).translate(_DIGITS))):
        raise AnswerRejected("ungrounded_number")
    if any(match.group(0).lower() not in evidence.lower() for match in _MEDICINE.finditer(text)):
        raise AnswerRejected("ungrounded_medicine")
    arabic, latin = len(_ARABIC.findall(text)), len(_LATIN.findall(text))
    if (language == "ar" and arabic < latin) or (language == "en" and arabic > 0):
        raise AnswerRejected("language")
    return Written(patient_text(re.sub(r"\s*\[\d+(?:,\s*\d+)*\]", "", text)), tuple(sorted(set(cited))), True)


async def write_answer(models: Completer, question: str, passages: list[dict], language: str, *, prompt: str = EDUCATION_PROMPT) -> Written:
    """Raises whatever the gateway raises when no usable answer came (the caller falls back to the extractive answer)."""
    system = prompt.format(language_name=LANGUAGE_NAMES.get(language, "English"))

    def parse(raw: str) -> Written:
        try:
            return check_answer(raw, passages, language)
        except AnswerRejected as exc:
            from medmind.models.gateway import InvalidOutput

            raise InvalidOutput(f"medical_answer_{exc}") from exc

    return await models.complete(system, build_user_content(question, passages), parse)


def extractive_answer(passages: list[dict], max_chars: int = 600) -> Written:
    """The passages themselves (best document first, in order), cut at a passage boundary: grounded by construction."""
    parts, used, size = [], [], 0
    for i, passage in enumerate(passages):
        text = patient_text(passage["text"])
        if parts and size + len(text) > max_chars:
            break
        parts.append(text)
        used.append(i + 1)
        size += len(text)
    return Written(" ".join(parts), tuple(used), bool(parts))
