from __future__ import annotations

from dataclasses import dataclass

from src.diagnostics.lab_image_extractor import (
    ExtractedLabValue,
)

from src.diagnostics.lab_names import build_alias_lookup, clean_test_name
from src.diagnostics.lab_reference import resolve_reference

LIVER_NAME_ALIASES = {
    # ALT
    "alt": "alt",
    "sgpt": "alt",
    "sgpt alt": "alt",
    "alanine aminotransferase": "alt",
    "alanine transaminase": "alt",

    # AST
    "ast": "ast",
    "sgot": "ast",
    "sgot ast": "ast",
    "aspartate aminotransferase": "ast",
    "aspartate transaminase": "ast",

    # ALP
    "alp": "alp",
    "alkaline phosphatase": "alp",
    "alk phosphatase": "alp",
    "serum alkaline phosphatase": "alp",

    # Total bilirubin
    "total bilirubin": "total_bilirubin",
    "bilirubin total": "total_bilirubin",
    "serum bilirubin total": "total_bilirubin",
    "t bilirubin": "total_bilirubin",
    "t. bilirubin": "total_bilirubin",

    # Albumin
    "albumin": "albumin",
    "serum albumin": "albumin",

    # Direct bilirubin
    "direct bilirubin": "direct_bilirubin",
    "bilirubin direct": "direct_bilirubin",
    "serum bilirubin direct": "direct_bilirubin",

    # Indirect bilirubin
    "indirect bilirubin": "indirect_bilirubin",
    "bilirubin indirect": "indirect_bilirubin",
    "serum bilirubin indirect": "indirect_bilirubin",

    # Total protein
    "total protein": "total_protein",
    "serum protein": "total_protein",
    "serum total protein": "total_protein",

    # Globulin
    "globulin": "globulin",
    "serum globulin": "globulin",

    # Albumin / Globulin ratio
    "a/g ratio": "ag_ratio",
    "a g ratio": "ag_ratio",
    "albumin globulin ratio": "ag_ratio",
}

# Folder 19 P2 (D15): one cleaner for the report name and the alias keys of every panel.
_LIVER_LOOKUP = build_alias_lookup(LIVER_NAME_ALIASES, "liver")

@dataclass(frozen=True)
class NormalizedLiverValue:
    name: str
    raw_name: str
    value: float | None
    unit: str | None

    reference_min: float | None
    reference_max: float | None
    reference_text: str | None
    reference_min_exclusive: bool = False
    reference_max_exclusive: bool = False


def normalize_liver_name(
    raw_name: str,
) -> str | None:

    return _LIVER_LOOKUP.get(
        clean_test_name(raw_name)
    )


def normalize_liver_result(
    result: ExtractedLabValue,
) -> NormalizedLiverValue | None:

    normalized_name = normalize_liver_name(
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

    return NormalizedLiverValue(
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


def normalize_liver_results(
    results: list[ExtractedLabValue],
) -> list[NormalizedLiverValue]:

    normalized = []

    for result in results:
        item = normalize_liver_result(
            result
        )

        if item is not None:
            normalized.append(item)

    return normalized


def find_unmapped_liver_results(
    results: list[ExtractedLabValue],
) -> list[ExtractedLabValue]:

    return [
        result
        for result in results
        if normalize_liver_name(
            result.raw_name
        )
        is None
    ]