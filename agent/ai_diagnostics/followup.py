"""Reads a message about examinations that were already explained, without a model: which examination it is about, and what is asked.

Everything else returns None and belongs to the one conversation engine (booking, places, prices, general medical questions).
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from medmind.safety.guard import normalize

from ai_diagnostics.exams import EXAMS, LAB, Finding
from ai_diagnostics.lab_terms import ANALYTES, printed_as
from ai_diagnostics.records import Conversation

_ARTICLE = re.compile(r"^(?:وال|بال|فال|لل|ال|و|ب|ف|ل)(?=[ء-ي]{3})")
_WORD = re.compile(r"[a-z0-9]+(?:[-/][a-z0-9]+)*|[ء-ي]+")


def norm(text: str) -> str:
    return re.sub(r"[؟?!.,،؛:«»\"()]+", " ", normalize(text)).strip()


def _spaced(text: str) -> str:
    return " " + " ".join(_WORD.findall(norm(text))) + " "


def _bare(text: str) -> str:
    """The words without a leading "ال", "لل", "وال" ... so "للجليوما" is found as "جليوما"."""
    return " " + " ".join(_ARTICLE.sub("", w) for w in _spaced(text).split()) + " "


def names(text: str, words: Iterable[str]) -> bool:
    plain, bare = _spaced(text), _bare(text)
    return any((w := " ".join(_WORD.findall(norm(word)))) and (f" {w} " in plain or f" {_bare(w).strip()} " in bare) for word in words)


def exam_types_named(message: str) -> list[str]:
    """The kinds of examination a message names ("دي أشعة صدر", "ده تحليل دم")."""
    return [key for key, exam in EXAMS.items() if names(message, exam.words)]


@dataclass(frozen=True)
class Asked:
    kind: str                                    # meaning | compare | overview | why | explain | specialist | serious | treatment | next | normal | general | kept | absent
    exams: tuple[int, ...] = ()                  # the numbers of the examinations it is about
    terms: tuple[tuple[str, str], ...] = ()      # ("finding", "brain_mri:glioma") or ("value", "hemoglobin")
    panel: str | None = None                     # the part of a laboratory report it is about ("الكلى" of a report that also has fats)
    about: str | None = None                     # absent: the part of the body or the kind of values that no image here shows
    unknown: bool = False                        # it names an examination the conversation does not have


MEANING = re.compile(r"يعني ايه|يعنى ايه|معني|معناها|معناه|ايه هو|ايه هي|هو ايه|هي ايه|ما هو|ما هي|\bwhat(?:'s| is| are| does)\b|\bmean(?:s|ing)?\b|\bdefine\b|ya3ni eh|ma3na")
_COMPARE = re.compile(r"الفرق|فرق بين|يختلف|\bdifferen(?:ce|t)\b|\bversus\b|\bvs\b|\bcompare|el far2|elfar2")
_WHY = re.compile(r"(?:^|\s)ليه(?:\s|$)|سبب|اسباب|بسبب|من ايه|جاي منين|\bwhy\b|\bcause|\breason|(?:^|\s)leh(?:\s|$)")
_HOW_MUCH = re.compile(r"(?:^|\s)كام(?:\s|$)")
_EXPLAIN = re.compile(r"اشرح|شرح|وضح|فسر|تفسير|فهمني|مش فاهم|قولي|عيد|نتيجه|نتيجت|نتايج|طلع|\bexplain|\bresult|\btell me about|\bagain\b|\bshow me\b|eshra7|fahemni|natiga")
_SPECIALIST = re.compile(r"تخصص|دكتور ايه|انهي دكتور|انهو دكتور|اي دكتور|دكتور مين|اروح لمين|اكشف عند مين|اعرضها علي مين|اروح لدكتور|\bwhich (?:doctor|speciali)|\bwhat (?:kind|type|sort) of (?:doctor|speciali)"
                         r"|\bwhat speciali|\bwhich speciality|\bwho should i see|\bdoctor should i see|ta5asos|takhasos")
_SERIOUS = re.compile(r"خطير|خطر|يقلق|اقلق|قلقان|خايف|سرطان|كانسر|خبيث|حميد|اطمن|مطمن|كويس|\bserious|\bdangerous|\bworr(?:y|ied)|\bcancer|\bbenign|\bmalignant|\bbad\b|\bscared|5ateer|khateer|saratan")
_TREATMENT = re.compile(r"علاج|دوا|مضاد|مسكن|فيتامين|مكمل|(?:^|\s)(?:اخد|اشرب) |ادويه|ادوية|جرعه|حبوب|عمليه|جراحه|يتعالج|\btreat|\bmedicine|\bmedication|\bdrug|\bpill|\bdose|\bsurgery|\bcure|\bantibiotic|\bpainkiller|\bsupplement|\bvitamin|3elag|dawa")
_PRICE = re.compile(r"بكام|سعر|اسعار|تكلف|(?:^|\s)تمن|\bprice|\bcost|\bhow much (?:is|does|do|for)")
_NEXT = re.compile(r"اعمل ايه|اعمل اي|الخطوه|المفروض اعمل|اتصرف|\bwhat (?:should|do|can) i do|\bnext step|\bwhat now|a3mel eh")
_NORMAL = re.compile(r"طبيعي|سليم|تمام\b.*ولا|الباقي|باقي (?:القيم|التحليل|النتايج)|\bnormal\b|\brest of|\bother values")
_THIS = re.compile(r"(?:^|\s)(?:ده|دي|دا|كده|هو|هي|النتيجه|الاشعه|التحليل|القيم|القيمه|دول)(?:\s|$)|\b(?:this|that|it|these|those|the (?:result|scan|report|value|image))\b")
_QUESTION = re.compile(r"[؟?]|(?:^|\s)(?:هل|ازاي|امتي|ليه|ايه|كام|مين|ينفع|ممكن|طب|طيب)(?:\s|$)|\b(?:is|are|does|do|can|could|should|how|when|what|why|will)\b", re.I)
_ORDINALS = ((1, r"الاول(?:اني|انيه|ي)?|اول|\bfirst|رقم 1|\b1st"), (2, r"التان(?:ي|يه)|الثان(?:ي|يه)|تاني (?:تحليل|صوره|اشعه)|\bsecond|\bother one|\bthe other|رقم 2|\b2nd"),
             (3, r"التالت(?:ه)?|الثالث(?:ه)?|\bthird|رقم 3|\b3rd"), (4, r"الرابع(?:ه)?|\bfourth|رقم 4"), (5, r"الخامس(?:ه)?|\bfifth|رقم 5"), (6, r"السادس(?:ه)?|\bsixth|رقم 6"))
_LAST = re.compile(r"الاخير(?:ه)?|اخر (?:تحليل|صوره|اشعه)|\blast\b|\blatest\b")
_IMAGE = re.compile(r"صوره|الصوره|\bimage|\bphoto|\bpicture")
_SCAN = re.compile(r"اشعه|الاشعه|\bscan")
_GREETING = re.compile(r"^(?:شكرا|متشكر|تسلم|تمام|ماشي|اوك|حاضر|سلام|اهلا|مرحبا|thanks?|thank you|ok|okay|hi|hello|bye)\b")
_MINE = re.compile(r"بتاع|(?:^|\s)(?:عندي|تحليلي|تحاليلي|اشعتي|تقريري|نتيجتي)(?:\s|$)|اللي (?:بعت|بعتها|بعته|بعتهم|ارسلت)|\b(?:my|mine|i sent|i uploaded)\b")
# a NEW test or scan, or a place that does it: the booking agent's, although it names something a result has too
_SERVICE = re.compile(r"(?:عايز|عايزه|عاوز|عاوزه|حابب|حابه|نفسي) (?:\S+ )?اعمل (?:\S+ )?(?:تحليل|تحاليل|اشعه|رنين|مقطعيه|صوره دم|فحص)|عندكم|عندكو|(?:فين|الاقي|اقرب|افضل|احسن|اي|انهي) (?:\S+ )?(?:معمل|معامل|مستشفي|عياده|مركز)"
                      r"|(?:معمل|معامل|مستشفي|عياده|مركز) (?:بيعمل|بتعمل|يعمل|تعمل|قريب|قريبه|في|فيه)(?:\s|$)|\bi (?:want|need|would like|d like) to (?:do|have|get|take) (?:a|an|another)\b.*\b(?:test|scan|x-ray|mri|ct)\b|\bwhere can i\b|\b(?:nearest|nearby|closest)\b")
_KEEP = re.compile(r"(?:^|\s)(?:ا|ت|ي|ه?ي?ت|بت|بي)?(?:حفظ|سجل|تسجل)\w*|محفوظ|ملفي|ملف طبي|الملف الطبي|\b(?:save|saved|store|stored|keep|kept|medical record|my file)\b")
_PASS_ON = re.compile(r"وصل|(?:^|\s)(?:ه|ا|ت|ي|بت|هت|هي|هن)?(?:بعت|شوف|شارك)\w*|شايف|\b(?:send|sent|share|shared|forward|see|sees|receive|reach|have)\b")
_RECEIVER = re.compile(r"دكتور|مستشفي|عياده|المكان|المركز|\b(?:doctor|hospital|clinic|provider)\b")
_RESULT = re.compile(r"نتيج|نتايج|تحليل|تحاليل|اشعه|اشعتي|صوره|صور|تقرير|بيانات|\b(?:results?|scans?|reports?|images?|x-?rays?|data)\b")
BOOKING = re.compile(r"احجز|حجز|ميعاد|موعد|مواعيد|\bbook|\bappointment|\breserv|\bschedule|a7gez|7agz|me3ad")


# what a patient calls the subject of a report -> the panels and the scan that show it. "الكلي" is the kidneys, except after a word it completes
# ("الكوليسترول الكلي" is the total).
SUBJECTS: dict[str, tuple[frozenset[str], str | None, "re.Pattern[str]"]] = {
    "kidney": (frozenset({"renal"}), "kidney_ct", re.compile(r"(?<!كوليسترول )(?<!بروتين )(?<!صفرا )(?<!بيليروبين )(?:^|\s)(?:و|ف|ب|ل|لل|ال|بال|وال|فال|ولل)?(?:كلي|كليه|كليتين|كلاوي|كلوي|كلويه)(?=\s|$)|\bkidneys?\b|\brenal\b|\bnephro|\b(?:kela|el kela|kolya|klawy)\b")),
    "liver": (frozenset({"liver"}), None, re.compile(r"(?:^|\s)(?:و|ف|ب|ل|لل|ال|بال|وال|فال|ولل)?(?:كبد|كبدي)(?=\s|$)|\bliver\b|\bhepatic\b|\bkebd")),
    "fats": (frozenset({"lipid"}), None, re.compile(r"دهون|دهنيات|\blipids?\b|\bfats?\b|\bdohoon\b")),
    "sugar": (frozenset({"glycemic"}), None, re.compile(r"(?:^|\s)(?:و|ف|ب|ل|لل|ال|بال|وال|فال|ولل)?(?:سكر|سكري)(?=\s|$)|\bdiabet|\bsugar\b|\bsokar\b")),
    "blood": (frozenset({"cbc"}), None, re.compile(r"صوره (?:ال)?دم|انيميا|\bcbc\b|\bblood count\b|\banemia\b")),
    "chest": (frozenset(), "chest_xray", re.compile(r"(?:^|\s)(?:و|ف|ب|ل|لل|ال|بال|وال|فال|ولل)?(?:صدر|رئه|رئتين)(?=\s|$)|\blungs?\b|\bchest\b")),
    "brain": (frozenset(), "brain_mri", re.compile(r"(?:^|\s)(?:و|ف|ب|ل|لل|ال|بال|وال|فال|ولل)?(?:مخ|دماغ)(?=\s|$)|\bbrain\b")),
}


def subject_named(message: str) -> str | None:
    """The one subject a message names; None when it names none or several (then the usual reading decides)."""
    found = [key for key, (_panels, _scan, words) in SUBJECTS.items() if words.search(norm(message))]
    return found[0] if len(found) == 1 else None


def _shows(exam: Any, subject: str) -> bool:
    panels, scan, _words = SUBJECTS[subject]
    held = {str(v.panel or "").lower() for v in exam.values} | {str(exam.document_type or "").lower()}
    return exam.exam_type == scan if exam.exam_type != LAB else bool(panels & held)


def terms_named(message: str, conversation: Conversation) -> list[tuple[str, str]]:
    """The findings and values a message names; a word used for two findings ("ورم") means the one of the examination being talked about."""
    found: list[tuple[str, str]] = []
    seen = [e for n in conversation.focus if (e := conversation.exam(n))] + list(reversed(conversation.exams))
    order = list(dict.fromkeys([e.exam_type for e in seen if e.exam_type != LAB] + [k for k in EXAMS if k != LAB]))
    taken: set[str] = set()
    for exam_type in order:
        for finding in EXAMS[exam_type].findings.values():
            words = [w for w in finding.words if w not in taken]
            if names(message, words):
                found.append(("finding", f"{exam_type}:{finding.key}"))
                taken.update(finding.words)
    if any(t.endswith(":notumor") for _, t in found):                       # "no tumor" holds the word "tumor"
        found = [t for t in found if not t[1].endswith("kidney_ct:tumor")]
    if len([t for t in found if t[1].startswith("brain_mri:")]) and names(message, ("ورم سحائي", "ورم دبقي")):
        found = [t for t in found if t[1] != "kidney_ct:tumor"]
    reported = {v.canonical_name for e in conversation.exams for v in e.values if v.canonical_name}
    values = [k for k, a in ANALYTES.items() if a.words and names(message, a.words)]
    if "hba1c" in values:
        values = [v for v in values if v not in ("glucose", "hemoglobin")]
    if {"fasting_glucose", "random_glucose"} & set(values):
        values = [v for v in values if v != "glucose"]
    if {"ldl", "hdl", "non_hdl_cholesterol"} & set(values):
        values = [v for v in values if v != "total_cholesterol"]
    if values == ["glucose"] and "glucose" not in reported:                  # "السكر" is the sugar value this report has
        values = [k for k in ("fasting_glucose", "random_glucose", "hba1c") if k in reported] or values
    found += [("value", v) for v in values]
    for exam in conversation.exams:                                         # a value the pipeline has no name for, by the report's own name or the glossary's
        found += [("raw", v.raw_name) for v in exam.values if not v.canonical_name and names(message, (*((v.raw_name,) if len(v.raw_name) > 2 else ()), *(k.words if (k := printed_as(v.raw_name)) else ())))]
    return list(dict.fromkeys(found))


def _which(message: str, conversation: Conversation) -> tuple[tuple[int, ...], bool]:
    """(the examinations the message points at, whether it points at one that does not exist)."""
    text = norm(message)
    exams = conversation.exams
    types = exam_types_named(message)
    pool = [e for e in exams if e.exam_type in types] if types else exams
    image, scan = bool(_IMAGE.search(text)), bool(_SCAN.search(text))
    if not types and scan:
        pool = [e for e in exams if e.exam_type != LAB]
    ordinal = next((n for n, pattern in _ORDINALS if re.search(pattern, text)), None)
    if _LAST.search(text) and pool:
        return (pool[-1].number,), False
    if ordinal is not None:
        if image and (hit := conversation.exam(ordinal)) is not None and not types:
            return (hit.number,), False
        if ordinal <= len(pool):
            return (pool[ordinal - 1].number,), False
        if (types or scan) and len(pool) == 1:                               # "التحليل التاني" when the other image is a scan: the lab report
            return (pool[0].number,), False
        return (), True
    if types or scan:
        return tuple(e.number for e in pool), not pool
    return (), False


_DEFINES = re.compile(r"\b(?:ايه|اي) (?:هو|هي|هيا)\b|\b(?:هو|هي) ايه\b|يعني ايه|\bمعني\b|\bwhat(?: is| are| s)\b|\bya3ni eh\b|\beh (?:howa|heya|hya)\b|\bdefine\b|\btell me about\b")
_THEIR_OWN = re.compile(r"(?:^|\s)(?:ده|دي|دا|دول)(?:\s|$)|نتيج|نتايج|\b(?:this|that|these|those|results?)\b")
_AROUND_A_NAME = frozenset(norm("ايه اي هو هي هيا يعني معني تحليل التحليل تحاليل اشعه الاشعه فحص الفحص صوره تقرير التقرير what is are s the a an test tests scan lab report of about tell me define ya3ni eh howa heya hya "
                                "ta7lil el al ال بتاع").split())


def _asks_what_a_test_is(message: str, text: str, conversation: Conversation) -> bool:
    """"إيه هو تحليل الدهون؟" when no such report was sent: general medical education, the Medical Information Agent's. "التحليل ده", "نتيجتي", "الصورة التانية" and
    an examination that WAS sent are about the patient's own."""
    from ai_diagnostics.explanation import title

    if not _DEFINES.search(text) or _MINE.search(text) or _IMAGE.search(text) or _THEIR_OWN.search(text) or not (exam_types_named(message) or subject_named(message)):
        return False
    named = {w.removeprefix("ال") for w in text.split() if w not in _AROUND_A_NAME}
    sent = {w.removeprefix("ال") for e in conversation.exams for language in ("ar", "en") for w in norm(f"{title(e, language)} {e.document_type or ''}").replace("_", " ").split()}
    return bool(named) and not named & sent


