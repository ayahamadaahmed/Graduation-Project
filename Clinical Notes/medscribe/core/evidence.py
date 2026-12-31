"""Evidence-matching primitives for Clinical Notes.

Pure functions: no I/O, no logging, no Pydantic and no dependency on the rest
of MedMind. Everything here compares *text* with *text*; deciding what to do
about a mismatch (reject, downgrade, flag) belongs to the caller.

What this module is for
-----------------------
The extractor asks an LLM for statements plus a quote copied from the
transcript. A plain ``quote in segment_text`` test breaks on harmless
differences (Arabic-Indic digits, diacritics, tatweel, case, trailing
punctuation) and says nothing about meaning. This module provides:

* ``locate_quote``    - find a quote in a segment, tolerant to those
                        differences, returning the *exact* original substring.
* ``compare_numbers`` - check numbers, their order (120/80 vs 80/120) and
                        units (mg vs mcg, days vs weeks) against evidence.
* ``negation_conflict`` - cheap guard against a statement that flips polarity.
* ``contains_term`` / ``dominant_script`` - drug-name checks.

Normalization is used only for *matching*. The transcript itself is never
modified, and returned quotes are always substrings of the original text.

Limits (stated, not hidden)
---------------------------
* Number words cover English and Arabic (MSA and common Egyptian forms) up to
  the thousands. Anything not in the lexicon (fractions such as "half",
  ordinals) is ignored, so a claim built on it fails *safe* (unsupported).
* Negation detection is a lexical heuristic. It reduces silent polarity
  errors; it does not understand meaning.
* "One" is implied only for an Arabic singular time noun after بعد، من، لمدة،
  خلال، قبل (and English "after/for/within a ..."). Other ways of saying "one"
  are not recognised, and the claim is then reported as unsupported.
"""

from __future__ import annotations

import re
import unicodedata

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Iterable, Sequence

__all__ = [
    "NumberFacts",
    "NumberIssue",
    "QuoteMatch",
    "Script",
    "compare_numbers",
    "contains_term",
    "dominant_script",
    "extract_number_facts",
    "locate_quote",
    "negation_conflict",
    "normalize_text",
    "normalize_with_map",
]


# ---------------------------------------------------------------------------
# Normalization (match-only) with an index map back to the original text
# ---------------------------------------------------------------------------

_CHAR_MAP = {
    "\N{ARABIC COMMA}": ",",
    "\N{ARABIC SEMICOLON}": ";",
    "\N{ARABIC QUESTION MARK}": "?",
    "\N{ARABIC PERCENT SIGN}": "%",
    "\N{ARABIC DECIMAL SEPARATOR}": ".",
    "\N{ARABIC THOUSANDS SEPARATOR}": ",",
    "\N{ARABIC LETTER ALEF MAKSURA}": "\N{ARABIC LETTER YEH}",
    "\N{ARABIC LETTER ALEF WASLA}": "\N{ARABIC LETTER ALEF}",  # no NFKD form
    "\N{ARABIC TATWEEL}": "",
    "\N{LEFT SINGLE QUOTATION MARK}": "'",
    "\N{RIGHT SINGLE QUOTATION MARK}": "'",
    "\N{SINGLE HIGH-REVERSED-9 QUOTATION MARK}": "'",
    "\N{LEFT DOUBLE QUOTATION MARK}": '"',
    "\N{RIGHT DOUBLE QUOTATION MARK}": '"',
    "\N{EN DASH}": "-",
    "\N{EM DASH}": "-",
    "\N{MINUS SIGN}": "-",
    "\N{FRACTION SLASH}": "/",
    "\N{DIVISION SLASH}": "/",
}


def _normalize_char(ch: str) -> list[str]:
    """Normalized pieces for one original character (may be empty)."""

    pieces: list[str] = []

    # NFKD turns Arabic hamza forms into base letter + mark, strips Latin
    # accents the same way, and maps compatibility forms (full-width digits).
    for part in unicodedata.normalize("NFKD", ch):

        mapped = _CHAR_MAP.get(part)

        if mapped is not None:
            part = mapped

        if not part:
            continue

        category = unicodedata.category(part)

        # Marks (diacritics) and format characters (RTL marks, zero-width).
        if category[0] == "M" or category == "Cf":
            continue

        if part.isspace():
            pieces.append(" ")
            continue

        if category == "Cc":
            continue

        if category == "Nd":
            digit = unicodedata.digit(part, None)

            if digit is not None:
                pieces.append(str(digit))
                continue

        pieces.extend(part.casefold())

    return pieces


def normalize_with_map(text: str) -> tuple[str, tuple[int, ...]]:
    """Normalize ``text`` for matching.

    Returns ``(normalized, index_map)`` where ``index_map[k]`` is the index in
    the *original* text of the character that produced ``normalized[k]``.
    """

    chars: list[str] = []
    index: list[int] = []

    for position, ch in enumerate(text):
        for piece in _normalize_char(ch):

            if piece == " ":
                if chars and chars[-1] != " ":
                    chars.append(" ")
                    index.append(position)
                continue

            chars.append(piece)
            index.append(position)

    if chars and chars[-1] == " ":
        chars.pop()
        index.pop()

    return "".join(chars), tuple(index)


def normalize_text(text: str) -> str:
    return normalize_with_map(text)[0]


# ---------------------------------------------------------------------------
# Quote location
# ---------------------------------------------------------------------------

_EDGE_PUNCTUATION = " .,;:!?\N{HORIZONTAL ELLIPSIS}\"'()[]{}<>-/\\"


@dataclass(frozen=True)
class QuoteMatch:
    """Where a quote was found. ``text`` is a substring of the original."""

    start: int
    end: int
    text: str
    exact: bool  # True when it matched without any normalization


