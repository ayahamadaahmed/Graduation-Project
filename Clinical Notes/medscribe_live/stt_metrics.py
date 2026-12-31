"""Transcript accuracy measures for comparing speech-to-text providers against a MANUALLY VERIFIED reference transcript (Egyptian Arabic with English
medical terms). Pure Python, no model, no network. Used by ``scripts/compare_stt_providers.py``.

What is measured, and how (every measure is computed the same way for every provider, on the same normalised words):

* **normalisation** (both sides alike): Arabic diacritics and tatweel removed; alef forms -> ا, ى -> ي, ة -> ه, ؤ -> و, ئ -> ي; Arabic-Indic digits -> 0-9;
  Latin letters lower-cased; punctuation dropped (a hyphen splits: "follow-up" = "follow up"; "%" is its own word, so "95%" = "95 %"; "1,000" =
  "1000"); a word that joins Arabic and Latin letters ("وVentolin") is split where the script changes, and a negation joined to و / ف ("ومش") is split
  from it. The reference and every transcript are normalised alike, IN MEMORY: the provider's own output is never changed (the transcript files
  keep its exact words). Two kinds of EQUIVALENT forms are then made one:
  - numbers (unless ``numbers_as_digits=False``): number words become digits, compound ones too, Egyptian and Modern Standard ("مية وخمسين" =
    "مئة وخمسين" = "150"; "خمسة وعشرين" = "25"; "مية وخمسين ألف" = "150000"; "حداشر" = "احد عشر" = "11"; "عشر سنين" = "10 سنين";
    "38 ونص" = "38.5"; "one hundred and fifty" = "150"); "37,5" = "37.5"; and "على" / "over" between two numbers is dropped, so "150 على 90" =
    "150/90". Only readings that are not in doubt: "مية" alone (also "water"), "تلات مية", "ألف سلامة", "خمسة عشرة" (also "5 or 10"),
    "one ten" stay as they are. A wrong equivalence would hide a real recognition error, so where in doubt the forms stay different;
  - accepted spellings of medical terms (``DEFAULT_ALIASES``, extendable with a file: ``load_aliases``): an Arabic-script spelling of a drug or
    term counts as the term ("ميتفورمين" = "الميتافورمين" = "Metformin"; "فنتولين" = "Ventolin"); the article ال joined to it is dropped (the
    English form has none), و / ب / ل joined to it are kept as their own word. Translations are NOT spellings ("بخاخة" is not "inhaler");
* **WER** (word error rate): substitutions + deletions + insertions over the reference words, from one minimum-edit alignment;
* **Egyptian Arabic / English**: the same alignment, errors counted on Arabic-script words and on Latin-script words separately (an inserted word counts for
  its own script). "English inside Arabic sentences" is the recall of Latin words of reference lines that also hold Arabic (code-switching);
* **terms** (drug names, conditions, procedures ...): occurrences of each term in the reference and in the transcript; found = the smaller of the two;
  EXTRA = transcript occurrences beyond the reference's (a term written that was not spoken, e.g. a keyterm forced in);
* **negations**: reference negation words matched exactly by the alignment; spurious = negation words in the transcript that the reference does not have
  there. Words that are as often something else ("ولا" = or, "ما" = what, "غير" = other) are not counted, and the Egyptian ما...ش form is counted only
  on a verb prefix ("ماكلتش", "مبيكحش"), not on any word that starts with م and ends with ش. A heuristic: read the transcripts too;
* **numbers and measurements**: number words (digits) matched by the alignment, and (number, unit) pairs of the reference found in the transcript;
* **missing / hallucinated / misrecognised words**: deletions, insertions and substitutions, with the most frequent of each, and ``error_lines`` lists
  every one under the reference line it belongs to, for a person to read;
* **short utterances** (when the reference has times): reference lines shorter than ``SHORT_MS`` or of at most ``SHORT_WORDS`` words, against the transcript
  lines that overlap them in time.
These are measures of TEXT. A low error rate is not proof of clinical safety: the doctor still reviews the note.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_ARABIC_LETTER = re.compile(r"[ء-يٱ-ۓۺ-ۼ]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_TOKEN = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:[.,][0-9]+)?|%|[^\W\d_]+(?:'[^\W\d_]+)*")
_SCRIPT_RUN = re.compile(r"[ء-يٱ-ۓۺ-ۼ]+|[^ء-يٱ-ۓۺ-ۼ]+")
_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي", "\u2019": "'", "\u2018": "'",
                       "\u06cc": "ي", "\u06a9": "ك",          # Persian yeh / keheh: the same letters drawn the Persian way (some recognisers write them)
                       **{chr(0x0660 + i): str(i) for i in range(10)}, **{chr(0x06F0 + i): str(i) for i in range(10)}, "٫": ".", "٪": "%"})

# Unambiguous number words only (Egyptian and Modern Standard spellings after the folding above, and English). "ست" (also "woman") and similar are left out.
NUMBER_WORDS: Dict[str, str] = {
    "صفر": "0", "واحد": "1", "واحده": "1", "اتنين": "2", "اثنين": "2", "تلاته": "3", "ثلاثه": "3", "تلات": "3", "اربعه": "4", "اربع": "4", "خمسه": "5",
    "خمس": "5", "سته": "6", "سبعه": "7", "تمانيه": "8", "ثمانيه": "8", "تسعه": "9", "عشره": "10", "عشرين": "20", "تلاتين": "30", "ثلاثين": "30",
    "اربعين": "40", "خمسين": "50", "مائه": "100", "الف": "1000",
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50", "hundred": "100", "thousand": "1000",
}
# Negation words. Left out on purpose because they are as often something else: "ولا" (also "or"), "ما" (also "what" / "as"), "غير" (also "other").
NEGATIONS = frozenset({"لا", "لاء", "مش", "مفيش", "مافيش", "مكنش", "مكانش", "ماكانش", "مبقاش", "بدون", "ليس", "لم", "لن",
                       "no", "not", "never", "none", "nothing", "without", "denies", "denied", "deny", "negative", "nil", "cannot"})
# the Egyptian circumfix ma-...-sh on a verb ("ماكلتش", "مبيكحش", "متعرفش", "ميعرفش"): the prefix is ما or م + a verb prefix, so nouns and adjectives
# that only happen to start with م and end with ش ("مرتعش", "مدهش", "معاش", "مشمش") are not counted
_EGYPTIAN_NEGATION = re.compile(r"^(?:ما|مب|مت|مي)[ء-ي]{1,}ش$")
UNITS = frozenset({"mg", "g", "mcg", "ml", "l", "kg", "%", "mmhg", "bpm", "puffs", "puff", "tablets", "tablet", "days", "day", "weeks", "years", "times",
                   "مجم", "ملي", "مللي", "جرام", "كيلو", "درجه", "بخه", "بخات", "حبه", "حبات", "قرص", "اقراص", "مره", "مرات", "يوم", "ايام", "اسبوع",
                   "سنه", "سنين", "شهور", "ساعات"})
SHORT_MS = 1_500
SHORT_WORDS = 3

# ---- equivalent number forms ------------------------------------------------------------------------------------------------------------------
# the value of each number word (after the folding above). Compound numbers are put together by ``_compose_numbers``.
_UNITS = {"واحد": 1, "واحده": 1, "اتنين": 2, "اثنين": 2, "اثنان": 2, "تلاته": 3, "ثلاثه": 3, "تلات": 3, "ثلاث": 3, "اربعه": 4, "اربع": 4,
          "خمسه": 5, "خمس": 5, "سته": 6, "سبعه": 7, "سبع": 7, "تمانيه": 8, "ثمانيه": 8, "تمان": 8, "ثمان": 8, "ثماني": 8, "تسعه": 9,
          "تسع": 9, "صفر": 0,
          "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
_TEENS = {"حداشر": 11, "اتناشر": 12, "تلتاشر": 13, "اربعتاشر": 14, "اربعطاشر": 14, "خمستاشر": 15, "خمسطاشر": 15, "ستاشر": 16, "سطاشر": 16,
          "سبعتاشر": 17, "سبعطاشر": 17, "تمنتاشر": 18, "تمنطاشر": 18, "تسعتاشر": 19, "تسعطاشر": 19,
          "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TEN = {"عشره": 10, "عشر": 10, "ten": 10}
_TENS = {"عشرين": 20, "عشرون": 20, "تلاتين": 30, "ثلاثين": 30, "ثلاثون": 30, "اربعين": 40, "اربعون": 40, "خمسين": 50, "خمسون": 50, "ستين": 60,
         "ستون": 60, "سبعين": 70, "سبعون": 70, "تمانين": 80, "ثمانين": 80, "ثمانون": 80, "تسعين": 90, "تسعون": 90,
         "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
# (the written Modern Standard "مئة" is read as "مائة" before folding -- ``_HUNDRED_SPELLING`` -- because folded "مئة" would be "ميه", which is also
# Egyptian for "water")
_HUNDREDS = {"مائه": 100, "ميتين": 200, "مائتين": 200, "مائتان": 200}
for _n, _forms in ((3, ("تلتميه", "تلاتميه", "تلتميت", "ثلاثمائه", "ثلاثمئه")), (4, ("ربعميه", "اربعميه", "ربعميت", "اربعمائه", "اربعمئه")),
                   (5, ("خمسميه", "خمسميت", "خمسمائه", "خمسمئه")), (6, ("ستميه", "ستميت", "ستمائه", "ستمئه")),
                   (7, ("سبعميه", "سبعميت", "سبعمائه", "سبعمئه")), (8, ("تمنميه", "تمانميه", "تمنميت", "ثمانمائه", "ثمانمئه")),
                   (9, ("تسعميه", "تسعميت", "تسعمائه", "تسعمئه"))):
    _HUNDREDS.update({form: _n * 100 for form in _forms})
_THOUSANDS = {"الف": 1000, "الفين": 2000, "الفان": 2000}
# a multiplier applies to the WHOLE number before it: "مية وخمسين الف" = 150 000, "خمسة وعشرين الف" = 25 000. "مية" (also "water") is not one:
# "تلات مية" stays two words (Egyptian says "تلتمية")
_MULTIPLIERS = {"hundred": 100, "مائه": 100, "thousand": 1000, "الف": 1000, "الاف": 1000, "الالف": 1000}
_INSIDE_ONLY = {"ميه": 100}                         # "مية" is also "water": a number only before و + a number, or before الف
_TEEN_PARTS = {"احد": 1, "احدي": 1, "اثنا": 2, "اثني": 2}   # "احد" is also "someone" / "Sunday": a number only before عشر / عشرة
# Only these Modern Standard teens are put together: "خمسه عشره" is as often "5 or 10" in Egyptian speech as 15, so a unit before عشر stays two numbers
_TEEN_TENS = ("عشر", "عشره")
_JOIN = ("و", "and")
_FRACTIONS = {"نص": 0.5, "نصف": 0.5, "ربع": 0.25}    # only after a whole number and و: "38 ونص" = 38.5, "38 وربع" = 38.25
_HALF = tuple(_FRACTIONS)
_IDIOMS = frozenset({"سلامه", "شكر", "مبروك", "حمد", "حمدالله", "رحمه"})    # "ألف سلامة" is "get well soon", not 1000
_SEPARATORS = frozenset({"علي", "over"})             # "150 على 90" = "150/90" (the slash is punctuation and is dropped)
_HUNDRED_SPELLING = re.compile("مئ")


def _fold(word: str) -> str:
    return _DIACRITICS.sub("", _HUNDRED_SPELLING.sub("مائ", word)).translate(_FOLD)


for _table in (_UNITS, _TEENS, _TEN, _TENS, _HUNDREDS, _THOUSANDS, _MULTIPLIERS, _INSIDE_ONLY, _TEEN_PARTS, _FRACTIONS):
    _folded = {_fold(word): value for word, value in _table.items()}
    _table.clear()
    _table.update(_folded)
NUMBER_WORDS: Dict[str, str] = {w: str(v) for table in (_UNITS, _TEENS, _TEN, _TENS, _HUNDREDS, _THOUSANDS) for w, v in table.items()}
NUMBER_WORDS.update({"hundred": "100", "thousand": "1000"})


def _value(word: str) -> Optional[int]:
    for table in (_UNITS, _TEENS, _TEN, _TENS, _HUNDREDS, _THOUSANDS):
        if word in table:
            return table[word]

    return None


def _number_text(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.2f}".rstrip("0").rstrip(".")


def _digits(word: str) -> Optional[float]:
    if not word[0].isdigit():
        return None

    try:
        return float(word)
    except ValueError:
        return None


def _compose_numbers(words: List[str]) -> List[str]:
    """Number words -> digits, compound numbers put together (after the split of a joined و):
    "مايه و خمسين" -> "150"; "خمسه و عشرين" -> "25"; "مايه و خمسين الف" -> "150000"; "3 الاف" -> "3000"; "مايه و 50" -> "150";
    "احد عشر" -> "11"; "38 و نص" -> "38.5"; "one hundred fifty" -> "150".
    Only where the reading is not in doubt, because a wrong equivalence would hide a real recognition error:
    "و" joins two numbers only in the order Arabic says them (a unit before a ten, a ten or unit after a whole hundred or thousand), so "خمسه و
    سته" (5 and 6) stays two numbers; a unit before عشر stays two numbers ("خمسه عشره" is also "5 or 10"); "one ten" stays "1 10"; "مية" alone,
    "تلات مية" and "ألف سلامة" stay words."""

    out: List[str] = []
    i, n = 0, len(words)

    while i < n:
        word = words[i]
        after1 = words[i + 1] if i + 1 < n else None
        after2 = words[i + 2] if i + 2 < n else None
        value = _value(word)
        teen = False

        if value is not None and word in _THOUSANDS and after1 in _IDIOMS:
            value = None

        if value is None and word in _TEEN_PARTS and after1 in _TEEN_TENS:
            value, teen = _TEEN_PARTS[word], True

        if value is None and word in _INSIDE_ONLY and (
                (after1 in _JOIN and after2 is not None and (_value(after2) is not None or (_digits(after2) or 0) >= 1))
                or after1 in ("الف", "الاف")):
            value = _INSIDE_ONLY[word]

        if value is None:
            number = _digits(word)

            if number is not None and number.is_integer() and after1 in _JOIN and after2 in _FRACTIONS:       # "38 ونص" -> 38.5
                out.append(_number_text(number + _FRACTIONS[after2]))
                i += 3
                continue

            if number is not None and number.is_integer() and number > 0 and after1 in _MULTIPLIERS and number < _MULTIPLIERS[after1]:
                value = number                                                  # "3 الاف" -> 3000, "150 الف" -> 150000
            else:
                out.append(word)
                i += 1
                continue

        total, current, j = 0.0, float(value), i + 1

        if teen:                                                                # "احد عشر" = 11
            current += 10
            j += 1

        while j < n:
            nxt = words[j]
            whole = total + current

            if nxt in _MULTIPLIERS:
                if whole == int(whole) and 0 < whole < _MULTIPLIERS[nxt]:
                    total, current = 0.0, whole * _MULTIPLIERS[nxt]
                    j += 1
                    continue

                break

            if script_of(nxt) == "latin" and _value(nxt) is not None:
                following = _value(nxt)

                if 20 <= current < 100 and current % 10 == 0 and nxt in _UNITS and 0 < following < 10:     # "twenty five"
                    current += following
                    j += 1
                    continue

                if current >= 100 and current % 100 == 0 and 0 < following < 100:                         # "one hundred fifty"
                    total, current = whole, float(following)
                    j += 1
                    continue

                break

            if nxt in _JOIN and j + 1 < n:
                after = words[j + 1]

                if after in _FRACTIONS and whole == int(whole):
                    current += _FRACTIONS[after]
                    j += 2
                    break

                following = _value(after)

                if following is None and current >= 100:                       # "مية و50"
                    digits = _digits(after)
                    following = digits if digits is not None and digits.is_integer() else None

                if following is None and after in _INSIDE_ONLY and current >= 1000 and current % 1000 == 0:
                    following = _INSIDE_ONLY[after]

                if following is not None and (
                        (0 < current < 10 and following in (20, 30, 40, 50, 60, 70, 80, 90) and after in _TENS)   # 5 و 20 (words)
                        or (current >= 100 and current % 100 == 0 and 0 < following < 100)                        # 100 و 50
                        or (current >= 1000 and current % 1000 == 0 and 0 < following < 1000)):                   # 1000 و 500
                    total, current = whole, float(following)
                    j += 2
                    continue

            break

        out.append(_number_text(total + current))
        i = j

    # "على" / "over" between two numbers is a separator: "150 على 90" = "150/90"
    return [w for k, w in enumerate(out) if not (w in _SEPARATORS and 0 < k < len(out) - 1 and out[k - 1][0].isdigit() and out[k + 1][0].isdigit())]


# ---- accepted spellings of medical terms --------------------------------------------------------------------------------------------------------
# term -> spellings that count as the term when scoring (Arabic-script spellings of English terms, and variant Latin spellings). Spellings only:
# a translation is a different word and is NOT listed ("ربو" is not "asthma", "بخاخة" is not "inhaler", "أزمة" is not "asthma"), and neither is
# another name of the same drug (a brand is not its generic: "Glucophage" is not "metformin", "Brufen" is not "ibuprofen") -- a provider that
# writes another word than the one said has made an error. Extend it with --aliases FILE (``term | spelling ; spelling`` per line).
DEFAULT_ALIASES: Dict[str, Tuple[str, ...]] = {
    "metformin": ("ميتفورمين", "ميتافورمين", "ميتفورمن", "ميتافورمن"),
    "symbicort": ("سيمبيكورت", "سمبيكورت", "سيمبكورت", "سمبكورت"),
    "ventolin": ("فنتولين", "فينتولين", "فنتولن"),
    "augmentin": ("اوجمنتين", "اوجمانتين", "اوغمنتين", "أوجمنتين", "augmantin"),
    "amoxicillin": ("اموكسيسيلين", "اموكسيسلين", "اموكسسيلين", "اموكسيلين", "amoxycillin"),
    "penicillin": ("بنسلين", "بنيسلين", "بنسيلين", "بينيسيلين", "بنيسيلين"),
    "panadol": ("بنادول", "بانادول"),
    "paracetamol": ("باراسيتامول", "براسيتامول", "باراسيتمول"),
    "ibuprofen": ("ايبوبروفين", "ابوبروفين", "ايبوبروفن"),
    "insulin": ("انسولين",),
    "cetirizine": ("ستريزين", "سيتريزين", "ستريزن", "سترزين"),
    "omeprazole": ("اوميبرازول", "اوميبرازل"),
    "aspirin": ("اسبرين", "اسبيرين"),
    "concor": ("كونكور",),
    "asthma": ("ازما",),
    "inhaler": ("انهيلر", "انهلر"),
    "wheezing": ("ويزنج", "ويزينج", "ويزنق"),
    "spirometry": ("سبيرومتري", "سبايرومتري"),
    "oxygen": ("اكسجين", "اوكسجين"),
    "x ray": ("اكس راي", "اكسراي", "xray"),
    "ct": ("سي تي",),
    "mri": ("ام ار اي",),
    "ecg": ("اي سي جي",),
    "follow up": ("فولو اب", "followup"),
    "mg": ("ملجم", "مجم", "milligram", "milligrams"),
}
_PROCLITICS = (("وال", "و"), ("بال", "ب"), ("فال", "ف"), ("كال", "ك"), ("لل", "ل"), ("ال", ""), ("و", "و"), ("ب", "ب"), ("ل", "ل"))
_ARTICLES = {"ال": "", "وال": "و", "بال": "ب", "فال": "ف", "لل": "ل"}


@dataclass(frozen=True)
class Aliases:
    """Accepted spellings, normalised: (spelling words) -> (term words)."""

    table: Dict[Tuple[str, ...], Tuple[str, ...]] = field(default_factory=dict)

    @property
    def longest(self) -> int:
        return max((len(k) for k in self.table), default=0)


def make_aliases(*sources: Dict[str, Iterable[str]]) -> Aliases:
    table: Dict[Tuple[str, ...], Tuple[str, ...]] = {}

    for source in sources:
        for term, spellings in source.items():
            canonical = tuple(_words(term))

            if not canonical:
                continue

            table[canonical] = canonical

            for spelling in spellings:
                words = tuple(_words(spelling))

                if words:
                    table[words] = canonical

    return Aliases(table)


def load_aliases(text: str) -> Dict[str, Tuple[str, ...]]:
    """An aliases file: ``term | spelling ; spelling`` per line (UTF-8); ``#`` starts a comment."""

    out: Dict[str, Tuple[str, ...]] = {}

    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            term, _, spellings = line.partition("|")

            if term.strip():
                out[term.strip()] = tuple(s.strip() for s in spellings.split(";") if s.strip())

    return out


