"""How the patient says the visit happens (in the clinic or online) and which day, read by code, never assumed.

One reader (``_read``) behind every function here, so the Global and the provider engines always agree (Component 1: there were two, and
they disagreed on "online instead of in person"). It works on the shared normalization (medmind.entity_resolution.normalize) and knows, for
each visit-type phrase, whether the patient asks for it or refuses it:

  "أونلاين"                              asked for
  "مش أونلاين" / "مش عايز أونلاين"       refused: never stored as the patient's choice
  "أونلاين بدل العيادة"                  online asked for; the replaced one is not a statement

Refusing one type does not choose the other one: the patient is asked. Commas and full stops end a refusal ("مش في العيادة، أونلاين").
This module imports nothing of the conversation engines.
"""
from __future__ import annotations

import re
from typing import Any

from medmind.entity_resolution.normalize import normalize

IN_PERSON, ONLINE = "in_person", "online"

# written on the normalized form (hamza forms -> ا, ة -> ه, ى -> ي, lower case, punctuation -> space); longest first where one holds another
_FRANCO_CLINIC = r"f(?:e|i)?l? ?3?(?:e|i)?y+ada?h?"           # "fel 3eyada", "fl 3yada", "fil 3iyada", "f el 3eyada"
_PHRASES: tuple[tuple[str, str], ...] = (
    (IN_PERSON, r"زياره للعياده|(?:كشف )?(?:في العياده|بالعياده)|حضوريا?"),
    (IN_PERSON, r"in person|(?:at|in) the clinic|face to face|clinic visit|visit the clinic"),
    (IN_PERSON, _FRANCO_CLINIC + r"|f el 3?(?:e|i)?y+ada?h?"),
    (ONLINE, r"اون ?لاين|عن بعد|مكالمه فيديو|فيديو كول|كشف فيديو|فيديو"),
    (ONLINE, r"on ?line|video (?:call|consultation|visit)|video|teleconsultation"),
)
_PHRASE = re.compile(r"(?<!\S)(?:" + "|".join(f"(?P<p{i}>{pattern})" for i, (_, pattern) in enumerate(_PHRASES)) + r")(?!\S)")

# "not", "instead of" and what may stand between it and the visit type ("مش عايز كشف أونلاين", "I don't want an online visit")
_BETWEEN = (r"(?:عايز|عايزه|عاوز|عاوزه|حابب|حابه|محتاج|محتاجه|ينفع|هينفع|نافع|يكون|يبقي|كشف|الكشف|استشاره|حجز|ميعاد|المره دي|خالص|ان|انه|"
            r"want|need|like|prefer|a|an|the|it|to|be|have|do|3a?y[ei]*z[ah]*|3a?w[ei]*z[ah]*|yeb2a|ykon|yekon)")
_REFUSED = re.compile(r"(?:^|(?<=\s))(?:و?مش|مو|و?بلاش|من غير|بدل ما|بدل|لا اريد|not|no|without|dont|don t|do not|didn t|instead of|rather than|"
                      r"m[eio]?sh|badal|bdal|balash|bala4)(?:\s" + _BETWEEN + r"){0,3}\s*$")
_CLAUSE_END = re.compile(r"[,،;؛.!?؟\n]+(?=\s|$)|\s-\s")
_STOP = "|"


def _clauses(message: str) -> str:
    """The normalized message with ``|`` where a clause ends."""
    return f" {_STOP} ".join(part for part in (normalize(p) for p in _CLAUSE_END.split(str(message or ""))) if part)


def _read(message: str) -> tuple[set[str], set[str], str]:
    """(the visit types asked for, the ones refused, the other words without the phrases and their refusals)."""
    text = _clauses(message)
    asked: set[str] = set()
    refused: set[str] = set()
    rest, position = [], 0
    for match in _PHRASE.finditer(text):
        mode = _PHRASES[int(match.lastgroup[1:])][0]
        before = text[position:match.start()]
        denied = _REFUSED.search(before)
        if denied:
            refused.add(mode)
            before = before[: denied.start()]
        else:
            asked.add(mode)
        rest.append(before)
        position = match.end()
    rest.append(text[position:])
    return asked, refused, " ".join(" ".join(rest).replace(_STOP, " ").split())


def stated_modes_and_rest(message: str) -> tuple[set[str], list[str]]:
    """(the visit types the patient asks for, the normalized words that are not part of a visit-type phrase or of its refusal).

    Used by the provider's deterministic reader to accept a message that is ONLY a change of visit type; the caller decides what the
    remaining words may be."""
    asked, _, rest = _read(message)
    return asked, rest.split()


def refused_modes(message: str) -> set[str]:
    """The visit types the message refuses and does not also ask for ("مش عايز أونلاين" -> {"online"})."""
    asked, refused, _ = _read(message)
    return refused - asked


def explicit_consultation_mode(message: str) -> str | None:
    """"in_person" or "online" when the message asks for exactly one of them, otherwise None (the patient is asked).

    Used only when the planner returned no mode: the planner's own value always wins, and nothing is ever assumed."""
    asked, _, _ = _read(message)
    return next(iter(asked)) if len(asked) == 1 else None


def without_visit_mode(message: str) -> str:
    """The normalized message without its visit-type phrases ("في العيادة" says HOW the visit happens, not which kind of place), so what is
    left can be read for the kind of place the patient names."""
    return " " + " ".join(_PHRASE.sub(" ", _clauses(message)).replace(_STOP, " ").split()) + " "


# p44: the day said in so many words ("بكرة في العيادة", "tomorrow, in person"), for a doctor search whose planner returned no day. Only
# the three relative days the date resolver knows; longest phrase first ("بعد بكرة" is not "بكرة"). A day right after a negation ("مش
# بكرة"), or two different days, decide nothing. The Franco forms (Component 1) are answered with the Arabic word the resolver reads.
_DAYS = (
    (r"بعد بكر[ها]|ba3d? b[ou]+kra+h?", "بعد بكرة"), (r"day after tomorrow", "day after tomorrow"),
    (r"بكر[ها]|b[ou]+kra+h?", "بكرة"), (r"tomorrow", "tomorrow"),
    (r"النهارده|انهارده|(?:e?l|i?n|en)?nn?aha?r ?da+h?|elnaharda+h?", "النهارده"), (r"today", "today"),
)
_NOT_THAT_DAY = re.compile(r"(?:^|(?<=\s))(?:مش|مو|بلاش|من غير|not|no|without|dont|don t|m[eio]?sh|balash)\s*$")


def explicit_day_text(message: str) -> str | None:
    """The day the message states ("بكرة", "بعد بكرة", "النهارده", "tomorrow", ...) as text the date resolver reads, else None.

    Used only when the planner returned no day and none is stored: the planner's own value always wins, nothing is ever assumed."""
    text = _clauses(message)
    found: set[str] = set()
    for pattern, said in _DAYS:
        phrase = re.compile(rf"(?<!\S)(?:{pattern})(?!\S)")
        for match in phrase.finditer(text):
            if _NOT_THAT_DAY.search(text[: match.start()]):
                return None
            found.add(said)
        text = phrase.sub(" ", text)
    return found.pop() if len(found) == 1 else None


def get_consultation_mode_question(criteria: Any, *, language: str = "ar") -> str | None:
    """The question "in the clinic or online?" of a doctor search that does not know it yet, else None. Never assumed silently."""
    if criteria.booking_type != "doctor" or criteria.consultation_mode is not None:
        return None
    if language == "ar":
        return "الكشف يكون في العيادة ولا استشارة أونلاين؟"
    return "Would you prefer an in-person or online consultation?"