def locate_quote(quote: str, segment_text: str) -> QuoteMatch | None:
    """Find ``quote`` in ``segment_text``.

    Tries an exact match first, then a normalized match (digits, diacritics,
    tatweel, case, whitespace, quote marks) that also tolerates punctuation at
    the edges of the quote. Returns the exact original substring or ``None``.
    """

    cleaned = quote.strip()

    if not cleaned:
        return None

    position = segment_text.find(cleaned)

    if position >= 0:
        return QuoteMatch(
            start=position,
            end=position + len(cleaned),
            text=cleaned,
            exact=True,
        )

    normalized_quote = normalize_text(cleaned)
    normalized_segment, index = normalize_with_map(segment_text)

    candidates = [normalized_quote]
    stripped = normalized_quote.strip(_EDGE_PUNCTUATION)

    if stripped and stripped != normalized_quote:
        candidates.append(stripped)

    for candidate in candidates:

        if not candidate:
            continue

        found = normalized_segment.find(candidate)

        if found < 0:
            continue

        start = index[found]
        end = index[found + len(candidate) - 1] + 1

        # Keep diacritics that trail the last matched letter.
        while end < len(segment_text) and not _normalize_char(
            segment_text[end]
        ):
            end += 1

        return QuoteMatch(
            start=start,
            end=end,
            text=segment_text[start:end],
            exact=False,
        )

    return None


# ---------------------------------------------------------------------------
# Number words (English + Arabic MSA / Egyptian)
# ---------------------------------------------------------------------------


def _lexicon(entries: dict[str, int]) -> dict[str, Decimal]:
    return {normalize_text(word): Decimal(value) for word, value in entries.items()}


_SMALL = _lexicon(
    {
        # English
        "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
        "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
        "nineteen": 19,
        # Arabic: MSA and Egyptian spellings
        "صفر": 0,
        "واحد": 1, "واحدة": 1,
        "اتنين": 2, "اثنين": 2, "اثنان": 2, "اثنتين": 2, "تنين": 2,
        "تلاتة": 3, "ثلاثة": 3, "تلات": 3, "ثلاث": 3,
        "اربعة": 4, "أربعة": 4, "اربع": 4, "أربع": 4,
        "خمسة": 5, "خمس": 5,
        "ستة": 6, "ست": 6,
        "سبعة": 7, "سبع": 7,
        "تمانية": 8, "ثمانية": 8, "تمن": 8, "ثمان": 8, "ثماني": 8,
        "تسعة": 9, "تسع": 9,
        "عشرة": 10, "عشر": 10,
        "احداشر": 11, "اتناشر": 12, "تلتاشر": 13, "تلاتاشر": 13,
        "اربعتاشر": 14, "خمستاشر": 15, "ستاشر": 16, "سبعتاشر": 17,
        "تمنتاشر": 18, "تسعتاشر": 19,
    }
)

_TENS = _lexicon(
    {
        "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
        "seventy": 70, "eighty": 80, "ninety": 90,
        "عشرين": 20, "عشرون": 20,
        "ثلاثين": 30, "تلاتين": 30, "ثلاثون": 30,
        "اربعين": 40, "أربعين": 40, "اربعون": 40,
        "خمسين": 50, "خمسون": 50,
        "ستين": 60, "ستون": 60,
        "سبعين": 70, "سبعون": 70,
        "ثمانين": 80, "تمانين": 80, "ثمانون": 80,
        "تسعين": 90, "تسعون": 90,
    }
)

# Fused Arabic hundreds ("خمسمية" = 500) and the bare word for 100.
_FUSED_HUNDREDS = _lexicon(
    {
        "مية": 100, "ميه": 100, "مائة": 100, "مئة": 100,
        "ميتين": 200, "مئتين": 200, "مائتين": 200, "مئتان": 200,
        "ثلاثمائة": 300, "ثلاثمية": 300, "تلتمية": 300, "تلتميه": 300,
        "تلاتمية": 300,
        "اربعمائة": 400, "اربعمية": 400, "أربعمائة": 400,
        "خمسمائة": 500, "خمسمية": 500, "خمسميه": 500,
        "ستمائة": 600, "ستمية": 600,
        "سبعمائة": 700, "سبعمية": 700,
        "ثمانمائة": 800, "تمنمية": 800, "تمنميه": 800,
        "تسعمائة": 900, "تسعمية": 900,
    }
)

_HUNDRED_WORDS = frozenset(
    {normalize_text(w) for w in ("hundred", "مية", "ميه", "مائة", "مئة")}
)
_THOUSAND_WORDS = frozenset(
    {normalize_text(w) for w in ("thousand", "الاف", "آلاف")}
)
_THOUSAND_SINGLE = _lexicon({"الف": 1000, "ألف": 1000, "الفين": 2000})

# "one" is also a pronoun / article-like word. It counts as a number only
# when a unit follows ("one day", "واحد مل").
_AMBIGUOUS_ONE = frozenset(
    {normalize_text(w) for w in ("one", "واحد", "واحدة")}
)

# Teen constructions: "خمسة عشر" = 15, "احد عشر" = 11, "اثنا عشر" = 12.
_TEEN_PREFIX = _lexicon({"احد": 1, "إحدى": 1, "اثنا": 2, "اثني": 2})
_TEEN_JOINERS = frozenset({normalize_text("عشر"), normalize_text("عشرة")})
_CONNECTORS = frozenset({"and", "\N{ARABIC LETTER WAW}"})

# Dual forms carry both a value and (sometimes) a unit.
_DUALS: dict[str, tuple[Decimal, str | None]] = {
    normalize_text("twice"): (Decimal(2), None),
    normalize_text("مرتين"): (Decimal(2), None),
    normalize_text("يومين"): (Decimal(2), "day"),
    normalize_text("اسبوعين"): (Decimal(2), "week"),
    normalize_text("أسبوعين"): (Decimal(2), "week"),
    normalize_text("شهرين"): (Decimal(2), "month"),
    normalize_text("ساعتين"): (Decimal(2), "hour"),
    normalize_text("سنتين"): (Decimal(2), "year"),
}

_WAW = "\N{ARABIC LETTER WAW}"
_MEEM = "\N{ARABIC LETTER MEEM}"
_SHEEN = "\N{ARABIC LETTER SHEEN}"

_NUMBER_WORDS = (
    set(_SMALL)
    | set(_TENS)
    | set(_FUSED_HUNDREDS)
    | set(_THOUSAND_SINGLE)
    | set(_HUNDRED_WORDS)
    | set(_THOUSAND_WORDS)
    | set(_TEEN_PREFIX)
)


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------