def _apply_aliases(words: List[str], aliases: Aliases) -> List[str]:
    if not aliases.table:
        return words

    out: List[str] = []
    i, n, longest = 0, len(words), aliases.longest

    while i < n:
        # a separate article before a term ("وال" + "oxygen", "ال" + "metformin"): the article goes, a joined و / ب / ل stays
        if words[i] in _ARTICLES and i + 1 < n and _match(words, i + 1, aliases, longest)[0]:
            if _ARTICLES[words[i]]:
                out.append(_ARTICLES[words[i]])
            i += 1
            continue

        size, canonical = _match(words, i, aliases, longest)

        if size:
            out.extend(canonical)
            i += size
            continue

        word = words[i]

        for prefix, kept in _PROCLITICS:                           # "الميتافورمين", "وفنتولين", "بالاوجمنتين"
            rest = word[len(prefix):]

            if word.startswith(prefix) and len(rest) >= 3 and (rest,) in aliases.table:
                if kept:
                    out.append(kept)
                out.extend(aliases.table[(rest,)])
                break
        else:
            out.append(word)

        i += 1

    return out


def _match(words: Sequence[str], i: int, aliases: Aliases, longest: int) -> Tuple[int, Tuple[str, ...]]:
    for size in range(min(longest, len(words) - i), 0, -1):
        key = tuple(words[i:i + size])

        if key in aliases.table:
            return size, aliases.table[key]

    return 0, ()


