"""What a patient asks ABOUT the catalog: who a doctor is, what a visit or a test costs, what to do before it, how long it takes, what a specialty is.

Pure text, no lookup and no model: the words say which fact is asked and about whom; the catalog then decides what the name means
(``catalog_facts``). A message that also asks to book, for a day, a time or an appointment already made is not read here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from medmind.engine.discovery.search.names import without_title
from medmind.entity_resolution.lexicon import TYPE_WORDS, concept_terms
from medmind.entity_resolution.normalize import key


def _keys(*words: str) -> frozenset[str]:
    return frozenset(part for word in words for part in key(word).split())


@dataclass(frozen=True)
class Ask:
    topic: str                              # price | preparation | duration | experience | rating | services | field | accepting | profile | about | education
    doctor: str | None = None               # a person's name, without the title
    specialty: str | None = None
    service: str | None = None              # a test or a service, or a name with no title: the catalog says which
    place: str | None = None
    online: bool | None = None              # True / False when the patient said online or in the clinic
    general: bool = False                   # "تحليل دم": a kind of test, never one test
    titled: bool = False                    # "دكتور" was said

    @property
    def named(self) -> bool:
        return bool(self.doctor or self.specialty or self.service or self.general)


# ------------------------------------------------------------------------------------------------ the fact that is asked
_PRICE = _keys("بكام", "سعر", "سعره", "سعرها", "أسعار", "أسعاره", "أسعارها", "تكلفة", "تكلفته", "رسوم", "فيزيتا", "فيزيتة", "price", "prices", "cost", "costs", "fee", "fees",
               "bekam", "bkam", "bikam", "se3r", "se3ro", "as3ar", "taklefa", "visita")
_COSTS = _keys("بيكلف", "بتكلف", "هيكلف", "كشفه", "كشفها", "كشف", "عامل", "charge", "charges", "kashf", "kashfo")          # with "كام" / "how much"
_PREPARE = _keys("تعليمات", "تعليماته", "تحضير", "تحضيرات", "أتحضر", "استعداد", "استعدادات", "أستعد", "صيام", "صايم", "أصوم", "نصوم", "preparation", "prepare", "preparations",
                 "fasting", "fast", "instructions", "ta3limat", "ta7dir", "ta7deer", "syam", "siyam", "asoom", "asom")
_DURATION = _keys("مدة", "مدته", "مدتها", "duration", "modet", "modda")
_TAKES = _keys("بياخد", "بتاخد", "هياخد", "بيستغرق", "بتستغرق", "بيقعد", "takes", "take", "bya5od", "byakhod", "beyakhod", "bya5od")
_EXPERIENCE = _keys("خبرة", "خبرته", "خبرتها", "خبراته", "experience", "experienced", "5ebra", "khebra", "5ebrto", "khebrto", "5ebret", "khebret")
_RATING = _keys("تقييم", "تقييمه", "تقييمها", "تقييمات", "rating", "ratings", "review", "reviews", "ta2yeem", "taqyeem")
_FIELD = _keys("تخصصه", "تخصصها", "متخصص", "متخصصة", "ta5asoso", "takhasoso", "specialized", "specialised")
_OFFERS = _keys("خدمات", "خدماته", "خدماتها", "بيقدم", "بتقدم", "services", "offer", "offers", "5adamat", "khadamat")
_WHO = _keys("مين", "who", "whos", "meen", "min", "mein")
_TELL = _keys("معلومات", "نبذة", "سيرة", "السيرة", "احكيلي", "كلمني", "كلميني", "عرفني", "عرفيني", "profile", "bio", "biography", "tell", "about", "ma3lomat", "ma3loumat", "nabza",
              "7kely", "e7kely", "kalemny")
_FASTING = _keys("صيام", "صايم", "fasting", "fast", "syam", "siyam")        # also words of a test's name: a question only with one of these
_ASKS = _keys("لازم", "محتاج", "محتاجة", "قبل", "قبله", "هل", "ينفع", "before", "do", "should", "need", "must", "lazem", "me7tag", "m7tag", "abl", "2abl")
_WHO_IS = re.compile(r"\bمين (?:هو|هي|د|دكتور|دكتوره|يكون|يبقي)\b|\b(?:هو|هي) مين\b|\bwho(?: ?s| is)\b|\bwho (?:dr|doctor)\b|\b(?:meen|min|mein) (?:howa|heya|dr|doctor|doktor|dktor|doc)\b")
_ABOUT_AR = re.compile(r"(?<!زي )(?<!كل )\bايه (?:هو|هي|معني)\b|\bيعني ايه\b|(?<!زي )(?<!كل )\bما (?:هو|هي|معني)\b|\b(?:معني|تعريف|اشرحلي|اشرح|وصف)\b|\bبي?ت?عالج ايه\b|\bبي?ت?قيس ايه\b|\bاعرف عن\b")
_ABOUT_EN = re.compile(r"\bwhat(?:s| is| are| does)\b|\bmeaning of\b|\bexplain\b|\bdefine\b|\b(?:eh|eih|ey) (?:howa|hwa|heya|hya|ma3na)\b|\bya3ni (?:eh|eih|a)\b|\bma3na\b")
_EDUCATION = _keys("أعراض", "أعراضه", "أعراضها", "أسباب", "أسبابه", "أسبابها", "علامات", "مضاعفات", "الوقاية", "symptoms", "symptom", "causes", "cause", "prevention", "complications",
                   "a3rad", "asbab")
_WHY = re.compile(r"\b(?:ليه بيحصل|بيحصل ليه|سبب .*ايه|ايه سبب)\b|\bwhy (?:do|does) .*\b(?:happen|occur)\b|\bwhat causes\b")
_OWN_BODY = _keys("عندي", "عندى", "بعاني", "حاسس", "حاسة", "أروح", "my", "i", "me", "3andy", "arou7", "arooh", "حالتي", "نتيجتي")

# ------------------------------------------------------------------------------------------------ not a question of this kind
_ELSE = _keys(
    "احجز", "أحجز", "احجزلي", "احجزي", "احجزه", "أحجزه", "أحجزها", "نحجز", "نحجزه", "هحجز", "a7gezo", "book", "booking", "reserve", "a7gez", "e7gez", "e7gezly", "ميعاد", "موعد", "مواعيد", "معاد", "appointment", "appointments",
    "me3ad", "ma3ad", "mawa3id", "متاح", "متاحة", "متاحين", "فاضي", "available", "availability", "slot", "slots", "بكرة", "بكرا", "النهاردة", "انهاردة", "bokra", "bukra",
    "ennaharda", "elnaharda", "tomorrow", "today", "tonight", "الغي", "ألغي", "إلغاء", "الإلغاء", "أغير", "تغيير", "أأجل", "cancel", "cancellation", "reschedule", "alghy", "al8y",
    "أحسن", "أفضل", "أشطر", "شاطر", "كويس", "best", "better", "a7san", "أرخص", "cheapest", "cheaper", "أغلى")
_DAYS = _keys("السبت", "الأحد", "الاتنين", "الاثنين", "التلات", "الثلاثاء", "الأربع", "الأربعاء", "الخميس", "الجمعة", "saturday", "sunday", "monday", "tuesday", "wednesday", "thursday",
              "friday")
_LISTS = _keys("دكاترة", "أطباء", "doctors", "مستشفيات", "عيادات", "معامل", "مراكز", "تخصصات", "أقسام", "تحاليل", "hospitals", "clinics", "labs", "specialties", "departments",
               "tests", "فروع", "branches", "عنوان", "address", "تليفون", "phone", "رقم", "number", "تأمين", "insurance", "ساعات", "hours", "سياسة", "policy", "medmind", "انت", "انتي",
               "انتم", "حضرتك", "you", "your", "enta", "enty", "dkatra", "dakatra", "dkatret", "dakatret", "dkatrt", "dermatologists", "cardiologists", "dentists", "specialists",
               "mostashfayat", "ma3amel", "3eyadat")

# ------------------------------------------------------------------------------------------------ the words around a name
_TITLE = _keys("دكتور", "دكتورة", "الدكتور", "د", "dr", "doctor", "doc", "doktor", "dktor", "dktoor", "doctora", "doktora", "دكتوره")
_VISIT = _keys("كشف", "الكشف", "كشفه", "كشفها", "استشارة", "استشارته", "تخصص", "تخصصه", "تخصصها", "قسم", "طب", "طبيب", "أمراض", "جراحة", "زيارة", "عيادة", "consultation", "visit",
               "specialty", "speciality", "department", "kashf", "kashfo", "ta5asos", "takhasos", "حجز", "الحجز", "medicine", "checkup", "estshara", "estishara")
_FIELD_WORD = _keys("تخصص", "قسم", "specialty", "speciality", "department", "ta5asos", "takhasos")
_TEST = _keys("تحليل", "التحليل", "test", "ta7lil", "ta7leel", "tahlil", "tahleel", "analysis", "فحص", "أشعة", "scan", "سونار", "رسم", "منظار", "عملية", "جلسة", "علاج")
_TEST_WORD = _keys("تحليل", "test", "ta7lil", "ta7leel", "tahlil", "tahleel", "analysis", "فحص", "تحاليل", "tests")
_ONLINE = _keys("أونلاين", "اونلاين", "online", "فيديو", "video", "الأونلاين", "teleconsultation")
_FILL = _keys(
    "إيه", "ايه", "هو", "هي", "ده", "دي", "دا", "كام", "كم", "ال", "في", "فى", "عند", "عنده", "عندها", "عندكم", "عندكو", "من", "مع", "عن", "على", "لو", "سمحت", "سمحتي", "فضلك", "ممكن",
    "عايز", "عايزة", "عاوز", "عاوزة", "أعرف", "اعرف", "نعرف", "أسأل", "اسأل", "قولي", "قوليلي", "قولولي", "طيب", "طب", "و", "كمان", "برضه", "بس", "يا", "بتاع", "بتاعه", "بتاعها", "بتاعت", "المطلوب",
    "المطلوبة", "لازم", "محتاج", "محتاجة", "أنا", "قبل", "قبله", "قبلها", "ablo", "2ablo", "ablaha", "بعد", "أعمل", "اعمل", "عمل", "قد", "أد", "وقت", "سنة", "سنين", "الوقت", "عامل", "هيكلفني", "بيكلف", "بتكلف", "بيعالج", "بتعالج", "بيعمل", "بيقيس",
    "بتقيس", "بيقدم", "بتقدم", "بيقبل", "حالات", "جديدة", "يعني", "معنى", "تعريف", "وصف", "شكرا", "صباح", "الخير", "مساء", "السلام", "عليكم", "أهلا", "اللي", "أي", "كل", "ليه", "لل", "لـ", "ل", "ب",
    "حاجة", "حابب", "حابة", "أفهم", "الكشف", "ياخد", "how", "much", "is", "are", "the", "a", "an", "of", "for", "to", "do", "does", "did", "what", "whats", "s", "it", "its", "his", "her", "he", "she",
    "him", "with", "at", "in", "and", "please", "tell", "me", "know", "want", "would", "like", "can", "could", "i", "need", "should", "before", "after", "long", "many", "years", "year", "have",
    "has", "any", "about", "this", "that", "there", "take", "takes", "get", "test", "charge", "charges", "hi", "hello", "thanks", "accept", "accepting", "new", "patients", "will", "be", "ok", "also",
    "then", "eh", "eih", "howa", "hwa", "heya", "hya", "el", "al", "fi", "fel", "3ayez", "3ayz", "3ayza", "3awz", "3awza", "a3raf", "ya3ni", "3and", "3ando", "3andaha", "3an", "men", "law", "sama7t",
    "momken", "mmkn", "kam", "sana", "sneen", "w", "we", "wel", "abl", "2abl", "qabl", "lazem", "a3mel", "a3ml", "ana", "da", "di", "dah", "deh", "bta3", "beta3", "bta3o", "ad", "2ad", "tayeb", "tab",
    "ma3na", "l", "lel", "b", "be", "3la", "kaman", "bas", "explain", "define", "meaning", "اشرح", "اشرحلي")
_TOPIC = _PRICE | _PREPARE | _DURATION | _TAKES | _EXPERIENCE | _RATING | _FIELD | _OFFERS | _WHO | _TELL | _EDUCATION | _ONLINE
_TOKEN = re.compile(r"[^\s,،؛;؟?!]+")
_AT = _keys("في", "عند", "at", "in", "fi", "fel", "3and")
_KINDS = frozenset(w for w in TYPE_WORDS if w not in _keys("طبي", "medical", "analysis", "تحاليل", "للتحاليل", "معامل", "عيادات", "مراكز", "مستشفيات", "labs", "clinics", "hospitals")) | _keys(
    "mostashfa", "ma3mal", "3eyada", "markaz")


def _plain(word: str) -> str:
    """Without the "و" (and) written onto a word this module knows ("وخبرته", "والأونلاين")."""
    rest = key(word[1:]) if word.startswith("و") and len(word) > 3 else ""
    return rest if rest in _TOPIC or rest in _VISIT or rest in _TITLE or rest in _FILL or rest in _TEST or rest and rest.isascii() else word


def _root(word: str) -> str:
    """"والتوليد" / "وتوليد" / "التوليد" are one word of a name."""
    for front in ("و", "ال"):
        word = word[len(front):] if word.startswith(front) and len(word) >= 4 else word
    return word


def _tokens(message: str) -> list[tuple[str, str]]:
    """(as written, key form), one entry per word of the key form."""
    out = []
    for raw in _TOKEN.findall(str(message or "")[:400]):
        parts = key(raw).split()
        for part in parts:
            written = raw.strip(".:-/()\"'«»") if len(parts) == 1 else part
            out.append((written[1:] if _plain(part) != part and written.startswith("و") else written, _plain(part)))
    return out


def _topic(words: list[str], text: str) -> str | None:
    said = set(words)
    how_many = bool(said & _keys("كام", "كم", "kam")) or "how much" in text or "how many" in text
    years = bool(said & _keys("سنة", "سنين", "years", "year", "sana", "sneen"))
    if (said & _EDUCATION or _WHY.search(text)) and not said & _OWN_BODY:
        return "education"
    if _ABOUT_AR.search(text) and "بكام" not in said and not said & (_PRICE | _PREPARE | _DURATION | _EXPERIENCE | _OFFERS | _RATING):
        return "about"
    if said & _PRICE or (said & _COSTS and how_many and not years) or re.search(r"\bhow much (?:is|are|does|for|do|would|will)\b|\bbe? kam\b", text) and not years:
        return "price"
    if said & (_PREPARE - _FASTING) or said & _FASTING and said & _ASKS:
        return "preparation"
    if said & _DURATION or (said & _TAKES and said & _keys("قد", "أد", "وقت", "long", "ad", "2ad", "كام")):
        return "duration"
    if said & _EXPERIENCE or (years and how_many and said & (_TITLE | _keys("بقاله", "بقالها", "شغال", "شغالة"))):
        return "experience"
    if said & _RATING and (said & _TITLE or said & _keys("تقييمه", "تقييمها", "his", "her") or len(words) == 1):
        return "rating"
    if said & _keys("بيقبل", "بتقبل", "accepting", "accept") and said & _keys("حالات", "جديدة", "patients", "new"):
        return "accepting"
    if said & _FIELD or said & _keys("تخصص", "ta5asos", "takhasos", "specialty") and said & _TITLE and said & _keys("ايه", "what", "eh"):
        return "field"
    if said & _OFFERS and said & (_TITLE | _keys("خدماته", "خدماتها", "his", "her", "he", "she", "بيقدم", "بتقدم")) and not said & _KINDS:
        return "services"
    if _WHO_IS.search(text) or said & _TELL and not re.search(r"\b(?:what|how) about\b", text) and (said & _TITLE or said & (_TELL - _keys("about", "profile"))):
        return "profile"
    if _ABOUT_AR.search(text) or _ABOUT_EN.search(text):
        return "about"
    return None


def _best(words: list[str], kind: str) -> tuple[int, int] | None:
    """(start, length) of the longest known name of that kind in the words."""
    roots = [_root(w) for w in words]
    found = None
    for concept, forms in concept_terms(kind).items():
        if concept == "consultation":
            continue
        for form in forms:
            n = len(form)
            for start in range(len(words) - n + 1):
                if all(_root(form[j]) == roots[start + j] for j in range(n)) and (found is None or n > found[1]):
                    found = (start, n)
    return found


def _is_kind_of_test(rest: list[str]) -> bool:
    return bool(rest) and all(w in _TEST_WORD or w in _keys("دم", "blood", "dam", "عينة") for w in rest) and bool(set(rest) & _TEST_WORD or rest == ["دم"])


def _subject(tokens: list[tuple[str, str]], topic: str) -> dict[str, Any]:
    """Who or what the rest of the words name."""
    place, words = None, [k for _, k in tokens]
    for i, word in enumerate(words):
        if word in _KINDS and i > 0 and (words[i - 1] in _AT or tokens[i][0].startswith(("ب", "لل"))) and any(w not in _FILL and w not in _TOPIC for w in words[i + 1:]):
            stop = next((j for j in range(i + 1, len(words)) if words[j] in _TOPIC or words[j] in _keys("كام", "ايه")), len(words))
            place, tokens = " ".join(raw for raw, _ in tokens[i:stop]), tokens[:i - 1] + tokens[stop:]
            break
        if word.isascii() and word in _KINDS and i > 1:                    # "at Al-Nour Hospital"
            start = next((j for j in range(i - 1, -1, -1) if words[j] in _AT), None)
            if start is not None and start < i - 1:
                place, tokens = " ".join(raw for raw, _ in tokens[start + 1:i + 1]), tokens[:start] + tokens[i + 1:]
                break
    titled = any(k in _TITLE for _, k in tokens)
    known = _best([k for _, k in tokens], "service")                      # "lipid profile", "سكر صايم": words of its name, not of the question
    part = range(known[0], sum(known)) if known else ()
    kept = [(raw, k) for i, (raw, k) in enumerate(tokens) if i in part or k not in _FILL and k not in _TITLE and (k not in _TOPIC or k in _TEST)]
    names = [(raw, k) for raw, k in kept if k not in _VISIT]
    rest, out = [k for _, k in names], {"place": place, "titled": titled}
    if _is_kind_of_test([k for _, k in tokens if k in _TEST_WORD or k in rest]) and any(k in _TEST_WORD for _, k in tokens):
        return {**out, "general": True}
    if not rest:
        return out
    test, field = _best(rest, "service"), _best(rest, "specialty")
    written = " ".join(raw for raw, _ in names)
    asks_test = any(k in _TEST for _, k in tokens) or test is not None
    if field is not None and field[1] == len(rest) and not (asks_test and not titled):
        return {**out, "specialty": written}
    if titled and not asks_test:
        return {**out, "doctor": without_title(written)}
    if topic in ("profile", "experience", "rating", "accepting", "field", "services") and not asks_test and not any(k in _FIELD_WORD for _, k in tokens):
        return {**out, "doctor": without_title(written)}
    return {**out, "service": written, **({"specialty": " ".join(raw for raw, _ in names[field[0]:field[0] + field[1]])} if field is not None and not asks_test else {})}


def read(message: str) -> Ask | None:
    """The question of this message, or None: then the message is read as before."""
    tokens = _tokens(message)
    words = [k for _, k in tokens]
    if not words or len(words) > 18:
        return None
    said, text = set(words), " ".join(words)
    if said & _ELSE or said & _DAYS or re.search(r"\d{4}-\d|\d:\d|\d{6,}", str(message)):
        return None
    asks = list(words)                                                         # "السكر الصايم" names a test; it asks nothing about fasting
    while (name := _best(asks, "service")) is not None:
        del asks[name[0]:sum(name)]
    topic = _topic(asks, text)
    if topic is None or said & _LISTS and not (topic in ("price", "preparation") and said & _keys("تحاليل", "tests")):
        return None
    if topic == "education":
        return Ask(topic)
    subject = _subject(tokens, topic)
    ask = Ask(topic, online=True if said & _ONLINE else None, **subject)
    if topic == "profile" and not ask.doctor:
        if ask.service or ask.specialty or ask.general:                                    # "كلمني عن تخصص الجلدية", "معلومات عن تحليل ..."; "مين دكتور الجلدية؟" is a list
            return None if said & _WHO else replace(ask, topic="about")
        return ask if ask.titled and not said & _WHO or said & _keys("عنه", "عنها", "him", "her", "3ano") else None
    if topic == "about":
        if ask.doctor:
            return replace(ask, topic="profile")
        return ask if ask.named else None
    if topic == "preparation" and not ask.named and said & _keys("مكان", "المكان", "عيادة"):
        return None
    if topic == "field" and ask.specialty and not ask.doctor:
        return replace(ask, topic="about")
    return ask


_JOINS = _keys("طب", "طيب", "و", "كمان", "ال", "ل", "لل", "عند", "مع", "في", "what", "about", "and", "the", "a", "for", "with", "of", "at", "tab", "tayeb", "w", "we", "el", "al", "kaman",
               "3and", "test", "بتاع")
_WISHES = _keys("فين", "ليه", "إمتى", "where", "why", "when", "عايز", "عايزة", "عاوز", "عاوزة", "محتاج", "محتاجة", "want", "need", "3ayez", "3ayz", "3ayza", "3awz", "3awza", "هات", "وريني", "show")


def only_names(message: str, topic: str) -> Ask | None:
    """"دكتور ماهر", "طب الباطنة؟", "وتحليل السكر؟" right after an answer about ``topic``: the same question about somebody or something else."""
    tokens = _tokens(message)
    words = [k for _, k in tokens]
    if not 0 < len(words) <= 8 or set(words) & (_ELSE | _DAYS | _LISTS | _WISHES) or set(words) & _FILL - _JOINS or any(w.isdigit() for w in words):
        return None
    ask = Ask(topic, online=True if set(words) & _ONLINE else None, **_subject(tokens, topic))
    return ask if ask.named or ask.online else None


_FRANCO = _keys("bekam", "bkam", "bikam", "se3r", "as3ar", "taklefa", "kashf", "ta3limat", "ta7dir", "syam", "siyam", "asoom", "modet", "byakhod", "beyakhod", "bya5od", "khebra", "5ebra",
                "meen", "mein", "ma3lomat", "ma3loumat", "nabza", "howa", "heya", "ma3na", "ya3ni", "a3rad", "asbab", "ta5asos", "takhasos", "3ayez", "3ayz", "3ayza", "3awz", "doktor", "dktor",
                "ma3ah", "m3ah", "a7gez", "e7gez", "bokra", "abl", "2abl")


def in_franco(message: str) -> bool:
    """Arabic written in Latin letters, by the words of these questions."""
    return any(w in _FRANCO for _, w in _tokens(message))


# ------------------------------------------------------------------------------------------------ about the one just talked about
_POINTS = _keys("معاه", "معاها", "عنده", "عندها", "ليه", "ليها", "له", "ده", "دي", "نفسه", "نفسها", "him", "her", "his", "he", "she", "it", "this", "that", "ma3ah", "m3ah", "m3aha",
                "ma3aha", "3ando", "3andaha")


def points_back(message: str) -> bool:
    return any(w in _POINTS for _, w in _tokens(message))


_GO = _keys("احجز", "أحجز", "احجزلي", "احجزي", "احجزه", "أحجزه", "أحجزها", "نحجز", "نحجزه", "a7gezo", "حجز", "book", "booking", "reserve", "a7gez", "e7gez", "e7gezly", "ميعاد", "موعد", "مواعيد", "معاد", "مواعيده", "مواعيدها",
            "appointment", "appointments", "me3ad", "ma3ad", "mawa3id", "متاح", "متاحة", "فاضي", "available", "slot", "slots", "times", "الدكتور", "دكتور", "دكتورة", "doctor", "فيه", "إمتى",
            "امتى", "when", "الأوقات", "أول", "أقرب", "first", "nearest", "التحليل", "تحليل", "test", "عايزه", "عاوزه")


_NEAR = _keys("بكرة", "بكرا", "النهاردة", "انهاردة", "bokra", "bukra", "ennaharda", "elnaharda", "tomorrow", "today", "tonight")


def goes_on(message: str, day: str | None) -> bool:
    """The whole message asks to book, or for the times of, the one just talked about ("احجزلي معاه بكرة", "مواعيده إيه؟"); ``day``: its words for the day."""
    words, said_day = [w for _, w in _tokens(message)], set(key(day or "").split()) | (_NEAR if day else set())
    return any(w in _GO and w not in _TITLE for w in words) and len(words) <= 12 and all(
        w in _GO or w in _FILL or w in _POINTS or w in said_day or w.removeprefix("ل") in said_day for w in words) and (
        any(w in _POINTS or w in _keys("مواعيده", "مواعيدها", "عايزه", "عاوزه", "احجزه", "أحجزها", "نحجزه", "a7gezo") for w in words) or len(words) <= 4)


def wants_to_go_on(message: str) -> bool:
    """Booking or free times are asked for."""
    return any(w in _ELSE or w in _DAYS for _, w in _tokens(message))