def _units(groups: dict[str, Iterable[str]]) -> dict[str, str]:
    table: dict[str, str] = {}

    for canonical, aliases in groups.items():
        for alias in aliases:
            table[normalize_text(alias)] = canonical

    return table


_UNITS = _units(
    {
        "mg": ("mg", "mgs", "milligram", "milligrams", "مجم", "ملجم",
               "ملغ", "ملغم", "مليجرام", "ميليجرام", "ملجرام"),
        "g": ("g", "gm", "gram", "grams", "جم", "جرام", "غرام"),
        "kg": ("kg", "kgs", "kilogram", "kilograms", "كجم", "كيلو",
               "كيلوجرام", "كغ"),
        "mcg": ("mcg", "ug", "\N{GREEK SMALL LETTER MU}g", "microgram", "micrograms",
                "ميكروجرام"),
        "ml": ("ml", "milliliter", "milliliters", "millilitre",
               "millilitres", "cc", "مل", "ملل"),
        "l": ("l", "liter", "liters", "litre", "litres", "لتر"),
        "unit": ("unit", "units", "iu", "وحدة", "وحدات", "وحده"),
        "%": ("percent", "بالمية"),
        "mmhg": ("mmhg",),
        "bpm": ("bpm",),
        "celsius": ("celsius",),
        "fahrenheit": ("fahrenheit",),
        "cm": ("cm", "centimeter", "centimeters", "سم"),
        "mm": ("mm", "millimeter", "millimeters", "مم", "ملم"),
        "day": ("day", "days", "يوم", "ايام", "أيام"),
        "week": ("week", "weeks", "اسبوع", "أسبوع", "اسابيع", "أسابيع"),
        "month": ("month", "months", "شهر", "شهور", "اشهر", "أشهر"),
        "year": ("year", "years", "سنة", "سنه", "سنين", "سنوات", "عام",
                 "اعوام"),
        "hour": ("hour", "hours", "hr", "hrs", "ساعة", "ساعه", "ساعات"),
        "minute": ("minute", "minutes", "min", "mins", "دقيقة", "دقايق",
                   "دقائق"),
    }
)


_IMPLIED_UNITS = frozenset(
    {"mmhg", "bpm", "celsius", "fahrenheit", "%", "kg", "cm"}
)

_SINGULAR_TIME_NOUNS = {
    normalize_text(word): unit
    for word, unit in (
        ("يوم", "day"), ("اسبوع", "week"), ("أسبوع", "week"), ("شهر", "month"),
        ("سنة", "year"), ("سنه", "year"), ("ساعة", "hour"), ("ساعه", "hour"),
        ("دقيقة", "minute"),
        ("day", "day"), ("week", "week"), ("month", "month"),
        ("year", "year"), ("hour", "hour"), ("minute", "minute"),
    )
}

_ONE_TRIGGERS_ARABIC = frozenset(
    normalize_text(word) for word in ("بعد", "من", "لمدة", "لمده", "خلال", "قبل")
)
_ONE_TRIGGERS_ENGLISH = frozenset({"after", "for", "within"})
_ENGLISH_ARTICLES = frozenset({"a", "an"})


# ---------------------------------------------------------------------------
# Number facts
# ---------------------------------------------------------------------------

_TOKEN = re.compile(
    r"[^\W\d_]+\d[^\W_]*"               # SpO2 / B12 / T2DM: an identifier
    r"|\d{1,3}(?:,\d{3})+(?:\.\d+)?"   # 1,250  /  1,250.5
    r"|\d+(?:[.,]\d+)?"               # 500    /  37.5  /  37,5
    r"|[^\W\d_]+"                     # words (any script)
    r"|[/%\N{DEGREE SIGN}]"                    # symbols that matter
)
_THOUSANDS = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def _to_decimal(token: str) -> Decimal:
    if _THOUSANDS.fullmatch(token):
        return Decimal(token.replace(",", ""))

    return Decimal(token.replace(",", "."))


def _split_waw(tokens: list[str]) -> list[str]:
    """Split Arabic waw-prefixed numerals: "وعشرين" -> "و", "عشرين"."""

    out: list[str] = []

    for token in tokens:
        if (
            len(token) > 2
            and token[0] == _WAW
            and token not in _NUMBER_WORDS   # "واحد" is a word, not waw + "احد"
            and token[1:] in _NUMBER_WORDS
        ):
            out.extend((_WAW, token[1:]))
        else:
            out.append(token)

    return out


def _read_below_100(
    tokens: list[str], i: int
) -> tuple[Decimal, int] | None:

    n = len(tokens)
    word = tokens[i]

    if word in _TENS:
        value = _TENS[word]
        j = i + 1

        # English compound: "twenty five".
        if (
            j < n
            and tokens[j] in _SMALL
            and Decimal(1) <= _SMALL[tokens[j]] <= Decimal(9)
            and tokens[j] not in _TEEN_JOINERS
        ):
            value += _SMALL[tokens[j]]
            j += 1

        return value, j

    # "احد عشر" / "اثنا عشر" and "خمسة عشر".
    prefix = _TEEN_PREFIX.get(word)

    if prefix is None and word in _SMALL:
        small = _SMALL[word]

        if Decimal(3) <= small <= Decimal(9):
            prefix = small

    if (
        prefix is not None
        and i + 1 < n
        and tokens[i + 1] in _TEEN_JOINERS
    ):
        return Decimal(10) + prefix, i + 2

    if word in _SMALL:
        value = _SMALL[word]
        j = i + 1

        if word in _AMBIGUOUS_ONE and not (
            j < n and tokens[j] in _UNITS
        ):
            return None

        # Arabic compound: "خمسة وعشرين" = 25.
        if (
            Decimal(1) <= value <= Decimal(9)
            and j + 1 < n
            and tokens[j] == _WAW
            and tokens[j + 1] in _TENS
        ):
            return value + _TENS[tokens[j + 1]], j + 2

        return value, j

    return None


def _read_remainder(tokens: list[str], j: int) -> tuple[Decimal, int]:
    """Optional "and 50" after a hundred."""

    n = len(tokens)
    k = j

    if k < n and tokens[k] in _CONNECTORS:
        k += 1

    if k < n:
        rest = _read_below_100(tokens, k)

        if rest is not None:
            return rest

    return Decimal(0), j


