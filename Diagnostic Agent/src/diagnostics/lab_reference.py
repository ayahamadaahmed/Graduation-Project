from __future__ import annotations

import math
import re
from dataclasses import dataclass

from src.diagnostics.lab_names import unit_key
from src.diagnostics.lab_numbers import AMBIGUOUS, parse_lab_number

# A number token as printed on a report. It may contain commas and dots; whether
# it is a usable number is decided by parse_lab_number (never guessed here).
_NUMBER = r"(-?\d[\d.,]*|-?\.\d+)"

# Resolution status of a reference range (Folder 19 P0).
OK = "ok"                      # bounds usable (one or both may be None)
NONE = "none"                  # no reference information at all
AMBIGUOUS_TEXT = "ambiguous"   # printed range has numbers that cannot be read safely
CONFLICT = "conflict"          # numeric fields disagree with the printed range
INVERTED = "inverted"          # min > max
INVALID = "invalid"            # a numeric bound is not a finite number
UNIT_MISMATCH = "unit_mismatch"  # printed range carries a unit that is not the result's unit (Folder 19 P2)

# Tail after the numbers ("0.6 - 1.2 mg/dL"): read as the range's unit only when it holds a letter or "%".
_TAIL = r"(?P<tail>.*?)"
_UPPER_STRICT = ("<", "less than")
_LOWER_STRICT = (">", "greater than")


@dataclass(frozen=True)
class ReferenceResolution:
    reference_min: float | None
    reference_max: float | None
    status: str
    # Folder 19 P2 (D16): "< 5.7" excludes 5.7 itself; "<=", "≤" and "up to" include it.
    min_exclusive: bool = False
    max_exclusive: bool = False

    @property
    def bounds(self) -> tuple[float | None, float | None]:
        return self.reference_min, self.reference_max


def _number(token: str) -> tuple[float | None, bool]:
    """(value, ambiguous) for one printed token."""
    parsed = parse_lab_number(token)
    return parsed.value, parsed.reason == AMBIGUOUS


@dataclass(frozen=True)
class ParsedReference:
    reference_min: float | None
    reference_max: float | None
    status: str
    min_exclusive: bool = False
    max_exclusive: bool = False
    unit: str | None = None


def _unit_of(tail: str) -> tuple[str | None, bool]:
    """(unit, readable) for the text after the numbers."""
    tail = tail.strip()
    if not tail:
        return None, True
    if len(tail) <= 40 and re.search(r"[^\W\d_]|%", tail):
        return tail, True
    return None, False


def parse_reference_detail(reference_text: str | None) -> ParsedReference:
    """
    Parse common laboratory reference-range text, exactly as printed.

        "4 - 11"            -> 4 .. 11
        "0.6 - 1.2 mg/dL"   -> 0.6 .. 1.2, unit "mg/dL" (used only if it is the result's unit)
        "Up to 15", "<= 15", "≤ 15"  -> max 15, 15 itself within the range
        "< 5.7"             -> max 5.7, 5.7 itself OUTSIDE the range (strict)
        ">= 3", "≥ 3"   -> min 3 inclusive;  "> 90" -> min 90 strict

    Ambiguous numbers ("150,000 - 450,000"), inverted ranges and any other wording (for example sex- or age-specific
    text) give no bounds. Nothing is guessed.
    """
    if not reference_text or not isinstance(reference_text, str):
        return ParsedReference(None, None, NONE)

    text = reference_text.strip()

    range_match = re.fullmatch(
        rf"\s*{_NUMBER}\s*(?:-|–|—|to)\s*{_NUMBER}\s*{_TAIL}\s*",
        text,
        re.IGNORECASE,
    )
    if range_match:
        unit, readable = _unit_of(range_match.group("tail"))
        if not readable:
            return ParsedReference(None, None, NONE)
        low, low_ambiguous = _number(range_match.group(1))
        high, high_ambiguous = _number(range_match.group(2))
        if low_ambiguous or high_ambiguous:
            return ParsedReference(None, None, AMBIGUOUS_TEXT)
        if low is None or high is None:
            return ParsedReference(None, None, NONE)
        if low > high:
            return ParsedReference(None, None, INVERTED)
        return ParsedReference(low, high, OK, unit=unit)

    upper_match = re.fullmatch(
        rf"\s*(up\s+to|<=|=<|≤|<|less\s+than)\s*{_NUMBER}\s*{_TAIL}\s*",
        text,
        re.IGNORECASE,
    )
    if upper_match:
        unit, readable = _unit_of(upper_match.group("tail"))
        high, ambiguous = _number(upper_match.group(2))
        if not readable or high is None:
            return ParsedReference(None, None, NONE)
        if ambiguous:
            return ParsedReference(None, None, AMBIGUOUS_TEXT)
        strict = " ".join(upper_match.group(1).lower().split()) in _UPPER_STRICT
        return ParsedReference(None, high, OK, max_exclusive=strict, unit=unit)

    lower_match = re.fullmatch(
        rf"\s*(>=|=>|≥|>|greater\s+than)\s*{_NUMBER}\s*{_TAIL}\s*",
        text,
        re.IGNORECASE,
    )
    if lower_match:
        unit, readable = _unit_of(lower_match.group("tail"))
        low, ambiguous = _number(lower_match.group(2))
        if not readable or low is None:
            return ParsedReference(None, None, NONE)
        if ambiguous:
            return ParsedReference(None, None, AMBIGUOUS_TEXT)
        strict = " ".join(lower_match.group(1).lower().split()) in _LOWER_STRICT
        return ParsedReference(low, None, OK, min_exclusive=strict, unit=unit)

    return ParsedReference(None, None, NONE)