def _words(text: str) -> List[str]:
    """The words of ``text``: folded, split by script, a joined و / ف split from a negation, and و split from a number word or "نص"."""

    text = _fold(text)
    words: List[str] = []

    for token in _TOKEN.findall(text):
        if token[0].isdigit():
            if "," in token:
                tail = token.split(",")[-1].split(".")[0]

                if len(tail) == 3:
                    token = token.replace(",", "")                                                         # 1,000
                elif len(tail) == 1 and token.count(",") == 1:
                    token = token.replace(",", ".")                                                        # 37,5 (a decimal comma)
                # anything else ("5,10": a range?) is left as written
            words.append(token)
            continue

        for run in _SCRIPT_RUN.findall(token):
            run = run.strip("'").casefold()

            if not run:
                continue

            # a negation with the conjunction و / ف joined to it is two words, as when they are written apart ("ومش" = "و مش")
            if len(run) > 2 and run[0] in "وف" and run != "ولا" and _negation_word(run[1:]):       # "ولا" is as often "or": left whole
                words.extend((run[0], run[1:]))
            elif len(run) > 2 and run[0] == "و" and (_value(run[1:]) is not None or run[1:] in _HALF or run[1:] in _INSIDE_ONLY):
                words.extend(("و", run[1:]))                                                       # "وخمسين" = "و خمسين", "ونص"
            else:
                words.append(run)

    return words