def _read_word_number(
    tokens: list[str], i: int
) -> tuple[Decimal, int] | None:

    n = len(tokens)
    word = tokens[i]

    if word in _FUSED_HUNDREDS:
        extra, j = _read_remainder(tokens, i + 1)
        return _FUSED_HUNDREDS[word] + extra, j

    if word in _THOUSAND_SINGLE:
        return _THOUSAND_SINGLE[word], i + 1

    if word in _HUNDRED_WORDS:
        extra, j = _read_remainder(tokens, i + 1)
        return Decimal(100) + extra, j

    below = _read_below_100(tokens, i)

    if below is None:
        return None

    value, j = below

    if j < n and Decimal(1) <= value <= Decimal(9):

        if tokens[j] in _HUNDRED_WORDS:
            extra, k = _read_remainder(tokens, j + 1)
            return value * 100 + extra, k

        if tokens[j] in _THOUSAND_WORDS:
            return value * 1000, j + 1

    return value, j


@dataclass(frozen=True)
class NumberFacts:
    """Numbers found in a text, in order of appearance."""

    values: tuple[Decimal, ...]
    ratios: tuple[tuple[Decimal, Decimal], ...]   # 120/80, "140 over 90"
    measures: tuple[tuple[Decimal, str], ...]     # (500, "mg"), (3, "day")
    implied: tuple[tuple[Decimal, str], ...] = ()


_RATIO_WORDS = frozenset({"over", normalize_text("على")})



def _without_waw(token: str) -> str:
    """Drop one fused leading Arabic "and": "وبعد" -> "بعد"."""

    return token[1:] if len(token) > 1 and token[0] == _WAW else token


def _says_one(tokens: list[str], i: int) -> bool:
    """Is the singular time noun at ``tokens[i]`` the number one?

    "بعد أسبوع", "لمدة شهر", "من يوم", "after a week". Not "كل أسبوع" (every
    week), not a plural, and not a noun with nothing before it.
    """

    unit = tokens[i]

    if unit not in _SINGULAR_TIME_NOUNS or i < 1:
        return False

    before = tokens[i - 1]

    if _without_waw(before) in _ONE_TRIGGERS_ARABIC:
        return True

    return (
        i >= 2
        and before in _ENGLISH_ARTICLES
        and tokens[i - 2] in _ONE_TRIGGERS_ENGLISH
    )

def extract_number_facts(text: str) -> NumberFacts:
    """Digits and number words -> values, ratios and number+unit pairs."""

    tokens = _split_waw(_TOKEN.findall(normalize_text(text)))

    # items: ("n", Decimal) | ("u", unit) | ("/",) | ("w",)
    items: list[tuple] = []
    implied: list[tuple[Decimal, str]] = []
    i = 0
    n = len(tokens)

    while i < n:
        token = tokens[i]

        if token[0].isdigit():
            items.append(("n", _to_decimal(token)))
            i += 1
            continue

        if token == "/" or token in _RATIO_WORDS:
            items.append(("/",))
            i += 1
            continue

        if token == "%":
            items.append(("u", "%"))
            i += 1
            continue

        if token == "\N{DEGREE SIGN}":
            if i + 1 < n and tokens[i + 1] in ("c", "f"):
                items.append(
                    ("u", "celsius" if tokens[i + 1] == "c" else "fahrenheit")
                )
                i += 2
            else:
                i += 1
            continue

        dual = _DUALS.get(token)

        if dual is not None:
            items.append(("n", dual[0]))

            if dual[1] is not None:
                items.append(("u", dual[1]))

            i += 1
            continue

        read = _read_word_number(tokens, i)

        if read is not None:
            items.append(("n", read[0]))
            i = read[1]
            continue

        if token in _UNITS:
            items.append(("u", _UNITS[token]))

            if _says_one(tokens, i):
                implied.append((Decimal(1), _SINGULAR_TIME_NOUNS[token]))
        else:
            items.append(("w",))

        i += 1

    values: list[Decimal] = []
    ratios: list[tuple[Decimal, Decimal]] = []
    measures: list[tuple[Decimal, str]] = []

    for k, item in enumerate(items):

        if item[0] != "n":
            continue

        values.append(item[1])

        if (
            k + 2 < len(items)
            and items[k + 1][0] == "/"
            and items[k + 2][0] == "n"
        ):
            ratios.append((item[1], items[k + 2][1]))

        if k + 1 < len(items) and items[k + 1][0] == "u":
            unit = items[k + 1][1]
            measures.append((item[1], unit))

            # "140/90 mmHg": the unit belongs to both numbers.
            if (
                k >= 2
                and items[k - 1][0] == "/"
                and items[k - 2][0] == "n"
            ):
                measures.append((items[k - 2][1], unit))

    return NumberFacts(
        values=tuple(values),
        ratios=tuple(ratios),
        measures=tuple(measures),
        implied=tuple(implied),
    )
    


class NumberIssue(str, Enum):
    UNSUPPORTED_NUMBER = "unsupported_number"
    ORDER_MISMATCH = "order_mismatch"
    UNIT_MISMATCH = "unit_mismatch"
    UNIT_NOT_IN_EVIDENCE = "unit_not_in_evidence"


def _appears_in_order(
    values: Sequence[Decimal], first: Decimal, second: Decimal
) -> bool:
    seen_first = False

    for value in values:
        if value == first:
            seen_first = True
        elif value == second and seen_first:
            return True

    return False