def read_followup(message: str, conversation: Conversation) -> Asked | None:
    if not conversation.exams:
        return None
    text = norm(message)
    if not text or _GREETING.search(text) and len(text.split()) <= 3:
        return None
    terms = tuple(terms_named(message, conversation))
    if not terms and _asks_what_a_test_is(message, text, conversation):
        return None
    exams, unknown = _which(message, conversation)
    if not conversation.ours and not (exam_types_named(message) or _IMAGE.search(text) or _SCAN.search(text)):
        exams, unknown = (), False                                           # "الأول" now means the first doctor or time of the booking agent's list
    subject, panel = subject_named(message) if not any(kind != "finding" for kind, _ in terms) else None, None
    if subject is not None:
        shown = tuple(e.number for e in conversation.exams if _shows(e, subject))
        among = tuple(n for n in shown if n in exams)
        if shown and not unknown or shown and exam_types_named(message) == ["kidney_ct"]:        # "للكلى": the reports about the kidneys, whatever was talked about last
            exams, unknown, panel = among or shown, False, next(iter(SUBJECTS[subject][0]), None)
        elif not shown and not terms and not unknown:                        # "أشعة الصدر" that was never sent is answered with what was sent
            here = (conversation.exams[-1].number,)
            if BOOKING.search(text) or _PRICE.search(text) or _SERVICE.search(text) or _SPECIALIST.search(text) or not (conversation.ours or _MINE.search(text)) or not (_asks(text) or _QUESTION.search(message)):
                return None                                                  # never answered from a report about something else
            return Asked("absent", here, about=subject)
    pointed = bool(terms or exams or unknown)
    here = exams or (tuple(conversation.focus) if conversation.focus else (conversation.exams[-1].number,))
    if terms and not exams:
        here = _holding(terms, conversation) or here

    if _SPECIALIST.search(text) and (pointed or conversation.ours) and not re.search(r"دكتور(?:ه)? [ء-ي]{3,}.*(?:تخصصه|تخصصها)", text):
        return Asked("specialist", here, terms, panel=panel)
    if _about_keeping(text):
        return Asked("kept", here)
    if BOOKING.search(text) or _PRICE.search(text) or _SERVICE.search(text):
        return None
    if _COMPARE.search(text) and len(terms) >= 2:
        return Asked("compare", here, terms)
    if _COMPARE.search(text) and len(terms) < 2 and len(conversation.exams) > 1 and (conversation.ours or pointed):
        return Asked("overview", exams if len(exams) > 1 else tuple(e.number for e in conversation.exams))
    if not conversation.ours and not (pointed and _asks(text)):
        return None                                                          # the last subject was the booking agent's: only a clear question about a result comes back here
    if _TREATMENT.search(text):
        return Asked("treatment", here, terms, panel=panel)
    if _WHY.search(text) and (terms or _THIS.search(text) or conversation.topic or len(text.split()) <= 2):
        return Asked("why", here, terms)
    if MEANING.search(text) and terms:
        return Asked("meaning", here, terms)
    if _SERIOUS.search(text):
        return Asked("serious", here, terms)
    if _NEXT.search(text):
        return Asked("next", here, terms, panel=panel)
    if _EXPLAIN.search(text) or _HOW_MUCH.search(text) or unknown:
        return Asked("explain", here, terms, unknown=unknown)
    if _NORMAL.search(text):
        if re.search(r"قيم|تحليل|\bvalues?\b", text) and not exams:             # "باقي القيم" is about the latest lab report, whatever was explained last
            here = next(((e.number,) for e in reversed(conversation.exams) if e.exam_type == LAB), here)
        return Asked("normal", here, terms)
    if MEANING.search(text) and (exams or _THIS.search(text) or len(text.split()) <= 3):
        return Asked("explain", here, terms)
    if terms:
        return Asked("meaning", here, terms)
    if exams and len(text.split()) <= 4:
        return Asked("explain", here, terms)
    if _QUESTION.search(message) and (exams or _THIS.search(text)):
        return Asked("general", here, terms)
    return None


