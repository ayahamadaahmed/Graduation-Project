"""Context-aware routing between the Booking Agent and the Medical Information Agent. Deterministic: no model call.

A turn goes to the Medical Information Agent only when ALL of these hold:
  * it does not ask for a booking action, a price, availability, a time or a place (those stay with the Booking Agent, whose
    SQL/MCP data are authoritative) - see ``_BOOKING``. Two exceptions: a dose / own-result / diagnosis question that merely mentions a
    day, a doctor or a lab still gets its safety notice (``_boundary``); and a message with both a medical question and a booking
    request (``_mixed``) gets the medical answer now, with its booking half offered back and replayed on "yes";
  * and either
      - it is an EXPLANATORY question ("what is", "يعني إيه", "ya3ni eh", "بيقيس إيه", "do I need to fast", ...) that names a topic
        of a medical document by one of its aliases, or
      - it is an explanatory follow-up right after a medical answer ("do I need to fast for it?"): the topic of that answer is the
        referent, or
      - it is a dose / own-result / diagnosis request (``rag_agent.medical_information.safety``): the fixed safety notice is the right answer.

A booking message that refers back to the last medical topic ("book this test tomorrow", "احجزلي التحليل ده بكرة") stays a booking
message; the router only adds the topic's catalog name in brackets so the Booking Agent's own catalog recognition finds the test.
It never decides the booking, the provider, the day or anything else.

Everything else is the Booking Agent's, exactly as before.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from rag_agent.medical_information.safety import _IDENTIFIER, classify, without_prescription_request
from rag_agent.knowledge.schema import MEDICAL_DOCUMENT_TYPES

_EXPLAIN = re.compile(
    r"^\s*(?:what(?:'s| is| are| does| do)\b|explain\b|define\b|meaning of\b|tell me about\b|why (?:is|are|do|does|would)\b|"
    r"is .{1,40}\b(?:dangerous|serious|painful)\b|does .{1,30}\bhurt\b|how is\b)"
    r"|\b(?:do i need to fast|should i fast|need fasting|what (?:does|do) .{1,40} (?:measure|show|treat|check|mean)|"
    r"difference between)\b"
    r"|يعني (?:ا|إ)يه|(?:ا|إ)يه (?:هو|هي|معنى|فايد[ةه]|الفرق)|ما (?:هو|هي|معنى)|اشرح|معنى|"
    r"بيقيس (?:ا|إ)يه|بيعالج (?:ا|إ)يه|بيبين (?:ا|إ)يه|بيتعمل (?:ليه|امتى|إمتى)|بيتطلب (?:ليه|امتى|إمتى)|بيعملوا .{1,30} ليه|ليه بيعملوا|"
    r"لازم (?:أ|ا)صوم|محتاج(?:ة)? صيام|خطير|بيوجع(?!ن[يى]|ه|ها|ك)|الفرق بين|(?:بتتعمل|بتتطلب|بيتعملوا) (?:ليه|امتى|إمتى)|مهم[ةه]? ليه|ليه مهم|ليه .{0,30}(?:بيطلب|بتطلب|طلب)|عين[ةه] .{0,30}(?:إزاي|ازاي)|"
    r"\bya3ni (?:eh|ehh|a)\b|\beh (?:howa|heya|hya|ma3na)\b|\bby2ees eh\b|\bbey2ees\b|\bby3mel eh\b|\bbey3mel eh\b|\blazem asoom\b|"
    r"\bma3na\b|\bfayda\b|"
    # indirect ways of asking, in the three registers ("عايز أعرف عن ...", "... ده إيه؟", "3ayez a3raf 3an ...", "... da eh")
    r"\b(?:i want to know (?:what|about|more)|information (?:about|on)|learn about|how (?:do|should|can) i (?:collect|prepare for|give)|(?:can|could) you (?:explain|tell me))\b|"
    r"(?:أ|ا)عرف (?:عن|يعني|(?:أ|ا)كتر|معلومات)|معلومات عن|(?:إ|ا)يه تحليل|(?:أ|ا)صوم|أكون صايم|اكون صايم|"
    r"\ba3raf (?:3an|eh|aktar)\b|\bma3lomat 3an\b|\bd(?:a|ah|e|eh|i|ih) ehh?\b|\behh? (?:da|dah|deh|ta7lil)\b|\bma7tag asoom\b|\basoom\b",
    re.I)
# symptoms, causes ... of a condition or a test, or its name and "إيه؟" / "ليه؟" / "leh?", unless the patient speaks of their own body ("عندي أعراض ..., أروح لمين؟" looks for a doctor)
_ABOUT_A_CONDITION = re.compile(
    r"\b(?:symptoms?|causes?|signs?|complications?|prevention) of\b|\bwhat causes\b|(?:أ|ا)عراض|(?:أ|ا)سباب|علامات|مضاعفات|الوقاي[ةه] من|\b(?:a3rad|asbab)\b|(?:(?:إ|ا)يه|ليه|\b(?:l?ehh?|leih))\s*[؟?]*\s*$", re.I)
_OWN_BODY = re.compile(r"عند[يى]|بعاني|حاسس|حاس[ةه]|(?:أ|ا)روح|حالتي|\b(?:i|i'm|my|me|3andy|arou7|arooh|7ases)\b", re.I)
_BOOKING = re.compile(
    r"\b(?:book|booking|appointment|reserve|schedule|cancel|reschedule|price|cost|how much|available|availability|slots?|tomorrow|"
    r"today|tonight|next week|where|nearest|near me|branch|lab|labs|laboratory|clinic|hospital|doctor|dr|center|centre)\b"
    r"|احجز|أحجز|حجز|احجزلي|ميعاد|موعد|مواعيد|الغي|ألغي|إلغاء|الغاء|اغير|أغير|بكام|سعر|اسعار|أسعار|متاح|فاضي|بكر[ةه]|النهارد[ةه]|"
    r"انهارد[ةه]|فين|اقرب|أقرب|فرع|معمل|معامل|عياد[ةه]|مستشف[يى]|دكتور|دكتور[ةه]|مركز|"
    r"\b(?:a7gez|e7gez|e7gezly|7agz|me3ad|ma3ad|bokra|bukra|ennaharda|fein|fen|mo3amal|ma3mal|3eyada|mostashfa|doktor|dktor)\b"
    r"|\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b"
    # what a provider offers is a catalog question, not education ("what are the dermatology services?", "عندكم تحليل ...؟")
    r"|\bservices?\b|\bdo you (?:have|offer|do)\b|\byou offer\b|خدمات|خدم[ةه]|عندكم|عندكو|بتقدموا|متوفر|موجود|\b(?:3andoko|3andko|3andokom|khadamat)\b",
    re.I)
_BOOK_VERB = re.compile(r"\b(?:book|reserve|schedule)\b|احجز|أحجز|احجزلي|حجز|\b(?:a7gez|e7gez|e7gezly)\b", re.I)
_REFERENT = re.compile(
    r"\b(?:this|that|the) (?:test|analysis|one|exam|check)\b|\bbook it\b|\bit\b|التحليل (?:ده|دا|دي)|الفحص (?:ده|دا)|(?:^|\s)(?:ده|دا)(?:\s|$|[؟?.!])|"
    r"\bel ta7lil (?:da|dah|deh)\b|\b(?:da|dah|deh)\b",
    re.I)
_PERSON = re.compile(r"\b(?:doctor|dr|dr\.)\b|دكتور|دكتورة|\bdoktor\b", re.I)
# "why would a doctor order a CBC?", "ليه الدكتور طلب مني CBC؟": the doctor who orders a test is not a doctor to look for
_ORDERED_BY = re.compile(r"\b(?:a |the |my )?(?:doctor|dr)s? (?:order|ask for|request|want|need|check)(?:s|ed)?\b|(?:ال)?دكتور(?:[ةه]|ي)? (?:ممكن )?(?:ب?ي|ب?ت)?طلب\w*", re.I)
# words that ask for a booking operation or live data; the other _BOOKING words (today, doctor, lab, where ...) are only context
_ACTION = re.compile(
    r"\b(?:book|booking|appointment|reserve|schedule|cancel|reschedule|price|cost|how much (?:is|are|does|do|for)|available|availability|slots?)\b"
    r"|\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b|احجز|أحجز|حجز|ميعاد|موعد|مواعيد|الغي|ألغي|إلغاء|الغاء|اغير|أغير|بكام|سعر|اسعار|أسعار|متاح|فاضي|"
    r"\b(?:a7gez|e7gez|e7gezly|7agz|me3ad|ma3ad)\b", re.I)
_SEEKS = re.compile(r"عايز|عاوز|محتاج|رشح|دور(?:لي| لي)|\b(?:i need|i want|looking for|find me|recommend|3ayez|3ayza|3awez|3awza|me7tag|m7tag)\b", re.I)
_CLAUSE = re.compile(
    r"[?؟!\n;؛]+|\.(?!\d)|[,،](?!\d)|\b(?:and|then|also|plus|w|wi|ba3den|kaman)\b|\s(?:وبعدين|وبعدها|وكمان|بعدين|كمان)\s"
    r"|\sو(?=(?:عايز|عاوز|احجز|أحجز|حجز|بكام|سعر|ممكن|هل|إيه|ايه|يعني|لازم|محتاج|أوقف|اوقف|آخد|اخد|فين|معمل|دكتور))", re.I)
_YES = re.compile(
    r"^\s*(?:yes|yeah|yep|sure|ok|okay|go ahead|please do|اه|آه|ايوه|أيوه|ايوة|أيوة|ايوا|تمام|ماشي|ياريت|يا ريت|اكيد|أكيد|حابب|حابة|كمل|موافق|"
    r"aywa|aiwa|ah|tamam|mashy|yaret|akid)(?:[\s,،]+(?:yes|please|go ahead|do it|book it|continue|من فضلك|لو سمحت|كمل|ياريت|احجز|kamel|"
    r"law sama7t))*\s*[.!؟?]*\s*$", re.I)
# what a booking clause may contain and still be about the topic just asked ("... and book it for me tomorrow", "وبكام")
_BARE = frozenset("""book booking reserve schedule it for me tomorrow today tonight next week please price cost much one want need like i'd nearest near
احجز احجزلي أحجز أحجزه احجزه احجزهولي حجز بكره بكرة النهارده النهاردة انهارده بكام سعر سعره بكره اقرب أقرب فين معمل لي
e7gez e7gezly a7gez 7agz bokra bukra ennaharda bkam fein fen""".split())
_FOLLOW_UP_TURNS = 2
_MAX_CONTINUATION = 200


@dataclass(frozen=True)
class Decision:
    kind: str                       # "medical" | "referent"
    query: str                      # what the medical agent reads (medical) / the booking message the Booking Agent reads (referent)
    reason: str                     # alias | follow_up | boundary | mixed | referent | offer_accepted  (logged; never message text)
    topic: str | None = None
    continuation: str | None = None     # mixed: the booking half of the message, offered back after the medical answer
    continuation_bare: bool = False     # ... which names nothing itself, so the medical topic's catalog name completes it


def is_explanatory(message: str) -> bool:
    """An explanatory question with no booking or live-data word in it."""
    return _asks(message or "") and not _booking(message or "")


def _asks(text: str) -> bool:
    return bool(_EXPLAIN.search(text)) or bool(_ABOUT_A_CONDITION.search(text) and not _OWN_BODY.search(text))


def medical_aliases(retriever, message: str) -> dict[str, int]:
    matches = retriever.lexical.alias_matches(message)
    medical = {doc for doc in matches if retriever.lexical.by_document[doc][0]["document_type"] in MEDICAL_DOCUMENT_TYPES}
    return {doc: size for doc, size in matches.items() if doc in medical}


def _booking(text: str) -> bool:
    return bool(_BOOKING.search(_ORDERED_BY.sub(" ", text)))


def _boundary(text: str) -> bool:
    """A dose / own-result / diagnosis request the medical agent must answer with its fixed notice, although the message also mentions a
    day, a doctor or a lab ("should I stop my insulin tomorrow?")."""
    found = classify(text)
    if found is None or _ACTION.search(text):
        return False
    if not _booking(text):
        return True
    if found.kind == "dose":
        return classify(without_prescription_request(text)) is not None        # "a doctor who can prescribe ..." asks for a visit
    return not _SEEKS.search(text)                                             # "I need a diabetes doctor, my HbA1c is 9" as well


def _mixed(retriever, text: str) -> Decision | None:
    """A message with a medical question in one clause and a booking or live-data request in another."""
    clauses = [c.strip() for c in _CLAUSE.split(text) if c and c.strip()]
    if len(clauses) < 2:
        return None
    booking = [c for c in clauses if _booking(c) and not _boundary(c)]
    if not booking:
        return None
    others = [c for c in clauses if c not in booking]
    question = next((c for c in others if _boundary(c) and classify(c).kind == "dose"), None)
    reason = "boundary"
    if question is None:
        question = next((c for c in others if _asks(c) and medical_aliases(retriever, c)), None)
        reason = "mixed"
    if question is None:
        return None
    rest = " ".join(booking)
    keep = len(rest) <= _MAX_CONTINUATION and not _IDENTIFIER.search(rest)     # personal numbers are never kept
    words = [w for c in booking for w in re.findall(r"[^\s.,،!?؟]+", c.lower())]
    bare = bool(_REFERENT.search(rest)) or all(w in _BARE or w.lstrip("و") in _BARE for w in words)
    return Decision("medical", question, reason, continuation=rest if keep else None,
                    continuation_bare=bare and not _PERSON.search(rest) and not medical_aliases(retriever, rest))


def decide(retriever, message: str, memory: dict | None, turn_number: int) -> Decision | None:
    text = message or ""
    offer = (memory or {}).get("offer")
    if offer and turn_number - int(offer.get("turn", -99)) == 1 and _YES.match(text):
        return Decision("referent", offer["text"], "offer_accepted", (memory or {}).get("topic"))
    recent = memory if memory and turn_number - int(memory.get("turn", -99)) <= _FOLLOW_UP_TURNS else None
    if _boundary(text) and not _booking(text):
        return Decision("medical", text, "boundary")
    if _booking(text):
        mixed = _mixed(retriever, text)
        if mixed is not None:
            return mixed
        if _boundary(text):
            return Decision("medical", text, "boundary")
        if recent and recent.get("related_service") and _BOOK_VERB.search(text) and _REFERENT.search(text) \
                and not _PERSON.search(text) and not medical_aliases(retriever, text):
            return Decision("referent", f"{text} ({recent['related_service']})", "referent", recent.get("topic"))
        return None
    if not _asks(text):
        return None
    if medical_aliases(retriever, text):
        return Decision("medical", text, "alias")
    if recent and recent.get("title"):
        return Decision("medical", f"{text} ({recent['title']})", "follow_up", recent.get("topic"))
    return None