def compare_numbers(
    claim_texts: Sequence[str],
    evidence_texts: Sequence[str],
) -> frozenset[NumberIssue]:
    """Do the numbers in a claim agree with the evidence?

    ``claim_texts`` is the statement text plus any structured fields (dose,
    frequency, vital value). ``evidence_texts`` are the cited segments.

    * ``UNSUPPORTED_NUMBER``    a claim number does not occur in the evidence
    * ``ORDER_MISMATCH``        a claim ratio (80/120) is reversed in evidence
    * ``UNIT_MISMATCH``         same number, different unit (500 mg vs 500 mcg)
    * ``UNIT_NOT_IN_EVIDENCE``  the claim adds a dose/duration unit the
                                evidence never gives (units clinicians leave
                                unsaid, such as mmHg, are exempt)

    Numbers in the evidence that the claim omits are *not* reported: a claim
    may legitimately be shorter than its evidence.
    """

    claim = [extract_number_facts(text) for text in claim_texts]
    evidence = [extract_number_facts(text) for text in evidence_texts]

    evidence_values = [v for facts in evidence for v in facts.values]
    evidence_set = set(evidence_values)
    evidence_ratios = {r for facts in evidence for r in facts.ratios}
    evidence_implied = {pair for facts in evidence for pair in facts.implied}
    evidence_measures = [m for facts in evidence for m in facts.measures] + sorted(evidence_implied)

    issues: set[NumberIssue] = set()

    for facts in claim:

        # Each "(1, week)" the claim states can be excused once by an evidence
        # that said "one week" without the number. A bare 1 never is.
        excuses = [m for m in facts.measures if m in evidence_implied]

        for value in facts.values:
            if value not in evidence_set:
                excused = next((m for m in excuses if m[0] == value), None)

                if excused is not None:
                    excuses.remove(excused)
                    continue

                issues.add(NumberIssue.UNSUPPORTED_NUMBER)

        for first, second in facts.ratios:

            if first not in evidence_set or second not in evidence_set:
                continue  # already reported as unsupported

            if (first, second) in evidence_ratios:
                continue

            # Evidence may say "140 and 90" without a ratio marker, in
            # which case order in the sentence is the best available signal.
            if any(
                _appears_in_order(facts_e.values, first, second)
                for facts_e in evidence
            ):
                continue

            issues.add(NumberIssue.ORDER_MISMATCH)

        for value, unit in facts.measures:

            if value not in evidence_set:
                continue

            units_for_value = {
                u for v, u in evidence_measures if v == value
            }

            if unit in units_for_value:
                continue

            if units_for_value:
                issues.add(NumberIssue.UNIT_MISMATCH)
            elif unit not in _IMPLIED_UNITS:
                issues.add(NumberIssue.UNIT_NOT_IN_EVIDENCE)

    return frozenset(issues)


# ---------------------------------------------------------------------------
# Negation (heuristic)
# ---------------------------------------------------------------------------

_NEGATION_WORDS = frozenset(
    {
        "no", "not", "never", "without", "deny", "denies", "denied",
        "denying", "none", "neither", "nor", "nothing", "nobody",
        "cannot", "absent", "negative", "cant", "dont", "doesnt", "didnt",
        "isnt", "arent", "wasnt", "werent", "wont", "havent", "hasnt",
        "hadnt",
    }
    | {
        normalize_text(w)
        for w in (
            # MSA and general
            "لا", "لم", "لن", "ليس", "ليست", "ولا", "بدون", "عدم", "غير",
        
            "ينفي", "تنفي", "نفى", "نفت", "غياب", "بلا",
            # Egyptian
            "مفيش", "مافيش", "مش",
        
            "ما", "مو", "موب", "ماعندي", "ماعندك", "ماعنده", "ماعندها",
            "ماعندنا", "مافي", "مافيه", "ماني", "مابي",
        )
    }
)

_NEGATION_TOKEN = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)*")
_CLAUSE_SPLIT = re.compile(
    r"[,.;:!?\n]+"
    r"|(?<!\w)(?:but|however|although|لكن|ولكن|بس)(?!\w)"
)

_MA = normalize_text("ما")

_NOT_NEGATION_AFTER_WAW = frozenset({normalize_text("غير")})
_MA_AFTER = frozenset(
    normalize_text(word)
    for word in ("قبل", "بعد", "زي", "مثل", "حسب", "لحد", "لين", "كل")
)


def _is_negation_word(token: str) -> bool:
    if token in _NEGATION_WORDS or token.endswith("n't"):
        return True

   
    return len(token) >= 4 and token[0] == _MEEM and token[-1] == _SHEEN


# Inability: "مش عارف أنام" / "مش قادر آخد نفسي" (I CAN'T sleep / breathe) is a complaint, not the absence of one. A cue counts as an
# inability ONLY when the ability word ("عارف", "قادر", "can't", "مقدرش", ...) is followed at once by a bodily function from a closed list
# (sleep, breathe, swallow, walk, eat, move, climb, talk, stand). "مش عارف إذا كان ..." (I don't know if ...), "I can't remember", "مقدرش
# أقول" are NOT inabilities: they stay ordinary negations. has_negation is unchanged; the excuse is used only by negation_conflict.
_ABILITY_WORDS = frozenset(
    normalize_text(word)
    for word in (
        # Egyptian
        "عارف", "عارفة", "عارفه", "عارفين", "قادر", "قادرة", "قادره", "قادرين", "بقدر", "بعرف",
        # MSA and general
        "أقدر", "يقدر", "تقدر", "نقدر", "أستطيع", "يستطيع", "تستطيع", "نستطيع", "أستطع", "يستطع", "تستطع",
        # English after "not": "not able to"
        "able",
    )
)
_ABILITY_STEMS = tuple(normalize_text(stem) for stem in ("قدر", "عرف"))      # fused Egyptian forms: مقدرش، ماقدرش، مبقدرش، مبعرفش
_INABILITY_WORDS = frozenset({"can't", "cant", "cannot", "couldn't", "couldnt"})
_FUNCTION_WORDS = frozenset(
    normalize_text(word)
    for word in (
        # sleep
        "أنام", "انام", "ينام", "تنام", "نام", "النوم", "نوم", "sleep", "sleeping",
        # breathe ("آخد نفسي": take my breath)
        "أتنفس", "اتنفس", "يتنفس", "تتنفس", "التنفس", "تنفس", "آخد", "اخد", "ياخد", "تاخد", "آخذ", "breathe", "breathing", "breath", "catch",
        # swallow, eat
        "أبلع", "ابلع", "يبلع", "تبلع", "البلع", "بلع", "آكل", "اكل", "ياكل", "تاكل", "swallow", "swallowing", "eat", "eating",
        # walk, move, climb, stand
        "أمشي", "امشي", "يمشي", "تمشي", "المشي", "أتحرك", "اتحرك", "يتحرك", "الحركة", "أطلع", "اطلع", "يطلع", "أقف", "اقف", "يقف",
        "walk", "walking", "move", "moving", "climb", "climbing", "stand", "standing",
        # talk
        "أتكلم", "اتكلم", "يتكلم", "الكلام", "talk", "talking", "speak", "speaking",
    )
)
_TO = frozenset({"to"})