def _about_keeping(text: str) -> bool:
    """"Will the doctor see the result?", "save it in my file": where a result goes."""
    return bool(_RESULT.search(text) and (_KEEP.search(text) or _PASS_ON.search(text) and _RECEIVER.search(text)))


def _asks(text: str) -> bool:
    """It asks something about a result; naming one ("تحليل دم", "السكر") can also be the answer to the booking agent's question."""
    return bool(_IMAGE.search(text)) or any(p.search(text) for p in (_COMPARE, _WHY, _EXPLAIN, _SPECIALIST, _SERIOUS, _TREATMENT, _NEXT, _NORMAL, _MINE, MEANING))


def comes_back(message: str) -> bool:
    """After the booking agent's reply: whether a message is about the images again."""
    text = norm(message)
    return _asks(text) and not (BOOKING.search(text) or _PRICE.search(text) or _SERVICE.search(text))


def wants_booking(message: str) -> bool:
    return bool(BOOKING.search(norm(message)))


def about_a_result(message: str) -> bool:
    """A question that only a result can answer ("ليه الـ RBC قليل؟", "أروح لدكتور تخصص إيه؟"), before there is one."""
    text = norm(message)
    if BOOKING.search(text) or _PRICE.search(text) or _SERVICE.search(text):
        return False
    return names_a_value(message) or any(p.search(text) for p in (_SPECIALIST, _SERIOUS, _NEXT)) or bool((_EXPLAIN.search(text) or _HOW_MUCH.search(text) or MEANING.search(text) or _WHY.search(text)) and (_THIS.search(text) or exam_types_named(message)))


