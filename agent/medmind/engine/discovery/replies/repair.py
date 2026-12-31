"""Component 9 (B-29): a reply with a fault of FORM is corrected by code instead of being thrown away.

Live on 25 December, 6 of 10 replies were refused at least once: a word that fits one gender, a question already asked, a question for a
day under a list of places, or "4 places tomorrow" for places of several days. Each refusal cost another model call (1 to 1.5 s) and in
three turns the second answer was refused too, so the patient got the fixed text.

Here the wrong word is replaced, or the wrong SENTENCE is dropped and the server's own sentence takes its place. The corrected reply must
then pass EVERY rule of the validator, like any other; if it does not, the first refusal stands and the other model is asked, as before.
A fault of CONTENT is never corrected (a booking, a price, a medicine, preparation, an address, an unknown name or number): a model that
says one of those is not to be trusted with the rest of the sentence.
"""
from __future__ import annotations

import re
from typing import Any, Callable

GENDER, REPEATED = "gendered address form", "a question of the last replies is repeated"
OTHER_DAYS, NO_DATE = "places of other days counted as the asked day", "a later-date place without its date"
OTHER_DOCTORS = "doctors of other days counted as the asked day"
FORM_FAULTS = frozenset({
    GENDER, "slash form", REPEATED, OTHER_DAYS, NO_DATE, OTHER_DOCTORS, "the question under the places is not for a place", "the day is asked again",
    "the visit mode is asked again", "what the patient looks for is asked again", "a removed condition is asked again",
    "search jargon instead of what was found"})

_L = "(?<![\u0621-\u064A])", "(?![\u0621-\u064A/])"


def _word(pattern: str) -> re.Pattern:
    return re.compile(_L[0] + "(?:" + pattern + ")" + _L[1])


# "you" in one gender -> "we", or the person without a gender. In this order: the longer phrase first.
_NEUTRAL = [(re.compile(_L[0] + r"(?:تحبي?|حابب|حابة|عايزة?|عاوزة?)\s+(?:إن(?:ي|نا)?\s+)?(?=[نأ][\u0621-\u064A])"), "")] + [      # تحب نحجز -> نحجز
    (_word(a), b) for a, b in (
    (r"(?:تقدري?|ممكن)\s+تختار[ي]?", "ممكن نختار"), (r"(?:تقدري?|ممكن)\s+تحدد[ي]?", "ممكن نحدد"), (r"(?:تحبي?|عايز|عايزة|عاوز|عاوزة)\s+تختار[ي]?", "نختار"),
    (r"(?:تحبي?|عايز|عايزة|عاوز|عاوزة)\s+تحدد[ي]?", "نحدد"),
    (r"تختار[ي]?|اختار[ي]?", "نختار"), (r"تحدد[ي]?|حدد[ي]?", "نحدد"), (r"جرب[ي]?", "نجرب"),
    (r"ليكي?|لكي?", "لحضرتك"), (r"عندكي?", "عند حضرتك"), (r"معاكي?", "مع حضرتك"))]

_QUESTIONS = {
    "place": (("أنهي مكان يناسب حضرتك؟", "نختار أنهي مكان فيهم؟", "نكمّل مع أنهي مكان؟"),
              ("Which place suits you?", "Which of these places shall we go with?", "Which place would you like to continue with?")),
    "time": (("أنهي وقت يناسب حضرتك هناك؟", "نختار أنهي ميعاد هناك؟"), ("Which time suits you there?", "Which of those times shall we take?")),
}


def neutral(text: str) -> str:
    for pattern, other in _NEUTRAL:
        text = pattern.sub(other, text)
    return re.sub(r"[ \t]{2,}", " ", text)


def _split(text: str) -> list[str]:
    """The sentences with their closing marks; a token such as {V1.date} is never cut."""
    held = re.sub(r"\{([A-Z]+\d*)\.([a-z]+)\}", "{\\1\ue001\\2}", text)
    return [s.replace("\ue001", ".") for s in re.findall(r"[^.!?؟\n]+[.!?؟\n]*", held)]


def _is_question(sentence: str) -> bool:
    return "?" in sentence or "؟" in sentence


def _lead(facts: Any, arabic: bool) -> str | None:
    """What was found, when the listed places are not all of the asked day: the counts of this turn, each with its own day."""
    from medmind.engine.discovery.replies.doctor import count_ar, later_places_ar

    counts = facts.payload["counts"]
    on_day, later = counts.get("places_on_date") or 0, counts.get("places_later") or 0
    if "DATE" not in facts.refs or not (on_day or later):
        return None
    if on_day:
        if arabic:
            return f"لقيت مواعيد يوم {{DATE}} في {count_ar(on_day, 'مكان', 'مكانين', 'أماكن', 'مكان')}" + (f"، وفي {later_places_ar(later)}." if later else ".")
        return (f"I found appointments on {{DATE}} at {on_day} place{'s' if on_day != 1 else ''}"
                + (f", and at {later} more on another day." if later else "."))
    return "مفيش مواعيد يوم {DATE}، بس لقيت مواعيد في أيام تانية." if arabic else "There are no appointments on {DATE}, but I found openings on other days."


def repair(template: str, reason: str, facts: Any, check: Callable[[str], None]) -> str | None:
    """The corrected template, already accepted by ``check``; None when it cannot be corrected here."""
    from medmind.engine.discovery.replies.generator import UngroundedReply, _question_key

    arabic = facts.payload.get("reply_language") != "en"

    def fault(text: str) -> str | None:
        try:
            check(text)
        except UngroundedReply as exc:
            return str(exc)
        return None

    if reason not in FORM_FAULTS:
        return None
    text = neutral(template) if arabic else template
    found = fault(text)
    if found is None:
        return text
    listed = facts.payload.get("selection_list")
    if found not in FORM_FAULTS or listed is None or facts.payload.get("must_ask"):
        return None                                      # what has to be asked is the model's to ask: only under a list is the question the server's

    kept, dropped = [], []
    for sentence in _split(text):
        why = fault(sentence.strip())
        if why is not None and why not in FORM_FAULTS:
            return None
        (kept if why is None else dropped).append((sentence.strip(), why))
    said = [s for s, _ in kept if not _is_question(s)]
    if not said or any(why in (OTHER_DAYS, NO_DATE, OTHER_DOCTORS) for _, why in dropped):
        lead = _lead(facts, arabic)
        if lead is None:
            return None
        said = [lead]
    asked = [s for s, _ in kept if _is_question(s)]
    if not asked:
        recent = {_question_key(q) for q in facts.payload.get("recent_questions") or ()}
        pool = _QUESTIONS["time" if listed.get("place_chosen") else "place"][0 if arabic else 1]
        asked = [next((q for q in pool if _question_key(q) not in recent), pool[-1])]
    corrected = " ".join([*said, asked[-1]])
    return corrected if fault(corrected) is None else None