def _function_follows(tokens: list[str], j: int) -> bool:
    """A bodily function at ``tokens[j]`` ("to" may come first: "not able to breathe")."""

    if j < len(tokens) and tokens[j] in _TO:
        j += 1

    return j < len(tokens) and _without_waw(tokens[j]) in _FUNCTION_WORDS


def _fused_inability(token: str) -> bool:
    if not (len(token) >= 4 and token[0] == _MEEM and token[-1] == _SHEEN):
        return False

    inner = token[1:-1]

    return any(stem in inner for stem in _ABILITY_STEMS)


def _negation_cues(text: str) -> list[bool]:
    """Every negation cue of ``text``, in order: True for an inability ("مش عارف أنام", "مقدرش أتنفس", "can't sleep"), False for any other."""

    tokens = _NEGATION_TOKEN.findall(normalize_text(text))
    cues: list[bool] = []
    previous = ""

    for i, token in enumerate(tokens):
        before, previous = previous, token

        if token == _MA and _without_waw(before) in _MA_AFTER:
            continue

        # A quote often starts mid-sentence on the fused "and": ومش، وماعنديش.
        bare = _without_waw(token)
        word = token if _is_negation_word(token) else bare if bare != token and bare not in _NOT_NEGATION_AFTER_WAW and _is_negation_word(bare) else None

        if word is None:
            continue

        if word in _INABILITY_WORDS or _fused_inability(word):
            inability = _function_follows(tokens, i + 1)                               # "can't sleep", "مقدرش أنام"
        else:
            following = _without_waw(tokens[i + 1]) if i + 1 < len(tokens) else ""
            inability = following in _ABILITY_WORDS and _function_follows(tokens, i + 2)  # "مش قادر آخد نفسي", "not able to breathe"

        cues.append(inability)

    return cues


def _has_negation(text: str) -> bool:
    return bool(_negation_cues(text))


# Words with which a claim states a difficulty or an inability ("difficulty sleeping", "ضيق نفس", "صعوبة في التنفس"): only such a claim is
# supported by an inability cue. A claim that states the opposite ("sleeps well") is still a conflict.
_DIFFICULTY_WORDS = frozenset(
    normalize_text(word)
    for word in (
        "صعوبة", "صعوبه", "صعب", "يصعب", "ضيق", "أرق", "اختناق", "مخنوق", "تعذر", "يتعذر", "عجز",
        "difficulty", "difficulties", "difficult", "trouble", "troubled", "unable", "inability", "shortness", "breathless",
        "breathlessness", "dyspnea", "dyspnoea", "insomnia", "struggles", "struggling",
    )
)
_ARTICLE_PREFIXES = tuple(normalize_text(prefix) for prefix in ("وبال", "بال", "وال", "لل", "ال", "و", "ب"))


_AVOIDANCE_STARTS = frozenset(
    normalize_text(word)
    for word in ("avoid", "avoiding", "refrain", "تجنب", "يتجنب", "تجنبي", "الابتعاد", "ابتعاد", "الامتناع", "امتناع", "بلاش")
)
_AVOIDANCE_SUPPORT = frozenset(
    normalize_text(word)
    for word in (
        "avoid", "avoiding", "avoided", "away", "refrain", "contraindicated", "contraindication", "allergy", "allergic", "allergies",
        "تجنب", "يتجنب", "ابعد", "ابتعد", "ابتعاد", "بعيد", "بعيدة", "امتنع", "بلاش", "ممنوع", "حساسية", "حساسيه",
    )
)
_TAKE_WORDS = frozenset(
    normalize_text(word)
    for word in (
        "take", "taking", "use", "using", "تاخد", "تاخده", "تاخدها", "تاخدوش", "تاخدهوش", "تاخذ", "تأخذ", "ياخد", "يأخذ", "تستخدم", "تستخدمه",
        "تستعمل", "تستعمله", "تشرب",
    )
)
_TAKE_STEMS = tuple(normalize_text(stem) for stem in ("تاخد", "اخد", "خد", "خذ", "ستخدم", "ستعمل", "شرب"))
_NEGATION_REACH = 3        # a warning word with a negation this close before it is negated ("مفيش أي حساسية من ...")


def _starts_with_avoidance(claim: str) -> bool:
    tokens = _NEGATION_TOKEN.findall(normalize_text(claim))

    return bool(tokens) and _without_waw(tokens[0]) in _AVOIDANCE_STARTS


def _is_cue(token: str, before: str) -> bool:
    if token == _MA and _without_waw(before) in _MA_AFTER:
        return False

    bare = _without_waw(token)

    return _is_negation_word(token) or (bare != token and bare not in _NOT_NEGATION_AFTER_WAW and _is_negation_word(bare))


def _supports_avoidance(quote: str) -> bool:
    """A negated TAKE, or a warning / reason word with no negation just before it."""

    tokens = _NEGATION_TOKEN.findall(normalize_text(quote))
    cue_at = [i for i, token in enumerate(tokens) if _is_cue(token, tokens[i - 1] if i else "")]

    for i, token in enumerate(tokens):
        bare = _without_waw(token)

        # "don't take", "ما تاخدوش", "لا تأخذ"; the fused "متاخدش"
        if i in cue_at and len(bare) >= 4 and bare[0] == _MEEM and bare[-1] == _SHEEN and any(stem in bare[1:-1] for stem in _TAKE_STEMS):
            return True

        if bare in _TAKE_WORDS and any(0 < i - c <= 2 for c in cue_at):
            return True

        stems = [bare, *(token[len(prefix):] for prefix in _ARTICLE_PREFIXES if token.startswith(prefix))]

        if any(stem in _AVOIDANCE_SUPPORT for stem in stems) and not any(0 < i - c <= _NEGATION_REACH for c in cue_at):
            return True

    return False