def names_a_value(message: str) -> bool:
    return any(a.words and names(message, a.words) for a in ANALYTES.values())


_NOT_SENT = re.compile(r"^(?:لا|لاء|no|nope|nah|la2|laa|la)(?:\s|$)|مش موافق|غير موافق|مش عايز|مش عاوز|متبعت|ما تبعت|ماتبعت|بلاش|رافض|\bdon'?\s?t\b|\bdo not\b|\bnot agree|\bdisagree")
_AGREES = {"موافق", "موافقه", "اوافق", "ابعت", "ابعتها", "ابعتهم", "ابعته", "ايوه", "ايوا", "ايو", "اه", "نعم", "اوك", "اوكي", "تمام", "ماشي", "agree", "agreed", "yes", "yeah", "yep", "ok", "okay", "sure",
           "send", "aywa", "mwafe2", "mowafe2", "tamam", "mashy"}
_AGREES_WITH = {"انا", "علي", "صوره", "الصوره", "صور", "رقم", "بس", "هي", "هو", "ده", "دي", "دول", "و", "تحليل", "تقرير", "تحاليل", "دم", "فعلا", "كلهم", "الاتنين", "طيب", "يا", "ريت", "من", "فضلك", "لو", "سمحت",
                "i", "it", "them", "the", "image", "images", "number", "only", "and", "is", "a", "lab", "report", "reports", "this", "these", "please", "both", "all", "to"}


