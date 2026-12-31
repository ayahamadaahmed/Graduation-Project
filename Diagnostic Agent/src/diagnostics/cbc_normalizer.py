from __future__ import annotations

from dataclasses import dataclass

from src.diagnostics.lab_image_extractor import ExtractedLabValue
from src.diagnostics.lab_names import build_alias_lookup, clean_test_name, unit_key
from src.diagnostics.lab_reference import resolve_reference

CBC_NAME_ALIASES = {
    # Hemoglobin
    "hgb": "hemoglobin",
    "hb": "hemoglobin",
    "hemoglobin": "hemoglobin",
    "haemoglobin": "hemoglobin",

    # Red blood cells
    "rbc": "rbc",
    "rbc count": "rbc",
    "red blood cells": "rbc",

    # Hematocrit
    "hct": "hematocrit",
    "hematocrit": "hematocrit",
    "haematocrit": "hematocrit",

    # Red cell indices
    "mcv": "mcv",
    "mch": "mch",
    "mchc": "mchc",
    "rdw": "rdw",
    "rdw-cv": "rdw_cv",
    "rdw cv": "rdw_cv",
    "rdw-sd": "rdw_sd",
    "rdw sd": "rdw_sd",

    # White blood cells
    "wbc": "wbc",
    "wbc count": "wbc",
    "white blood cells": "wbc",

    # Platelets
    "plt": "platelets",
    "platelet": "platelets",
    "platelets": "platelets",
    "platelet count": "platelets",

    # Differential
    "neu%": "neutrophils_percent",
    "neutrophils%": "neutrophils_percent",
    "neutrophils": "neutrophils_percent",

    "lym%": "lymphocytes_percent",
    "lymphocytes%": "lymphocytes_percent",

    "mon%": "monocytes_percent",
    "monocytes%": "monocytes_percent",

    "eos%": "eosinophils_percent",
    "eosinophils%": "eosinophils_percent",

    "bas%": "basophils_percent",
    "basophils%": "basophils_percent",

    "lym#": "lymphocytes_absolute",
    "gra#": "granulocytes_absolute",
    "gran#": "granulocytes_absolute",
    "gram#": "granulocytes_absolute",

    # ESR
    "esr": "esr",
}

# Folder 19 P2 (D15): one cleaner for the report name and the alias keys of every panel.
_CBC_LOOKUP = build_alias_lookup(CBC_NAME_ALIASES, "cbc")




@dataclass(frozen=True)
class NormalizedLabValue:
    name: str
    raw_name: str
    value: float | None
    unit: str | None
    reference_min: float | None
    reference_max: float | None
    reference_text: str | None
    reference_min_exclusive: bool = False
    reference_max_exclusive: bool = False


def normalize_test_name(
    raw_name: str,
) -> str | None:

    return _CBC_LOOKUP.get(
        clean_test_name(raw_name)
    )


def unit_fits_cbc_name(
    canonical_name: str,
    raw_name: str,
    unit: str | None,
) -> bool:
    """
    Folder 19 P2 (D15): a differential percentage ("Neutrophils") is mapped only when it is reported in %, or, with
    no unit printed, when the name itself says "%". An absolute count ("LYM#") is never mapped when reported in %.
    Anything else stays unmapped, so its flag stays unknown.
    """
    key = unit_key(unit)
    if canonical_name.endswith("_percent"):
        return key == "%" if key is not None else "%" in clean_test_name(raw_name)
    if canonical_name.endswith("_absolute"):
        return key != "%"
    return True


def normalize_cbc_result(
    result: ExtractedLabValue,
) -> NormalizedLabValue | None:

    normalized_name = normalize_test_name(
        result.raw_name
    )

    if normalized_name is None:
        return None

    if not unit_fits_cbc_name(normalized_name, result.raw_name, result.unit):
        return None

    reference = resolve_reference(
        result.reference_min,
        result.reference_max,
        result.reference_text,
        result.unit,
    )

    return NormalizedLabValue(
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


def normalize_cbc_results(
    results: list[ExtractedLabValue],
) -> list[NormalizedLabValue]:

    normalized = []

    for result in results:
        item = normalize_cbc_result(
            result
        )

        if item is not None:
            normalized.append(item)

    return normalized

def find_unmapped_cbc_results(
    results: list[ExtractedLabValue],
) -> list[ExtractedLabValue]:

    unmapped = []

    for result in results:
        if normalize_test_name(result.raw_name) is None:
            unmapped.append(result)

    return unmapped