_ALLERGY_WORDS = frozenset(normalize_text(word) for word in ("حساسية", "حساسيه", "allergy", "allergic", "allergies"))
_ARTICLE_TOKENS = frozenset(normalize_text(word) for word in ("ال", "الـ", "the"))
_RECORD_REACH = 2          # "penicillin allergy", "حساسية من penicillin", "وحساسية الـ penicillin" (articles not counted)


def _bare_stems(token: str) -> list[str]:
    return [token, _without_waw(token), *(token[len(prefix):] for prefix in _ARTICLE_PREFIXES if token.startswith(prefix))]


# The only other words a line that RECORDS an allergy may hold (a closed list on purpose: a drug name, "prescribe", "stop", "is dangerous" or any
# word not listed keeps the line checked by the omission warning).
_RECORDING_WORDS = frozenset(
    normalize_text(word)
    for word in (
        # recording it: "هنسجل الـ penicillin allergy دي في الـ medical history عندك", "I'll note your penicillin allergy in the history"
        "هنسجل", "هسجل", "نسجل", "سجلت", "سجلنا", "مسجلة", "مسجله", "note", "noted", "record", "recorded",
        "document", "documented",
        "medical", "history", "file", "chart", "record", "referral", "summary", "التاريخ", "المرضي", "الملف", "ملف", "الملخص", "ملخص", "التقرير",
        # the referral note's contents: "والأدوية الحالية وحساسية الـ penicillin وكمان نتيجة الكشف النهاردة"
        "symptoms", "الأعراض", "الاعراض", "الأدوية", "الادوية", "الحالية", "نتيجة", "الكشف", "فيها",
        # function words of such a line
        "كويس", "إنك", "انك", "قلت", "لي", "دي", "ده", "في", "عندك", "عندي", "عشان", "تبقى", "واضحة", "واضحه", "لأي", "لاي", "دكتور", "يتابع",
        "حالتك", "بعد", "كده", "وكمان", "كمان", "النهاردة", "النهارده", "من", "مع", "بتاعتك", "بتاعك", "وال", "والـ", "ال",
        "i'll", "ill", "i", "we", "we'll", "will", "your", "you", "the", "a", "an", "in", "on", "of", "to", "and", "has", "have", "known",
        "patient", "this", "that", "it", "so", "is",
    )
)


def records_allergy_only(text: str, substance: str) -> bool:
    """True when ``text`` only RECORDS the allergy to ``substance`` ("هنسجل الـ penicillin allergy دي في الـ medical history", "وحساسية الـ
    penicillin" in a referral note's list): every mention has an allergy word right next to it, there is no negation, and every other word is
    on a closed list of recording words and function words. A drug name, "prescribe", "stop", "dangerous" or any other word keeps the line
    checked. Any doubt is False."""

    tokens = [t for t in _NEGATION_TOKEN.findall(normalize_text(text)) if t not in _ARTICLE_TOKENS]
    wanted = [t for t in _NEGATION_TOKEN.findall(normalize_text(substance)) if t not in _ARTICLE_TOKENS]

    if not tokens or not wanted or _has_negation(text):
        return False

    def is_substance(i: int) -> bool:
        return all(i + k < len(tokens) and wanted[k] in _bare_stems(tokens[i + k]) for k in range(len(wanted)))

    mentions = [i for i in range(len(tokens)) if is_substance(i)]
    covered = {i + k for i in mentions for k in range(len(wanted))}
    allergy_at = [i for i, token in enumerate(tokens) if any(stem in _ALLERGY_WORDS for stem in _bare_stems(token))]

    if not mentions:
        return False

    for i, token in enumerate(tokens):
        if i not in covered and i not in allergy_at and not any(stem in _RECORDING_WORDS for stem in _bare_stems(token)):
            return False

    return all(any(-_RECORD_REACH <= a - m <= _RECORD_REACH + len(wanted) - 1 and a != m for a in allergy_at) for m in mentions)


_ADHERENCE_WORDS = frozenset(
    normalize_text(word)
    for word in ("التزام", "الالتزام", "انتظام", "الانتظام", "بانتظام", "منتظم", "المنتظم", "adherence", "compliance", "compliant", "adherent",
                 "regular", "regularly")
)
_NON = frozenset(normalize_text(word) for word in ("عدم", "غير", "non", "not", "poor", "lack", "ضعف", "قلة"))
_LAPSE_WORDS = frozenset(
    normalize_text(word)
    for word in ("بنسى", "بنساه", "بنساها", "نسيت", "نسيته", "بانسى", "انسى", "بتنسى", "بتنساه", "تنسى", "forget", "forgets", "forgot", "forgetting", "skip", "skips", "skipped",
                 "miss", "misses", "missed", "بوقفه", "وقفته", "بسيبه", "سبته")
)


def states_nonadherence(claim: str) -> bool:
    tokens = [_without_waw(token) for token in _NEGATION_TOKEN.findall(normalize_text(claim))]

    return any(token in _NON and i + 1 < len(tokens) and tokens[i + 1] in _ADHERENCE_WORDS for i, token in enumerate(tokens)) or any(
        token in {"nonadherence", "noncompliance", "nonadherent", "noncompliant"} for token in tokens)


_STANDALONE_NO = frozenset(normalize_text(word) for word in ("لا", "لأ", "لاء", "لاا", "no", "nope"))
_NEED_STEM = normalize_text("محتاج")


def adherence_and_lapse(text: str) -> tuple[bool, bool]:
    """Does ``text`` mention regular use ("بانتظام", "regularly") / a lapse ("بتنسى", "miss")? Words only, no polarity."""

    tokens = [_without_waw(token) for token in _NEGATION_TOKEN.findall(normalize_text(text))]

    return any(token in _ADHERENCE_WORDS for token in tokens), any(token in _LAPSE_WORDS for token in tokens)