def normalise(text: str, *, numbers_as_digits: bool = True, aliases: Optional["Aliases"] = None) -> List[str]:
    """The words of ``text``, normalised as described in the module docstring. ``aliases``: the accepted spellings (default ``DEFAULT_ALIASES``;
    ``NO_ALIASES`` for none). The text itself is not changed: this is a scoring copy."""

    words = _apply_aliases(_words(text), DEFAULT if aliases is None else aliases)

    return _compose_numbers(words) if numbers_as_digits else words



def script_of(word: str) -> str:
    if _ARABIC_LETTER.search(word):
        return "arabic"

    if _LATIN_LETTER.search(word):
        return "latin"

    return "number" if any(ch.isdigit() for ch in word) else "other"


def _negation_word(word: str) -> bool:
    return word in NEGATIONS or word.endswith("n't") or (len(word) >= 4 and bool(_EGYPTIAN_NEGATION.match(word)))


def is_negation(word: str) -> bool:
    """A negation word (after ``normalise``, which already splits a joined و / ف from one)."""

    return _negation_word(word)


def is_number(word: str) -> bool:
    return any(ch.isdigit() for ch in word)


@dataclass(frozen=True)
class Step:
    op: str                      # "ok", "sub", "del", "ins"
    ref: Optional[str]
    hyp: Optional[str]
    ref_index: Optional[int] = None


