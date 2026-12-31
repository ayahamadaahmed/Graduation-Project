"""The one text normalization of the booking agent (Arabic / English), for MATCHING, never for display.

Only orthographic differences are removed, the ones a patient's keyboard makes: diacritics and tatweel, the alef forms (أ إ آ ٱ -> ا),
alef maqsura -> ya, ta marbuta -> ha, Persian keyboard letters (ک ی ھ), Arabic-Indic and Persian digits, letter case and punctuation.
"عبد" is joined to the name that follows it ("عبد الرحمن" = "عبدالرحمن"). key() also drops the article "ال" at the start of a word of
more than four letters ("الباطنة" / "باطنه"). Nothing is stemmed or translated: "جراحة القلب" stays different from "أمراض القلب"; meaning
is the lexicon's job, with its own guards.

The digit table is shared: the date, time and national-ID resolvers use ASCII_DIGITS instead of keeping their own copy.
"""
from __future__ import annotations

import re
import unicodedata

_MARKS = re.compile("[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")      # tashkeel, small Quranic marks, tatweel
_LETTERS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي",
                          "ک": "ك", "ی": "ي", "ې": "ي", "ھ": "ه", "ہ": "ه", "ۀ": "ه"})
ASCII_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_PUNCT = re.compile(r"[^\w\s]|_")
_ABD = re.compile(r"(?<![^\s])عبد\s+(?=\S)")                # "عبد الرحمن" -> "عبدالرحمن"
# an Egyptian spelling or pronunciation variant that is one letter for another; used ONLY to compare approximately
_PHONETIC = str.maketrans({"ث": "س", "ذ": "ز", "ظ": "ز", "ص": "س", "ض": "د", "ط": "ت", "ق": "ك"})


def to_ascii_digits(text) -> str:
    """Arabic-Indic and Persian digits written as 0-9."""
    return str(text or "").translate(ASCII_DIGITS)


def normalize(text) -> str:
    """Comparison form: orthographic variants unified, casefolded, punctuation as spaces, single spaces."""
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = _MARKS.sub("", value).translate(_LETTERS).translate(ASCII_DIGITS).casefold()
    value = " ".join(_PUNCT.sub(" ", value).split())
    return _ABD.sub("عبد", value)


def _bare(word: str) -> str:
    return word[2:] if word.startswith("ال") and len(word) > 4 else word


def tokens(text) -> list[str]:
    """normalize() words, each without a leading article."""
    return [_bare(w) for w in normalize(text).split()]


def key(text) -> str:
    return " ".join(tokens(text))


def phonetic(text) -> str:
    """key() with letters that are said alike written alike, doubled letters collapsed: for approximate comparison only."""
    return re.sub(r"(.)\1+", r"\1", key(text).translate(_PHONETIC))
