"""C-1 (the conversation audit, your decision D-UX3, 21 Nov): the server's fixed texts sound like a person, not a script.

Deterministic, no model, no fact changed (names, numbers, times and ids are never touched):
  * ``opener``: ONE short acknowledgement, varied between equivalent words («تمام» / «ماشي» / «حاضر»), chosen by a stable hash of
    what it acknowledges, so a test can repeat it and two different picks rarely start the same way;
  * ``tidy``: one acknowledgement per reply (a later line that starts with one loses it) and at most ONE «حضرتك» (the LAST one is
    kept: it is in the question at the end, which the next turn matches against the reply the patient read);
  * ``area_name``: the governorate in the reply's language (the catalog stores it in English): «القاهرة», not «Cairo».
"""
from __future__ import annotations

import re
import zlib

OPENERS = {"ar": ("تمام", "ماشي", "حاضر"), "en": ("Okay", "Sure", "Got it")}

# Egypt's governorates (and the city names the catalog uses for them), English -> Egyptian Arabic
_AREAS_AR = {
    "cairo": "القاهرة", "giza": "الجيزة", "alexandria": "الإسكندرية", "qalyubia": "القليوبية", "qalyubiya": "القليوبية",
    "sharqia": "الشرقية", "sharkia": "الشرقية", "dakahlia": "الدقهلية", "gharbia": "الغربية", "monufia": "المنوفية", "menoufia": "المنوفية",
    "beheira": "البحيرة", "kafr el sheikh": "كفر الشيخ", "kafr el-sheikh": "كفر الشيخ", "damietta": "دمياط", "port said": "بورسعيد",
    "ismailia": "الإسماعيلية", "suez": "السويس", "fayoum": "الفيوم", "faiyum": "الفيوم", "beni suef": "بني سويف", "minya": "المنيا",
    "asyut": "أسيوط", "assiut": "أسيوط", "sohag": "سوهاج", "qena": "قنا", "luxor": "الأقصر", "aswan": "أسوان", "red sea": "البحر الأحمر",
    "new valley": "الوادي الجديد", "matrouh": "مطروح", "north sinai": "شمال سيناء", "south sinai": "جنوب سيناء",
    "maadi": "المعادي", "nasr city": "مدينة نصر", "heliopolis": "مصر الجديدة", "dokki": "الدقي", "mohandessin": "المهندسين",
    "6th of october": "6 أكتوبر", "sheikh zayed": "الشيخ زايد", "new cairo": "القاهرة الجديدة", "smouha": "سموحة",
}

_OPENER_LINE = {
    "ar": re.compile(r"^(?:تمام|ماشي|حاضر)(?:\s+كده)?\s*[،,.:]\s*"),
    "en": re.compile(r"^(?:Okay|Sure|Got it|All set)\s*[,.:]\s*"),
}
_HADRATAK = re.compile("\\s*حضرتك(?![\u0621-\u064A])")       # letters only: «؟» (U+061F) and «،» end the word


_AREAS_EN = {}
for _en, _ar in _AREAS_AR.items():
    _AREAS_EN.setdefault(_ar, " ".join(w.capitalize() if w not in ("of", "el") else w for w in _en.split()))


def area_name(value: str | None, language: str) -> str | None:
    """The governorate / area in the reply's language (either way); an unknown name is kept as the catalog has it."""
    if not value:
        return value
    if language != "ar":
        return _AREAS_EN.get(value.strip(), value)
    return _AREAS_AR.get(" ".join(value.casefold().split()), value)


def opener(seed: object, language: str) -> str:
    """One of the equivalent acknowledgements, chosen by a stable hash of ``seed`` (the same seed gives the same word)."""
    words = OPENERS["en" if language == "en" else "ar"]
    return words[zlib.crc32(str(seed).encode("utf-8")) % len(words)]


def place_and_branch(place: str | None, branch: str | None, language: str, *, area: bool = True) -> str:
    """p110 (fix 3, live 16:0x: «معمل الشفاء العام — معمل الشفاء العام - مصر الجديدة — القاهرة»): a place and its branch, the place
    said once: when the branch's own name already starts with the place's name, the branch alone is said. ``area`` False: inside a sentence, without the governorate a
    list adds after the branch's name («… - مصر الجديدة — القاهرة»)."""
    place, branch = " ".join(str(place or "").split()), " ".join(str(branch or "").split())
    if not area:
        branch = branch.split(" — ")[0]
    if not place or not branch:
        return place or branch
    if branch.casefold().startswith(place.casefold()):
        return branch
    return f"{place} — {branch}" if language != "en" else f"{place}, {branch}"


