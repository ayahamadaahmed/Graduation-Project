from __future__ import annotations

from dataclasses import dataclass

from src.diagnostics.lab_image_extractor import (
    ExtractedLabValue,
)

from src.diagnostics.lab_names import build_alias_lookup, clean_test_name
from src.diagnostics.lab_reference import resolve_reference


RENAL_NAME_ALIASES = {
    # Creatinine
    "creatinine": "creatinine",
    "serum creatinine": "creatinine",
    "s creatinine": "creatinine",
    "s. creatinine": "creatinine",
    "creat": "creatinine",

    # eGFR
    "egfr": "egfr",
    "e gfr": "egfr",
    "estimated gfr": "egfr",
    "estimated glomerular filtration rate": "egfr",
    "glomerular filtration rate": "egfr",

    # BUN
    "bun": "bun",
    "blood urea nitrogen": "bun",
    "blood urea nitrogen bun": "bun",

    # Urea
    "urea": "urea",
    "serum urea": "urea",
    "blood urea": "urea",
}

# Folder 19 P2 (D15): one cleaner for the report name and the alias keys of every panel.
_RENAL_LOOKUP = build_alias_lookup(RENAL_NAME_ALIASES, "renal")


@dataclass(frozen=True)
class NormalizedRenalValue:
    name: str
    raw_name: str
    value: float | None
    unit: str | None

    reference_min: float | None
    reference_max: float | None
    reference_text: str | None
    reference_min_exclusive: bool = False
    reference_max_exclusive: bool = False


def normalize_renal_name(
    raw_name: str,
) -> str | None:

    return _RENAL_LOOKUP.get(
        clean_test_name(raw_name)
    )


def normalize_renal_result(
    result: ExtractedLabValue,
) -> NormalizedRenalValue | None:

    normalized_name = normalize_renal_name(
        result.raw_name
    )

    if normalized_name is None:
        return None

    reference = resolve_reference(
        result.reference_min,
        result.reference_max,
        result.reference_text,
        result.unit,
    )

    return NormalizedRenalValue(
        name=normalized_name,
        raw_name=result.raw_name,
        value=result.value,
        unit=result.unit,
        reference_min=reference.reference_min,
        reference_max=reference.reference_max,
        reference_text=result.reference_text,
        reference_min_exclusive=reference.min_exclusive,
        reference_max_exclusive=reference.max_exclusive,
    )


def normalize_renal_results(
    results: list[ExtractedLabValue],
) -> list[NormalizedRenalValue]:

    normalized = []

    for result in results:
        item = normalize_renal_result(
            result
        )

        if item is not None:
            normalized.append(item)

    return normalized


def find_unmapped_renal_results(
    results: list[ExtractedLabValue],
) -> list[ExtractedLabValue]:

    return [
        result
        for result in results
        if normalize_renal_name(
            result.raw_name
        )
        is None
    ]