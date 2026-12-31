from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from src.diagnostics.lab_image_extractor import (
    ExtractedLabReport,
    normalize_document_type,
)
from src.diagnostics.lab_numbers import (
    is_finite_number,
)
from src.diagnostics.pathology_processor import (
    PathologyProcessorResult,
    PathologyValueTrace,
)


class PathologyPersistenceContractError(
    RuntimeError
):
    pass


class NoLabResultsError(
    PathologyPersistenceContractError
):
    """The extraction found no laboratory result rows (Folder 19 P0)."""


class PathologyResultNotPersistableError(
    PathologyPersistenceContractError
):
    """
    A result cannot be stored by the Backend without changing it
    (Folder 19 P0). Nothing is truncated or rounded: the whole response
    is rejected. `problems` lists result index, field and reason only,
    never the rejected text or value.
    """

    def __init__(
        self,
        problems: list[dict],
    ) -> None:
        super().__init__(
            "Pathology result cannot be persisted safely: "
            + "; ".join(
                f"result {p['result_index']} {p['field']} {p['reason']}"
                for p in problems
            )
        )
        self.problems = problems


# Limits of the Backend's PathologyResultPersistenceItem / PathologyPersistenceRequest
# and of the lab_results columns (Numeric(18, 6)).
TEXT_LIMITS = {
    "raw_name": 200,
    "canonical_name": 100,
    "unit": 50,
    "reference_text": 200,
}
DOCUMENT_TYPE_LIMIT = 50
PANELS = {"cbc", "glycemic", "renal", "liver", "lipid"}
FLAGS = {"low", "normal", "high", "unknown"}
MAPPING_STATUSES = {"mapped", "unmapped", "unreadable"}
NUMBER_FIELDS = ("value", "reference_min", "reference_max")
MAX_ABS_NUMBER = Decimal("1e12")        # Numeric(18, 6): 12 integer digits
MAX_DECIMAL_PLACES = 6


@dataclass(frozen=True)
class PathologyPersistenceResult:
    schema_version: str
    document_type: str | None
    unreadable_fields: list[str]
    results: list[dict]


def _number_problem(value: object) -> str | None:
    if value is None:
        return None
    if not is_finite_number(value):
        return "not_a_finite_number"
    number = Decimal(repr(float(value)))
    if abs(number) >= MAX_ABS_NUMBER:
        return "out_of_range"
    if number.as_tuple().exponent < -MAX_DECIMAL_PLACES:
        return "more_than_6_decimal_places"
    return None


def persistence_problems(
    rows: list[dict],
    document_type: str | None,
) -> list[dict]:
    """Every reason the Backend could not store these rows exactly as they are."""
    problems: list[dict] = []

    def add(index, field, reason, limit=None):
        problem = {"result_index": index, "field": field, "reason": reason}
        if limit is not None:
            problem["limit"] = limit
        problems.append(problem)

    if document_type is not None and len(document_type) > DOCUMENT_TYPE_LIMIT:
        add(None, "document_type", "too_long", DOCUMENT_TYPE_LIMIT)

    for row in rows:
        index = row["result_index"]
        raw_name = row.get("raw_name")
        if not isinstance(raw_name, str) or not raw_name.strip():
            add(index, "raw_name", "empty")
        for field, limit in TEXT_LIMITS.items():
            text = row.get(field)
            if text is not None and not isinstance(text, str):
                add(index, field, "not_text")
            elif text is not None and len(text) > limit:
                add(index, field, "too_long", limit)
        if row.get("panel") is not None and row["panel"] not in PANELS:
            add(index, "panel", "not_allowed")
        if row.get("flag") not in FLAGS:
            add(index, "flag", "not_allowed")
        if row.get("mapping_status") not in MAPPING_STATUSES:
            add(index, "mapping_status", "not_allowed")
        for field in NUMBER_FIELDS:
            reason = _number_problem(row.get(field))
            if reason:
                add(index, field, reason)
        if row.get("flag") != "unknown" and row.get("value") is None:
            add(index, "flag", "flag_without_value")

    return problems


class PathologyPersistenceContractBuilder:
    """
    Converts trusted deterministic pathology output
    into a JSON-safe persistence contract.

    Responsibilities:
    - preserve original report result order (matched by result_index)
    - preserve raw extracted values
    - preserve normalized names/panels
    - preserve analyzer-produced flags
    - refuse output the Backend cannot store unchanged (no truncation)
    - do NOT normalize names again
    - do NOT recalculate flags
    - do NOT diagnose
    """

    SCHEMA_VERSION = "1.0"

    def build(
        self,
        *,
        report: ExtractedLabReport,
        processing: PathologyProcessorResult,
    ) -> PathologyPersistenceResult:
        if not report.results:
            raise NoLabResultsError(
                "The report contains no laboratory results."
            )

        traces_by_index: dict[int, PathologyValueTrace] = {}

        for trace in processing.value_traces:
            index = getattr(trace, "result_index", None)
            if index is None:
                raise PathologyPersistenceContractError(
                    "Pathology trace has no result index."
                )
            if index in traces_by_index:
                raise PathologyPersistenceContractError(
                    f"More than one pathology trace for result {index}."
                )
            traces_by_index[index] = trace

        persistence_results: list[dict] = []

        for result_index, extracted in enumerate(report.results):
            trace = traces_by_index.pop(result_index, None)

            if trace is None:
                raise PathologyPersistenceContractError(
                    "Missing pathology trace for extracted "
                    f"result {result_index}."
                )

            if trace.raw_name != extracted.raw_name:
                raise PathologyPersistenceContractError(
                    f"Pathology trace {result_index} does not "
                    "belong to the extracted result."
                )

            persistence_results.append(
                {
                    "result_index": result_index,
                    "panel": trace.panel,
                    "raw_name": trace.raw_name,
                    "canonical_name": trace.canonical_name,
                    "value": trace.value,
                    "unit": trace.unit,
                    "reference_min": trace.reference_min,
                    "reference_max": trace.reference_max,
                    "reference_text": trace.reference_text,
                    "flag": trace.flag,
                    "mapping_status": trace.mapping_status,
                }
            )

        # Every trace must have been consumed exactly once.
        if traces_by_index:
            raise PathologyPersistenceContractError(
                "Pathology processing produced "
                "unmatched persistence traces."
            )

        document_type = normalize_document_type(
            report.document_type
        )

        problems = persistence_problems(
            persistence_results,
            document_type,
        )
        if problems:
            raise PathologyResultNotPersistableError(
                problems
            )

        return PathologyPersistenceResult(
            schema_version=self.SCHEMA_VERSION,
            document_type=document_type,
            unreadable_fields=[
                str(item)
                for item in report.unreadable_fields
            ],
            results=persistence_results,
        )