# p110 (fix 3): Egyptian Arabic the model writes wrongly (live 16:0x-17:1x): a kind word doubled before a name that starts with it
# («لقيتلك معمل معمل الشفاء العام»), «ده» before a plural («ده مواعيد»), and the plural «الميعادات»
_DOUBLED_KIND = re.compile(r"(?<![\u0621-\u064A])(معمل|معامل|مستشفى|مستشفي|عيادة|عياده|مركز)\s+(?=\1(?![\u0621-\u064A]))")
_THIS_PLURAL = re.compile(r"(?<![\u0621-\u064A])ده(\s+)(?=(?:ال)?(?:مواعيد|أماكن|اماكن|فروع|تحاليل|خدمات|دكاترة|معامل|مستشفيات|عيادات)"
                          r"(?![\u0621-\u064A]))")
_WRONG_PLURAL = re.compile(r"(?<![\u0621-\u064A])(ال)?ميعادات(?![\u0621-\u064A])")


def arabic_wording(text: str) -> str:
    text = _DOUBLED_KIND.sub("", text)
    text = _THIS_PLURAL.sub(r"دي\1", text)
    return _WRONG_PLURAL.sub(lambda m: (m.group(1) or "") + "مواعيد", text)


_DOUBLE_TITLE = re.compile(r"(?<![\u0621-\u064A])(?P<joined>[ولبك]?)(?:ال)?دكتور(?:ة|ه)?\s+(?=د\.\s)|\b(?:the\s+)?(?:doctor|dr\.?)\s+(?=Dr\.\s)", re.I)


def one_title(text: str) -> str:
    """"دكتور د. ماهر" -> "د. ماهر", "Doctor Dr. Maher" -> "Dr. Maher": the catalog's names carry their title."""
    return _DOUBLE_TITLE.sub(lambda m: m.group("joined") or "", str(text or ""))


def tidy(text: str, language: str) -> str:
    """One acknowledgement per reply and at most one «حضرتك» (the last one); p110: the Arabic wording fixes above."""
    lines = text.split("\n")
    pattern = _OPENER_LINE["en" if language == "en" else "ar"]
    seen = False
    out = []
    for line in lines:
        if pattern.match(line):
            if seen:
                rest = pattern.sub("", line, count=1)
                line = rest[:1].upper() + rest[1:] if language == "en" else rest
            seen = True
        out.append(line)
    text = "\n".join(out)
    if language != "en":
        found = list(_HADRATAK.finditer(text))
        for match in reversed(found[:-1]):                       # every one but the last
            text = text[:match.start()] + text[match.end():]
        text = arabic_wording(text)
    return text


# p103 (live 15:0x: the server's «أنهي مكان يناسب حضرتك؟» three times in one conversation): a fixed question already asked in one of
# the last two replies is said in equivalent words (the same meaning, gender-neutral; the first not asked recently is used)
_EQUIVALENT_QUESTIONS = {
    "أنهي مكان يناسب حضرتك؟": ("أنهي مكان أنسب؟", "نختار أنهي مكان فيهم؟"),
    "أنهي ميعاد يناسب حضرتك؟": ("أنهي ميعاد أنسب؟", "نختار أنهي ميعاد؟"),
    "أنهي فرع يناسب حضرتك؟": ("أنهي فرع أنسب؟", "نختار أنهي فرع؟"),
    "أنهي خدمة تناسب حضرتك؟": ("أنهي خدمة أنسب؟", "نختار أنهي خدمة؟"),
    "أنهي دكتور يناسب حضرتك؟": ("أنهي دكتور أنسب؟", "نختار أنهي دكتور؟"),
    "أنهي يوم يناسب حضرتك؟": ("أنهي يوم أنسب؟", "نختار أنهي يوم؟"),
    "أنهي وقت يناسب حضرتك هناك؟": ("أنهي وقت أنسب هناك؟", "نختار أنهي وقت هناك؟"),
    "Which place suits you?": ("Which place works best?", "Which one shall we go with?"),
    "Which time suits you?": ("Which time works best?", "Which time shall we pick?"),
    "Which time suits you there?": ("Which time works best there?", "Which time shall we pick there?"),
    "Which branch suits you?": ("Which branch works best?", "Which branch shall we pick?"),
    "Which service would you like?": ("Which service is it?", "Which service shall we pick?"),
    "Which doctor would you like?": ("Which doctor shall we pick?", "Which doctor works best?"),
    "Which day suits you?": ("Which day works best?", "Which day shall we look at?"),
}


def vary_repeated_question(text: str, recent: list[str]) -> str:
    """The reply's fixed question in other, equivalent words when it was asked in one of the last two replies (else unchanged)."""
    from medmind.engine.discovery.replies.generator import _question_key

    asked = {_question_key(q) for q in recent}
    for question, others in _EQUIVALENT_QUESTIONS.items():
        if question in text and _question_key(question) in asked:
            other = next((o for o in others if _question_key(o) not in asked), None)
            if other is not None:
                text = text.replace(question, other, 1)
    return text