def align(ref: Sequence[str], hyp: Sequence[str]) -> List[Step]:
    """One minimum-edit alignment (Levenshtein, unit costs; ties prefer a match, then a substitution)."""

    n, m = len(ref), len(hyp)
    prev = list(range(m + 1))
    back: List[bytearray] = [bytearray(m + 1)]
    back[0][1:] = b"\x03" * m                                     # first row: insertions

    for i in range(1, n + 1):
        cur = [i] + [0] * m
        row = bytearray(m + 1)
        row[0] = 2                                                # first column: deletions
        r = ref[i - 1]

        for j in range(1, m + 1):
            diag = prev[j - 1] + (0 if r == hyp[j - 1] else 1)
            up, left = prev[j] + 1, cur[j - 1] + 1
            best = diag
            move = 1

            if up < best:
                best, move = up, 2

            if left < best:
                best, move = left, 3

            cur[j] = best
            row[j] = move

        back.append(row)
        prev = cur

    steps: List[Step] = []
    i, j = n, m

    while i > 0 or j > 0:
        move = back[i][j] if i > 0 and j > 0 else (2 if i > 0 else 3)

        if move == 1:
            steps.append(Step("ok" if ref[i - 1] == hyp[j - 1] else "sub", ref[i - 1], hyp[j - 1], i - 1))
            i, j = i - 1, j - 1
        elif move == 2:
            steps.append(Step("del", ref[i - 1], None, i - 1))
            i -= 1
        else:
            steps.append(Step("ins", None, hyp[j - 1]))
            j -= 1

    steps.reverse()

    return steps