def supports_nonadherence(quote: str) -> bool:
    """Does the quote state a lapse in use? An un-negated lapse ("ساعات بنسى", "I forget it", "مش محتاجه" when well), or regular use answered
    with a "no" ("بتستخدمه بانتظام؟ ... بصراحة لأ", "not regularly"). A negated lapse ("مش بنساه", "I never miss a dose") or a lapse answered
    with a "no" ("Do you ever miss doses? No.") is the opposite. Anything else does not support it."""

    tokens = _NEGATION_TOKEN.findall(normalize_text(quote))
    cues = [i for i, token in enumerate(tokens) if _is_cue(token, tokens[i - 1] if i else "")]
    nos = [i for i, token in enumerate(tokens) if _without_waw(token) in _STANDALONE_NO]

    for i, token in enumerate(tokens):
        bare = _without_waw(token)
        answered_no = any(n > i for n in nos)

        if bare in _LAPSE_WORDS:
            if not (answered_no or any(0 < i - c <= 1 for c in cues)):
                return True
        elif len(bare) >= 4 and bare[0] == _MEEM and bare[-1] == _SHEEN and any(word[1:] in bare for word in _LAPSE_WORDS if len(word) >= 4):
            continue                                                      # the fused "مبنساش": a negated lapse
        elif bare.startswith(_NEED_STEM) and any(0 < i - c <= 1 for c in cues):
            return True                                                   # "مش محتاجه": stops it when well
        elif bare in _ADHERENCE_WORDS and (answered_no or any(0 < i - c <= 2 for c in cues)):
            return True

    return False


def _states_difficulty(claim: str) -> bool:
    for token in _NEGATION_TOKEN.findall(normalize_text(claim)):
        if token in _DIFFICULTY_WORDS:
            return True

        for prefix in _ARTICLE_PREFIXES:
            if token.startswith(prefix) and token[len(prefix):] in _DIFFICULTY_WORDS:
                return True

    return False

def has_negation(text: str) -> bool:
    """Does ``text`` contain a negation cue? (heuristic, English + Arabic)"""

    return _has_negation(text)

def negation_conflict(claim: str, quote: str) -> bool:
    """True when the claim and its quote disagree about polarity.

    * the claim negates but no clause of the quote does, or
    * the quote negates every clause but the claim affirms. An inability ("مش عارف أنام", "مش قادر آخد نفسي", "can't sleep") is not
      counted as a negation here when the claim itself states a difficulty ("difficulty sleeping", "ضيق نفس"): the inability IS the
      complaint: only when the ability word is followed at once by a bodily function (sleep, breathe, swallow, walk, eat, move, climb, talk)
      and EVERY negation of the quote is such an inability.
    * the claim denies a difficulty ("no difficulty breathing") that the quote states only as an inability ("مش قادر آخد نفسي").
    * the claim is an avoidance ("Avoid Augmentin", "تجنب ..."): it agrees only with a negated TAKE ("don't take it", "ما تاخدوش") or with a
      warning or reason that is not itself negated (avoid, stay away, an allergy, a contraindication); anything else is a conflict.

    A quote that mixes negated and affirmed clauses ("no cough, but fever")
    is accepted either way, because the claim may be about either part.
    """

    clauses = [
        clause
        for clause in _CLAUSE_SPLIT.split(normalize_text(quote))
        if clause and clause.strip()
    ]

    if not clauses:
        return False

    cues = [_negation_cues(clause) for clause in clauses]
    flags = [bool(found) for found in cues]
    claim_cues = _negation_cues(claim)
    claim_negated = bool(claim_cues)

    # "Avoid Augmentin" is a polarity of its own: it agrees only with a negated TAKE ("don't take it", "ما تاخدوش", "متاخدش") or with a warning
    # or a reason that is not itself negated ("avoid", "stay away", an allergy, a contraindication). "Don't stop aspirin", "no allergy to
    # aspirin", "take Augmentin" never support it. A claim that negates its own avoidance ("avoiding it is not necessary") follows the rules below.
    if _starts_with_avoidance(claim) and not claim_negated:
        return not _supports_avoidance(quote)

    # "عدم الالتزام بـ Symbicort" (non-adherence) is a finding, not a denial: it agrees only with a quote that states a lapse (an un-negated
    # "بنسى" / "forget" / "skip", or regular use answered with a "no"); anything else, including "I never miss a dose", is a conflict.
    if states_nonadherence(claim):
        return not supports_nonadherence(quote)

    if claim_negated and not any(flags):
        return True

    # "No difficulty breathing" against "مش قادر آخد نفسي": the quote's only negation is an inability, which AFFIRMS the difficulty the claim
    # denies. (A claim whose own negation is an inability, "can't sleep", agrees with it.)
    if (claim_negated and not all(claim_cues) and _states_difficulty(claim) and any(flags)
            and all(all(found) for found in cues if found)):
        return True

    if not claim_negated and all(flags):
        # "مش عارف أنام" supports "difficulty sleeping": an inability is the complaint itself. Excused only for a claim that states a
        # difficulty, and only when EVERY negation of the quote is such an inability: one "مفيش ..." / "no ..." anywhere keeps the conflict.
        if _states_difficulty(claim) and all(all(found) for found in cues):
            return False

        return True

    return False


# ---------------------------------------------------------------------------
# Terms and scripts (drug-name checks)
# ---------------------------------------------------------------------------


class Script(str, Enum):
    ARABIC = "arabic"
    LATIN = "latin"
    MIXED = "mixed"
    NONE = "none"


def _is_arabic_letter(ch: str) -> bool:
    code = ord(ch)

    return ch.isalpha() and (
        0x0600 <= code <= 0x06FF
        or 0x0750 <= code <= 0x077F
        or 0x08A0 <= code <= 0x08FF
        or 0xFB50 <= code <= 0xFDFF
        or 0xFE70 <= code <= 0xFEFF
    )


def _is_latin_letter(ch: str) -> bool:
    return ch.isalpha() and "LATIN" in unicodedata.name(ch, "")


def dominant_script(text: str) -> Script:
    arabic = sum(1 for ch in text if _is_arabic_letter(ch))
    latin = sum(1 for ch in text if _is_latin_letter(ch))

    if arabic and latin:
        return Script.MIXED

    if arabic:
        return Script.ARABIC

    if latin:
        return Script.LATIN

    return Script.NONE


def contains_term(term: str, text: str) -> bool:
    """Is ``term`` present in ``text`` after normalization?

    Substring semantics, so an Arabic definite article or suffix does not
    prevent a match ("باراسيتامول" in "الباراسيتامول").
    """

    normalized_term = normalize_text(term)

    if not normalized_term:
        return False

    return normalized_term in normalize_text(text)