"""Text checks for patient instructions. Pure functions: no model, no I/O.

Two jobs.

**Fidelity** (``fidelity_ok``). A patient-friendly wording of a clinician's sentence may change how it is said but never what it says. Nothing here can
judge meaning, least of all in Arabic, so the guard is deliberately narrow and conservative. It checks the two things that can be checked by code
and that hurt a patient most when they drift:

* every NUMBER (a dose, a count of days or weeks, a time) is the same, the same number of times, with Arabic-Indic digits read as ordinary digits;
* every Latin-script WORD of the new text is either a word of the original or an ordinary plain-language word from ``PLAIN_WORDS``. A drug name
  that is not in the original therefore cannot appear. Quantity and frequency words (once, twice, two, daily...) are NOT on the list, so they
  can be kept but never introduced or swapped.

It cannot see an Arabic word that changes the meaning, and it cannot tell that "after food" was turned into "before food" (both are on the list).
That is why a wording written by a model is never trusted on this check alone: the doctor must confirm each one, with the original beside it.

**Language and timing hints** (``text_language``, ``mentions_timing``). Used only to point out, for the doctor, lines that may be missing or in
another language than the document. They never change a line.
"""

from __future__ import annotations

import re

# Arabic-Indic and Eastern Arabic-Indic digits read as 0-9; the Arabic decimal separator as a point and the Arabic thousands separator as a comma
# (so "1,000" and "1000" differ, which is the safe direction).
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*[A-Za-z]")
_ARABIC_LETTER = re.compile("[\u0621-\u064a\u066e-\u066f\u0671-\u06d5\u06a0-\u06bf\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")

# Plain-language words a rewording may add to an English sentence. Deliberately small: no drug, no quantity (one, two, half...), no frequency
# (daily, twice, hourly...), no body part, no condition. Anything else that is not in the original is refused, and the original is kept.
PLAIN_WORDS = frozenset("""
a an the and or but so then also please
you your yours we our us it its this that these those there here
is are was were be been being do does did can could should would will may might must have has had
to of in on at by for from with without about after before during until while as if when than into onto up down out over under again
not no yes only just more less most least much many some any each every other another same new
take takes taking use uses using keep keeps keeping stop stops stopping start starts starting continue continues continuing
come comes back go goes visit see call contact tell ask ring return book make get got give given check checks checking
doctor doctors clinic clinics hospital nurse pharmacist appointment appointments visit visits review reviews follow follow-up
food meal meals water drink drinking eat eating mouth morning evening night bedtime day days week weeks month months hour hours minute minutes
medicine medicines medication medications tablet tablets pill pills capsule capsules dose doses
test tests result results blood sample samples
worse better problem problems symptom symptoms pain feel feeling
need needs needed want wants safe well soon later early late
how what which who why where time times
""".split())


def normalise_digits(text: str) -> str:
    return text.translate(_DIGITS)


def numbers_of(text: str) -> list[str]:
    """Every number in the text, as written in ordinary digits, sorted (so their order in the sentence does not matter, their count does)."""

    return sorted(n.replace(",", ".") for n in _NUMBER.findall(normalise_digits(text)))


def latin_words_of(text: str) -> set[str]:
    return {w.lower() for w in _LATIN_WORD.findall(text)}


def fidelity_ok(source: str, new: str) -> bool:
    """True when ``new`` keeps every number of ``source`` (same count) and adds no Latin-script word that is neither in ``source`` nor in
    ``PLAIN_WORDS``. See the module text for what this does and does not prove."""

    if numbers_of(source) != numbers_of(new):
        return False

    return latin_words_of(new) <= (latin_words_of(source) | PLAIN_WORDS)


def text_language(text: str) -> str | None:
    """``"ar"`` when Arabic letters outnumber Latin letters, ``"en"`` when Latin letters outnumber Arabic letters, otherwise ``None`` (digits
    only, or no clear majority)."""

    arabic = len(_ARABIC_LETTER.findall(text))
    latin = len(_LATIN_LETTER.findall(text))

    if arabic > latin:
        return "ar"

    if latin > arabic:
        return "en"

    return None


_TIMING_WORDS = (
    "today", "tomorrow", "tonight", "week", "weeks", "month", "months", "day", "days", "year", "years", "hour", "hours", "morning", "evening",
    "daily", "weekly", "monthly", "next", "after",
    "اليوم", "غدا", "غدًا", "بكرة", "أسبوع", "اسبوع", "أسابيع", "اسابيع", "شهر", "أشهر", "اشهر", "شهور", "يوم", "أيام", "ايام", "سنة", "عام", "ساعة",
    "ساعات", "أسبوعين", "اسبوعين", "يومين", "شهرين", "ساعتين", "سنتين", "صباح", "مساء", "يوميا", "يومياً", "أسبوعيا", "شهريا",
)


def mentions_timing(text: str) -> bool:
    """True when the text has a digit or a common word for a time. A hint for the doctor only: 'no timing found' asks the doctor to look, it
    does not say the sentence is wrong."""

    if _NUMBER.search(normalise_digits(text)):
        return True

    lowered = text.lower()
    tokens = set(re.findall("[a-z]+|[\u0621-\u0652]+", lowered))

    return any(w in tokens for w in _TIMING_WORDS)