def _rate(errors: int, total: int) -> Optional[float]:
    return round(errors / total, 4) if total else None


def _count_term(words: Sequence[str], term: Sequence[str]) -> int:
    k = len(term)

    return sum(1 for i in range(len(words) - k + 1) if list(words[i:i + k]) == list(term)) if k else 0


def _pairs(words: Sequence[str]) -> Counter:
    return Counter((words[i], words[i + 1]) for i in range(len(words) - 1) if is_number(words[i]) and words[i + 1] in UNITS)


@dataclass
class TextScores:
    words: int
    wer: Optional[float]
    substitutions: int
    deletions: int
    insertions: int
    arabic_words: int
    arabic_error_rate: Optional[float]
    latin_words: int
    latin_error_rate: Optional[float]
    code_switch_words: int
    code_switch_recall: Optional[float]
    negations: int
    negations_matched: int
    negations_spurious: int
    numbers: int
    numbers_matched: int
    measurements: int
    measurements_found: int
    top_missing: List[Tuple[str, int]] = field(default_factory=list)
    top_inserted: List[Tuple[str, int]] = field(default_factory=list)
    top_substituted: List[Tuple[str, int]] = field(default_factory=list)      # "reference word -> transcript word"
    characters: int = 0                       # letters and digits of the reference words (no spaces)
    cer: Optional[float] = None               # character error rate over the same word alignment (see ``_char_errors``)


def _char_distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))

    for i, x in enumerate(a, start=1):
        current = [i]

        for j, y in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))

        previous = current

    return previous[-1]


def _char_errors(steps: Sequence["Step"]) -> int:
    """Character errors over the WORD alignment: a substituted word costs its character edit distance, a missing word its length, an inserted word
    its length. It equals the usual CER when the word alignment is also the best character alignment, and is never below it."""

    total = 0

    for step in steps:
        if step.op == "sub":
            total += _char_distance(step.ref, step.hyp)
        elif step.op == "del":
            total += len(step.ref)
        elif step.op == "ins":
            total += len(step.hyp)

    return total