def parse_reference(
    reference_text: str | None,
) -> tuple[float | None, float | None, str]:
    """(min, max, status) of the printed range; see parse_reference_detail."""
    parsed = parse_reference_detail(reference_text)
    return parsed.reference_min, parsed.reference_max, parsed.status


def parse_reference_text(
    reference_text: str | None,
) -> tuple[float | None, float | None]:
    low, high, _ = parse_reference(reference_text)
    return low, high


def _same(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def resolve_reference(
    reference_min: float | None,
    reference_max: float | None,
    reference_text: str | None,
    unit: str | None = None,
) -> ReferenceResolution:
    """
    Combine the numeric bounds and the printed range of ONE result row.

    - A numeric bound that is not a finite number            -> no bounds (invalid)
    - Numeric bound and printed bound on the same side differ -> no bounds (conflict)
    - min > max after combining                               -> no bounds (inverted)
    - Printed range with a unit that is not `unit` (the result's) -> no bounds (unit_mismatch; P2)
    - Otherwise each side takes the numeric bound, else the printed one. A side is strict ("<", ">") only when its
      bound is the printed one.
    No bound is ever invented: missing stays missing.
    """
    for bound in (reference_min, reference_max):
        if bound is not None and not parse_lab_number(bound).ok:
            return ReferenceResolution(None, None, INVALID)

    parsed = parse_reference_detail(reference_text)
    parsed_min, parsed_max, text_status = parsed.reference_min, parsed.reference_max, parsed.status

    if parsed.unit is not None and unit_key(parsed.unit) != unit_key(unit):
        return ReferenceResolution(None, None, UNIT_MISMATCH)

    if (
        reference_min is not None
        and parsed_min is not None
        and not _same(float(reference_min), parsed_min)
    ) or (
        reference_max is not None
        and parsed_max is not None
        and not _same(float(reference_max), parsed_max)
    ):
        return ReferenceResolution(None, None, CONFLICT)

    resolved_min = (
        float(reference_min)
        if reference_min is not None
        else parsed_min
    )
    resolved_max = (
        float(reference_max)
        if reference_max is not None
        else parsed_max
    )

    if resolved_min is None and resolved_max is None:
        status = text_status if text_status in (AMBIGUOUS_TEXT, INVERTED) else NONE
        return ReferenceResolution(None, None, status)

    if (
        resolved_min is not None
        and resolved_max is not None
        and resolved_min > resolved_max
    ):
        return ReferenceResolution(None, None, INVERTED)

    return ReferenceResolution(
        resolved_min,
        resolved_max,
        OK,
        min_exclusive=parsed.min_exclusive and parsed_min is not None and resolved_min is not None,
        max_exclusive=parsed.max_exclusive and parsed_max is not None and resolved_max is not None,
    )


def resolve_reference_bounds(
    reference_min: float | None,
    reference_max: float | None,
    reference_text: str | None,
    unit: str | None = None,
) -> tuple[float | None, float | None]:
    return resolve_reference(
        reference_min,
        reference_max,
        reference_text,
        unit,
    ).bounds
