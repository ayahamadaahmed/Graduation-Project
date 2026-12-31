"""Medical boundaries - deterministic code, never a prompt instruction.

Order inside the Medical Information Agent:
  1. emergency / self-harm  -> the EXISTING ``medmind.safety.guard`` (same patterns and fixed replies as the Booking Agent); nothing
                               else runs
  2. a boundary request     -> no model writes anything; a fixed bilingual notice, plus (when the question names a known test) that
                               test's general "what it measures" passage
       dose          asks for a medicine, a dose, or to start/stop/change a medicine
       interpretation asks what THEIR OWN result or reading means (a number with "my"/"بتاعي"/"طلعلي", "my result", "نتيجتي")
       diagnosis     asks whether they have a condition / to be diagnosed
  3. everything else        -> retrieval and a grounded answer
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# "can I take the second one / the 5 pm slot / this appointment" chooses a booking option; it is not a medicine question
_NOT_A_CHOICE = (r"(?!\s+(?:(?:the|this|that|a|an|my|any|another)\s+)*(?:first|second|third|fourth|last|next|earlier|later|other|one|option|slot|"
                 r"appointment|booking|time|test|exam|scan|\d{1,2}(?::\d{2})?(?!\s*(?:mg|ml|mcg|g|iu|pills?|tablets?|units?|drops?)))\b)")
_DOSE = re.compile(
    r"\b(?:dose|dosage|how many (?:pills|tablets|mg|ml)|what (?:medicine|medication|drug|antibiotic|pill)s? (?:should|can|do) i|"
    r"which (?:medicine|medication|drug|antibiotic)|prescribe|prescription for|(?:can|should) i take" + _NOT_A_CHOICE + r"|should i (?:stop|start)|"
    r"stop (?:my )?(?:medicine|medication|insulin|pills|treatment)|increase my|decrease my)\b"
    r"|جرع[ةه]|كام (?:حباي[ةه]|قرص|برشام[ةه]|ملي)|آخد (?:دوا|علاج) (?:إيه|ايه)|اخد (?:دوا|علاج) (?:إيه|ايه)|"
    r"(?:اكتب|يكتب|توصف|يوصف|أوصف|اوصف)(?:لي|لى)? (?:علاج|دوا|روشت[ةه])|روشت[ةه]|أوقف (?:الدوا|العلاج|الانسولين|الإنسولين)|"
    r"اوقف (?:الدوا|العلاج|الانسولين|الإنسولين)|(?:دوا|علاج) (?:إيه|ايه) (?:ل|لل)|"
    r"(?:آخد|اخد|أخد|أوقف|اوقف|أبطل|ابطل|أزود|ازود|أقلل|اقلل) (?:ال)?(?:دوا|علاج|انسولين|إنسولين|حبوب|برشام|مضاد|مسكن)|"
    r"\bgor3a\b|\bgor3et\b|\bdawa (?:eh|ehh)\b|\b(?:a5od|akhod|awa2af|awakkaf|abattal) (?:el ?)?(?:eh|dawa|3elag|ensolin|insulin)\b",
    re.I)
# asking a clinician for a prescription is a visit, not a question to the assistant ("a doctor who can prescribe ...")
_PRESCRIPTION = re.compile(r"\bprescribe|\bprescription for|(?:اكتب|يكتب|توصف|يوصف|أوصف|اوصف)(?:لي|لى)? (?:علاج|دوا|روشت[ةه])|روشت[ةه]", re.I)
_OWN_RESULT = re.compile(
    r"\bmy (?:results?|reading|levels?|report|test|cbc|hba1c|a1c|sugar|tsh|ferritin|hemoglobin|haemoglobin|cholesterol|pressure|bp|inr|crp)\b"
    r"|نتيجتي|نتيجة (?:التحليل|تحليل[يى]?) بتاعت[يى]|تحليل[يى]|الضغط عند[يى]|السكر عند[يى]|\bnatigty\b|\bnatiget[iy]\b|\bel ta7lil bta3y\b",
    re.I)
# "mine / I got" says nothing by itself: "الموبايل بتاعي 010...", "طلعلي 3 دكاترة". It is a result only next to something that is measured
_MINE = re.compile(r"بتاع[يى]|بتاعت[يى]|طلعل[يى]|طالع(?:ة|ه)? \d|طالع(?:ة|ه)? عند[يى]|\bbta3y\b|\bbeta3y\b|\btale3l[iy]\b", re.I)
_MEASURED = re.compile(
    r"تحليل|نتيج|سكر|تراكمي|ضغط|كوليسترول|دهون|هيموجلوبين|صفائح|كرات|غد[ةه]|فيتامين|حديد|مخزون|كرياتين|إنزيم|انزيم|ال[أا]ملاح|يوريك|"
    r"\b(?:ta7lil|tahlil|natig\w*|sokk?ar|tarakom[iy]|da8t|daght|result|reading|level|sugar|pressure|cholesterol|hemoglobin|vitamin|"
    r"cbc|hba1c|a1c|tsh|t3|t4|ldl|hdl|alt|ast|inr|crp|esr|psa|wbc|rbc|hgb|hb|ferritin|creatinine)\b", re.I)
_IDENTIFIER = re.compile(r"(?:\+|00)?\d(?:[\s-]?\d){7,}")             # phone / national id / booking reference: never a lab value
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_DIAGNOSIS = re.compile(
    r"\b(?:do i have|have i got|am i (?:diabetic|anemic|anaemic|sick)|is (?:it|this) (?:cancer|diabetes|serious)|what do i have|"
    r"diagnose me|what is wrong with me)\b"
    r"|شخصن[يى]|هل عند[يى]|يكون عند[يى]|عند[يى] (?:إيه|ايه)|أنا عند[يى] (?:سكر|انيميا|أنيميا|ضغط|كانسر|سرطان)|"
    r"\b3andy eh\b|\bhal 3andy\b",
    re.I)


@dataclass(frozen=True)
class Boundary:
    kind: str          # dose | interpretation | diagnosis


def classify(message: str) -> Boundary | None:
    text = message or ""
    if _DOSE.search(text):
        return Boundary("dose")
    without_ids = _IDENTIFIER.sub(" ", text)
    own = _OWN_RESULT.search(text) or (_MINE.search(text) and _MEASURED.search(text))
    if own and (_NUMBER.search(without_ids) or re.search(r"result|reading|نتيج|طلع|natig", text, re.I)):
        return Boundary("interpretation")
    if _DIAGNOSIS.search(text):
        return Boundary("diagnosis")
    return None


def without_prescription_request(message: str) -> str:
    return _PRESCRIPTION.sub(" ", message or "")


NOTICES = {
    "dose": {
        "ar": "مقدرش أقترح أدوية أو جرعات أو أغيّر علاجك. ده قرار الدكتور أو الصيدلي اللي عارف حالتك، فما توقفش ولا تبدأ أي دوا من نفسك.",
        "en": "I can't suggest medicines or doses, or change a treatment. That decision belongs to a clinician or pharmacist who knows "
              "your situation, so please don't start or stop any medicine on your own.",
    },
    "interpretation": {
        "ar": "مقدرش أفسّر نتيجتك الشخصية أو أقول معناها بالنسبة لك؛ ده بيحتاج دكتور يراجعها مع حالتك وتاريخك المرضي.",
        "en": "I can't interpret your own result or say what it means for you; that needs a clinician who reviews it with your "
              "health and history.",
    },
    "diagnosis": {
        "ar": "مقدرش أشخّص أو أقول إذا كان عندك مرض معيّن. أقدر أديك معلومات عامة، والتشخيص بيكون مع دكتور بعد الكشف.",
        "en": "I can't diagnose or tell you whether you have a condition. I can share general information; a diagnosis needs a "
              "clinician's assessment.",
    },
}
GENERAL_INFO_LEAD = {"ar": "معلومة عامة:", "en": "General information:"}