def reads_consent(message: str, numbers: Iterable[int]) -> tuple[bool, tuple[int, ...]] | None:
    """The answer to "may I send these images to be read?": (agreed, which of ``numbers``), or None when it is not a plain yes or no.
    Anything with a condition or another subject is not consent."""
    waiting = tuple(numbers)
    words = _spaced(message).split()
    if not words or len(words) > 12:
        return None
    text = " ".join(words)
    named = tuple(n for n in waiting if str(n) in words or any(o == n and re.search(pattern, text) for o, pattern in _ORDINALS))
    if _NOT_SENT.search(text) or _NOT_SENT.search(norm(message)):
        return False, named or waiting
    if any(w in _AGREES for w in words):
        rest = [w for w in words if w not in _AGREES and w not in _AGREES_WITH and not w.isdigit() and w.lstrip("و") not in ("",) and not any(re.fullmatch(p, w) for _, p in _ORDINALS)]
        others = [w for w in words if w.isdigit() and int(w) not in waiting]
        if not rest and not others:
            return True, named or waiting
    return None


def _holding(terms: Iterable[tuple[str, str]], conversation: Conversation) -> tuple[int, ...]:
    held: list[int] = []
    for kind, key in terms:
        for exam in reversed(conversation.exams):
            if (kind == "finding" and exam.exam_type == key.split(":")[0]) or \
                    (kind in ("value", "raw") and any(key in (v.canonical_name, v.raw_name) for v in exam.values)):
                held.append(exam.number)
                break
    return tuple(dict.fromkeys(held))


