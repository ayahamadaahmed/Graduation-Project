from __future__ import annotations

import math
import re
from dataclasses import dataclass

# Folder 19 P0: one strict parser for every number that comes from a lab report
# (values and reference bounds). It never guesses: anything that is not plain,
# finite and unambiguous becomes "no number" together with a reason code, so the
# finding stays unknown instead of being shown with an invented value.
#
#   accepted   12   12.5   -0.4   .5   4,5 (decimal comma, cannot be thousands)
#   rejected   "250,000" "1,234" (comma could be a thousands separator or a decimal)
#              "1,234.5" "1.234,5" (two different separators)
#              NaN, inf, booleans, "<5", "12 H", "positive", "1e3", lists, objects

_MINUS = "\u2212"
_PLAIN = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)")
_THOUSANDS_LIKE = re.compile(r"[+-]?\d{1,3}(?:,\d{3})+")
_DECIMAL_COMMA = re.compile(r"[+-]?\d+,\d+")
_NON_FINITE_WORDS = {"nan", "inf", "infinity"}

MISSING = "missing"
BOOLEAN = "boolean"
NON_FINITE = "non_finite"
AMBIGUOUS = "ambiguous_number_format"
NOT_PLAIN = "not_a_plain_number"
UNSUPPORTED = "unsupported_type"


@dataclass(frozen=True)
class ParsedNumber:
    value: float | None
    reason: str | None = None          # None when value is a usable number

    @property
    def ok(self) -> bool:
        return self.value is not None


def _finite(number: float) -> ParsedNumber:
    if math.isfinite(number):
        return ParsedNumber(float(number))
    return ParsedNumber(None, NON_FINITE)


def parse_lab_number(raw: object) -> ParsedNumber:
    if raw is None:
        return ParsedNumber(None, MISSING)
    if isinstance(raw, bool):
        return ParsedNumber(None, BOOLEAN)
    if isinstance(raw, int):
        try:
            return _finite(float(raw))
        except OverflowError:
            return ParsedNumber(None, NON_FINITE)
    if isinstance(raw, float):
        return _finite(raw)
    if not isinstance(raw, str):
        return ParsedNumber(None, UNSUPPORTED)
    text = raw.strip().replace(_MINUS, "-")
    if not text:
        return ParsedNumber(None, MISSING)
    if text.lower().lstrip("+-") in _NON_FINITE_WORDS:
        return ParsedNumber(None, NON_FINITE)
    if _PLAIN.fullmatch(text):
        return _finite(float(text))
    if "," in text and "." in text:
        return ParsedNumber(None, AMBIGUOUS)
    if _THOUSANDS_LIKE.fullmatch(text):
        return ParsedNumber(None, AMBIGUOUS)
    if _DECIMAL_COMMA.fullmatch(text):
        return _finite(float(text.replace(",", ".")))
    return ParsedNumber(None, NOT_PLAIN)


def is_finite_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )
