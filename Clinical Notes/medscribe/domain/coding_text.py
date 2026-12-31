"""Plain-text matching for coding suggestions. Pure functions: no model, no network, no clock, no data.

A diagnosis the doctor wrote is compared with the descriptions of a licensed code reference by the words they share, and by nothing else:

* ``normalise`` makes text comparable: Unicode compatibility form, lower case, Arabic marks (tashkeel) and the stretching letter removed, the
  alef variants unified, Arabic-Indic and other digits written as 0-9, everything that is not a letter or a digit turned into a space;
* ``tokenize`` splits it into words, drops a few filler words and folds an English plural to its singular (``infections`` and ``infection``
  are the same word; the same fold is applied to both sides, so the folded form never has to be a real word);
* ``match_strength`` says how much of the diagnosis a description covers.

This is a LEXICAL match, with one guard: a description whose numbers share none with the diagnosis's numbers ("type 1" against "type 2") is not
a match. It does not understand negation ("no diabetes"), laterality, severity or a qualifier ("with" or "without"
complications): two descriptions that differ only in such a word can match equally well. The strength it reports is therefore never a clinical
confidence and is not shown as one: it says how many of the diagnosis's words a code description contains, and a clinician chooses.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum

_TASHKEEL = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭ]")
_TATWEEL = "ـ"
_ALEF_VARIANTS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا"})

STOPWORDS = frozenset({
    "a", "an", "the", "of", "in", "on", "to", "for", "and", "or", "is", "are",
    "في", "من", "على", "الى", "عن",  # fi, min, ala, ila, an
})

MAX_QUERY_TOKENS = 12  # a diagnosis has few words; a longer text is cut here (the clinician still sees the whole text)
PARTIAL_COVERAGE = 0.5  # a description is a partial match when it holds at least this share of the diagnosis's words

_ASCII_WORD = re.compile(r"^[a-z]+$")


def normalise(text: str) -> str:
    """Comparable text: see the module description. Never raises; an empty or non-text input gives ''."""

    if not isinstance(text, str):
        return ""

    text = unicodedata.normalize("NFKC", text).lower().replace(_TATWEEL, "")
    text = _TASHKEEL.sub("", text).translate(_ALEF_VARIANTS)
    out = []

    for ch in text:
        if ch.isalnum():
            out.append(str(unicodedata.digit(ch)) if unicodedata.category(ch) == "Nd" else ch)
        else:
            out.append(" ")

    return " ".join("".join(out).split())


def fold(word: str) -> str:
    """An English plural folded to its singular: ``infections`` -> ``infection``, ``allergies`` -> ``allergy``. Anything else is unchanged.
    Words that merely end in s (``diabetes``, ``mellitus``, ``asthma``) fold to something that is not a word; that is harmless, because both
    sides are folded the same way."""

    if not _ASCII_WORD.match(word) or len(word) <= 3:
        return word

    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"

    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]

    return word


@dataclass(frozen=True)
class Token:
    word: str    # the normalised word, as it is shown (``infections``)
    folded: str  # the form used for comparing (``infection``)


def tokenize(text: str) -> list[Token]:
    """The words of ``text`` in order, without filler words and without repeats (the first of a repeated word is kept)."""

    seen: set[str] = set()
    out: list[Token] = []

    for word in normalise(text).split():
        if word in STOPWORDS:
            continue

        folded = fold(word)

        if folded in seen:
            continue

        seen.add(folded)
        out.append(Token(word, folded))

    return out


def folded_words(text: str) -> frozenset[str]:
    return frozenset(t.folded for t in tokenize(text))


def search_text(*descriptions: str | None) -> str:
    """What the reference store keeps next to a description so that a candidate search can find it: the folded words of every description,
    space separated, with a space at both ends (so ``LIKE '% word %'`` matches whole words only)."""

    words: list[str] = []

    for d in descriptions:
        if d:
            words.extend(t.folded for t in tokenize(d))

    return " " + " ".join(dict.fromkeys(words)) + " " if words else ""


class Strength(str, Enum):
    EXACT = "exact"      # the description has exactly the diagnosis's words
    STRONG = "strong"    # the description has all of them (and more)
    PARTIAL = "partial"  # the description has at least half of them


_RANK = {Strength.EXACT: 0, Strength.STRONG: 1, Strength.PARTIAL: 2}


@dataclass(frozen=True)
class Match:
    strength: Strength
    matched: tuple[str, ...]  # the diagnosis's words that the description contains, in the order they were written
    coverage: float           # the share of the diagnosis's words that the description contains (1.0 = all of them)
    precision: float          # the share of the description's words that are the diagnosis's (1.0 = nothing else in it)

    @property
    def sort_key(self) -> tuple[int, float, float]:
        return (_RANK[self.strength], -self.coverage, -self.precision)


def match_strength(query: list[Token], description: str | None) -> Match | None:
    """How well ``description`` covers the diagnosis ``query``, or None when it covers too little (or either is empty)."""

    if not query or not description:
        return None

    d = folded_words(description)

    if not d:
        return None

    q = {t.folded for t in query}
    common = q & d

    if not common:
        return None

    # "type 1" against "type 2": when both sides carry numbers and have none in common, the words around them cannot make it a match
    q_numbers, d_numbers = {w for w in q if w.isdigit()}, {w for w in d if w.isdigit()}

    if q_numbers and d_numbers and not (q_numbers & d_numbers):
        return None

    matched = tuple(t.word for t in query if t.folded in common)
    coverage = len(common) / len(q)
    precision = len(common) / len(d)

    if q == d:
        return Match(Strength.EXACT, matched, coverage, precision)

    if q <= d:
        return Match(Strength.STRONG, matched, coverage, precision)

    if coverage >= PARTIAL_COVERAGE:
        return Match(Strength.PARTIAL, matched, coverage, precision)

    return None


def best_match(query: list[Token], *descriptions: str | None) -> Match | None:
    """The best match over the descriptions of one code (for example its English and its Arabic one)."""

    found = [m for m in (match_strength(query, d) for d in descriptions) if m is not None]

    return min(found, key=lambda m: m.sort_key) if found else None