def score_text(reference_lines: Sequence[str], hypothesis: str, *, numbers_as_digits: bool = True, aliases: Optional["Aliases"] = None) -> TextScores:
    """Every text measure of one transcript against the reference (the reference as a list of lines, the transcript as one text in time order)."""

    ref_lines = [normalise(line, numbers_as_digits=numbers_as_digits, aliases=aliases) for line in reference_lines]
    ref = [w for line in ref_lines for w in line]
    hyp = normalise(hypothesis, numbers_as_digits=numbers_as_digits, aliases=aliases)
    steps = align(ref, hyp)
    switched = set()
    position = 0

    for line in ref_lines:
        mixed = any(script_of(w) == "arabic" for w in line) and any(script_of(w) == "latin" for w in line)

        for offset, word in enumerate(line):
            if mixed and script_of(word) == "latin":
                switched.add(position + offset)

        position += len(line)

    errors = Counter()
    totals = Counter(script_of(w) for w in ref)
    matched_switch = negations_matched = negations_spurious = numbers_matched = 0
    missing, inserted, substituted = Counter(), Counter(), Counter()

    for step in steps:
        if step.op == "ok":
            matched_switch += step.ref_index in switched
            negations_matched += is_negation(step.ref)
            numbers_matched += is_number(step.ref)
            continue

        if step.op in ("sub", "del"):
            errors[script_of(step.ref)] += 1

        if step.op == "del":
            missing[step.ref] += 1

        if step.op == "sub":
            substituted[f"{step.ref} -> {step.hyp}"] += 1

        if step.op == "ins":
            errors[script_of(step.hyp)] += 1
            inserted[step.hyp] += 1

        if step.hyp is not None and is_negation(step.hyp) and not (step.ref is not None and is_negation(step.ref)):
            negations_spurious += 1

    counts = Counter(s.op for s in steps)
    ref_pairs, hyp_pairs = _pairs(ref), _pairs(hyp)

    return TextScores(
        words=len(ref), wer=_rate(counts["sub"] + counts["del"] + counts["ins"], len(ref)),
        substitutions=counts["sub"], deletions=counts["del"], insertions=counts["ins"],
        arabic_words=totals["arabic"], arabic_error_rate=_rate(errors["arabic"], totals["arabic"]),
        latin_words=totals["latin"], latin_error_rate=_rate(errors["latin"], totals["latin"]),
        code_switch_words=len(switched), code_switch_recall=_rate(matched_switch, len(switched)),
        negations=sum(1 for w in ref if is_negation(w)), negations_matched=negations_matched, negations_spurious=negations_spurious,
        numbers=sum(1 for w in ref if is_number(w)), numbers_matched=numbers_matched,
        measurements=sum(ref_pairs.values()), measurements_found=sum(min(c, hyp_pairs[p]) for p, c in ref_pairs.items()),
        top_missing=missing.most_common(15), top_inserted=inserted.most_common(15), top_substituted=substituted.most_common(15),
        characters=sum(len(w) for w in ref), cer=_rate(_char_errors(steps), sum(len(w) for w in ref)),
    )


def error_lines(reference_lines: Sequence[str], hypothesis: str, *, numbers_as_digits: bool = True, aliases: Optional["Aliases"] = None
                ) -> List[Tuple[int, List[Tuple[str, Optional[str], Optional[str]]]]]:
    """Every error of the same alignment as ``score_text``, under the reference line it belongs to: (line index, [(op, reference word, transcript
    word)]) for the lines that have any. An inserted word goes with the line of the reference word before it (the first line at the start)."""

    ref_lines = [normalise(line, numbers_as_digits=numbers_as_digits, aliases=aliases) for line in reference_lines]
    line_of: List[int] = [index for index, line in enumerate(ref_lines) for _w in line]
    steps = align([w for line in ref_lines for w in line], normalise(hypothesis, numbers_as_digits=numbers_as_digits, aliases=aliases))
    found: Dict[int, List[Tuple[str, Optional[str], Optional[str]]]] = {}
    current = 0

    for step in steps:
        if step.ref_index is not None:
            current = line_of[step.ref_index]

        if step.op != "ok":
            found.setdefault(current, []).append((step.op, step.ref, step.hyp))

    return sorted(found.items())


@dataclass
class TermScores:
    by_category: Dict[str, Dict[str, int]]
    terms: Dict[str, Dict[str, int]]