def finding_named(key: str) -> Finding:
    exam_type, finding = key.split(":")
    return EXAMS[exam_type].findings[finding]


def generic_booking(message: str) -> bool:
    """A booking request that names no specialty, doctor, place or day: "ممكن أحجز مع دكتور؟"."""
    text = norm(message)
    if not BOOKING.search(text):
        return False
    rest = re.sub(BOOKING.pattern + r"\w*", " ", text)
    known = {"ممكن", "عايز", "عايزه", "عاوز", "عاوزه", "اقدر", "ينفع", "محتاج", "محتاجه", "مع", "عند", "ل", "دكتور", "لدكتور", "الدكتور", "كشف", "متخصص", "مختص", "مناسب",
             "من", "فضلك", "لو", "سمحت", "لي", "انا", "طيب", "طب", "تمام", "ايوه", "اه", "يا", "ريت", "علي", "عشان", "بخصوص", "النتيجه", "دي", "ده", "الاشعه", "التحليل", "كمان",
             "can", "could", "i", "want", "to", "a", "an", "with", "doctor", "the", "please", "need", "would", "like", "me", "for", "this", "yes", "ok", "specialist", "my", "result", "results",
             "about", "you", "ayez", "ayza", "ma3", "doktor", "mumken"}
    return all(word in known or not _WORD.fullmatch(word) or len(word) == 1 for word in rest.split())
