"""Combining the chart with the context of a request, and checking a note against a newer chart. Pure functions.

Policy (the same as for any clinical context): the chart can raise a flag about a note, it can never write a statement
into one. It only reaches the validator, as the lists of known allergies and medications.
"""

from __future__ import annotations

from collections import Counter

from pydantic import ValidationError

from medscribe.domain.consultation import ClinicalContext
from medscribe.domain.enums import ErrorCode, FlagSeverity
from medscribe.domain.errors import WorkflowError
from medscribe.domain.validation import ValidationReport
from medscribe.ports.chart_context import ChartSnapshot, unique_entries

_UNUSABLE = "The chart has more entries, or longer entries, than can be checked."


def merge_context(
    base: ClinicalContext | None, snapshot: ChartSnapshot, *, chart_first: bool = False
) -> ClinicalContext:
    """The union of ``base`` and the chart. Nothing is dropped from either; duplicates (ignoring case) are kept once.

    ``chart_first`` puts the chart's entries ahead of the base entries (used when a note is first generated; later
    checks keep the stored order so the same note produces the same flag text).
    """

    own_medications = list(base.known_medications) if base else []
    own_allergies = list(base.known_allergies) if base else []

    if chart_first:
        medications = [*snapshot.medications, *own_medications]
        allergies = [*snapshot.allergies, *own_allergies]
    else:
        medications = [*own_medications, *snapshot.medications]
        allergies = [*own_allergies, *snapshot.allergies]

    try:
        return ClinicalContext(
            free_text=base.free_text if base else None,
            known_medications=list(unique_entries(medications)),
            known_allergies=list(unique_entries(allergies)),
        )
    except ValidationError:
        # the model hides its input, so nothing from the chart is echoed
        raise WorkflowError(ErrorCode.CHART_UNAVAILABLE, _UNUSABLE) from None


def blocking_signatures(report: ValidationReport) -> Counter:
    """How many blocking flags of each kind a report has, kind = (type, item).

    Flag ids are positions in the report, so they cannot be compared between two validations; the type and the item can.
    Counting (not just listing) means a second blocking flag on an item that already had one is noticed.
    """

    return Counter((flag.type, flag.item_id) for flag in report.flags if flag.severity is FlagSeverity.BLOCKING)


def new_blocking_flags(stored: ValidationReport, fresh: ValidationReport) -> int:
    """How many blocking flags the fresh validation has that the stored one did not."""

    return sum((blocking_signatures(fresh) - blocking_signatures(stored)).values())