def score_terms(reference_text: str, hypothesis: str, terms: Iterable[Tuple[str, str]], *, aliases: Optional["Aliases"] = None) -> TermScores:
    """``terms`` are (term, category). Per term and per category: in the reference, in the transcript, found, and EXTRA (written but not spoken).
    An accepted spelling of a term counts as the term."""

    ref, hyp = normalise(reference_text, aliases=aliases), normalise(hypothesis, aliases=aliases)
    per_term: Dict[str, Dict[str, int]] = {}
    per_category: Dict[str, Dict[str, int]] = {}

    for term, category in terms:
        words = normalise(term, aliases=aliases)

        if not words or term in per_term:
            continue

        r, h = _count_term(ref, words), _count_term(hyp, words)
        row = {"reference": r, "transcript": h, "found": min(r, h), "extra": max(0, h - r)}
        per_term[term] = row
        total = per_category.setdefault(category, {"reference": 0, "transcript": 0, "found": 0, "extra": 0})

        for key, value in row.items():
            total[key] += value

    return TermScores(by_category=per_category, terms=per_term)


@dataclass(frozen=True)
class RefLine:
    text: str
    role: Optional[str] = None
    start_ms: Optional[int] = None
    end_ms: Optional[int] = None


_TIME = r"(\d+(?::\d{1,2})?(?:\.\d+)?)"
_LINE = re.compile(r"^\s*(?:\[" + _TIME + r"\s*-\s*" + _TIME + r"\]\s*)?(?:(doctor|patient|uncertain|الطبيب|المريض|دكتور|مريض)\s*[:：]\s*)?(.*)$",
                   re.IGNORECASE)
_ROLES = {"doctor": "doctor", "الطبيب": "doctor", "دكتور": "doctor", "patient": "patient", "المريض": "patient", "مريض": "patient",
          "uncertain": "uncertain"}


def _ms(value: Optional[str]) -> Optional[int]:
    if value is None:
        return None

    if ":" in value:
        minutes, seconds = value.split(":", 1)

        return int(round((int(minutes) * 60 + float(seconds)) * 1000))

    return int(round(float(value) * 1000))


def parse_reference(text: str) -> List[RefLine]:
    """The reference file: one utterance per line, ``[mm:ss.s-mm:ss.s] Doctor: words`` -- the times and the role are optional; ``#`` starts a comment."""

    lines: List[RefLine] = []

    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue

        found = _LINE.match(raw)
        start, end, role, words = found.group(1), found.group(2), found.group(3), found.group(4).strip()

        if words:
            lines.append(RefLine(words, _ROLES.get((role or "").casefold(), _ROLES.get(role or "")), _ms(start), _ms(end)))

    return lines


def short_utterances(reference: Sequence[RefLine], transcript: Sequence[Tuple[int, int, str]], *, aliases: Optional["Aliases"] = None
                     ) -> Optional[Dict[str, float]]:
    """For a timed reference: the reference lines shorter than SHORT_MS or of at most SHORT_WORDS words, against the transcript lines overlapping them.
    None when the reference has no times."""

    timed = [line for line in reference if line.start_ms is not None and line.end_ms is not None]

    if not timed:
        return None

    short = [line for line in timed if line.end_ms - line.start_ms < SHORT_MS or len(normalise(line.text, aliases=aliases)) <= SHORT_WORDS]
    words = errors = missed = 0

    for line in short:
        heard = " ".join(text for a, b, text in transcript if min(b, line.end_ms) - max(a, line.start_ms) > 0)
        ref, hyp = normalise(line.text, aliases=aliases), normalise(heard, aliases=aliases)
        steps = align(ref, hyp)
        words += len(ref)
        errors += sum(1 for s in steps if s.op in ("sub", "del"))
        missed += not any(s.op == "ok" for s in steps)

    return {"lines": len(short), "words": words, "word_error_rate": _rate(errors, words) or 0.0, "lines_with_no_word_found": missed}


def attribution_agreement(reference: Sequence[RefLine], transcript: Sequence[Tuple[int, int, Optional[str]]]) -> Optional[Dict[str, object]]:
    """For a timed reference with roles: which local speaker label goes with which role (the role it overlaps most), and how much of the transcript's
    labelled time agrees with that. None without times and roles. The same for every provider of the per-piece route (the labels are local)."""

    timed = [line for line in reference if line.start_ms is not None and line.end_ms is not None and line.role in ("doctor", "patient")]

    if not timed:
        return None

    overlap: Dict[str, Counter] = {}
    unlabelled_ms = 0

    for a, b, label in transcript:
        if label is None:
            unlabelled_ms += b - a
            continue

        for line in timed:
            shared = min(b, line.end_ms) - max(a, line.start_ms)

            if shared > 0:
                overlap.setdefault(label, Counter())[line.role] += shared

    mapping = {label: roles.most_common(1)[0][0] for label, roles in overlap.items()}
    agree = sum(roles[mapping[label]] for label, roles in overlap.items())
    total = sum(sum(roles.values()) for roles in overlap.values())

    return {"label_roles": mapping, "agreement": _rate(agree, total), "unlabelled_seconds": round(unlabelled_ms / 1000, 1)}


NO_ALIASES = Aliases()
DEFAULT = make_aliases(DEFAULT_ALIASES)
