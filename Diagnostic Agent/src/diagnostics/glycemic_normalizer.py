from __future__ import annotations

import re
from dataclasses import dataclass

from src.diagnostics.lab_image_extractor import (
    ExtractedLabValue,
)

from src.diagnostics.lab_names import build_alias_lookup, clean_test_name
from src.diagnostics.lab_reference import resolve_reference


GLYCEMIC_NAME_ALIASES = {
    # Fasting glucose
    "fbs": "fasting_glucose",
    "fbg": "fasting_glucose",
    "fasting glucose": "fasting_glucose",
    "fasting blood glucose": "fasting_glucose",
    "fasting blood sugar": "fasting_glucose",
    "fasting plasma glucose": "fasting_glucose",
    "fpg": "fasting_glucose",

    # Random glucose
    "rbs": "random_glucose",
    "rbg": "random_glucose",
    "random glucose": "random_glucose",
    "random blood glucose": "random_glucose",
    "random blood sugar": "random_glucose",

    # Generic glucose
    "glucose": "glucose",
    "blood glucose": "glucose",
    "blood sugar": "glucose",
    "serum glucose": "glucose",

    # HbA1c
    "hba1c": "hba1c",
    "hb a1c": "hba1c",
    "a1c": "hba1c",

    "hemoglobin a1c": "hba1c",
    "haemoglobin a1c": "hba1c",

    "glycated hemoglobin": "hba1c",
    "glycated haemoglobin": "hba1c",

    "glycosylated hemoglobin": "hba1c",
    "glycosylated haemoglobin": "hba1c",
}

# Folder 19 P2 (D15): one cleaner for the report name and the alias keys of every panel.
_GLYCEMIC_LOOKUP = build_alias_lookup(GLYCEMIC_NAME_ALIASES, "glycemic")

# HbA1c is printed in many ways ("HbA1c %", "Hemoglobin A1c (HbA1c)", "HbA1C - Whole Blood", "Glyco Hb (A1c)", "HGBA1C", "السكر التراكمي"), and "1" is
# often read as "I" or "l". Every word of the name must be one of these; anything else stays unmapped. The IFCC result (mmol/mol) is another scale:
# it is never mapped to the percentage.
_HBA1C_CORE = re.compile(r"(?:h(?:a)?emoglobin|hgb|hb)? ?a ?[1il] ?c")
_HBA1C_WORDS = frozenset({"glycated", "glycosylated", "glycosilated", "glyco", "glycohemoglobin", "glycohaemoglobin", "hemoglobin", "haemoglobin", "hb", "hgb", "ngsp", "dcct", "hplc",
                          "whole", "blood", "edta", "level", "test", "by", "%"})
_HBA1C_ARABIC = frozenset({"السكر التراكمي", "سكر تراكمي", "الهيموجلوبين السكري", "هيموجلوبين سكري", "الهيموجلوبين الجليكوزيلاتي", "تحليل السكر التراكمي"})


def _is_hba1c(cleaned: str) -> bool:
    text = " ".join(cleaned.replace("%", " % ").replace(",", " ").replace("/", " ").split())
    if text in _HBA1C_ARABIC:
        return True
    rest, found = _HBA1C_CORE.subn(" ", text)
    words = rest.split()
    return (found > 0 or "glycohemoglobin" in words or "glycohaemoglobin" in words) and all(word in _HBA1C_WORDS for word in words)


@dataclass(frozen=True)
class NormalizedGlycemicValue:
    name: str
    raw_name: str
    value: float | None
    unit: str | None

    reference_min: float | None
    reference_max: float | None
    reference_text: str | None
    reference_min_exclusive: bool = False
    reference_max_exclusive: bool = False


def normalize_glycemic_name(
    raw_name: str,
) -> str | None:

    cleaned = clean_test_name(raw_name)
    return _GLYCEMIC_LOOKUP.get(cleaned) or ("hba1c" if _is_hba1c(cleaned) else None)


def normalize_glycemic_result(
    result: ExtractedLabValue,
) -> NormalizedGlycemicValue | None:

    normalized_name = normalize_glycemic_name(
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

    return NormalizedGlycemicValue(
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


def normalize_glycemic_results(
    results: list[ExtractedLabValue],
) -> list[NormalizedGlycemicValue]:

    normalized = []

    for result in results:
        item = normalize_glycemic_result(
            result
        )

        if item is not None:
            normalized.append(item)

    return normalized


def find_unmapped_glycemic_results(
    results: list[ExtractedLabValue],
) -> list[ExtractedLabValue]:

    return [
        result
        for result in results
        if normalize_glycemic_name(
            result.raw_name
        )
        is None
    ]