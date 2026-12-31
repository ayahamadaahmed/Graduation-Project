"""One test-name cleaner and unit key for every pathology panel (Folder 19 P2, D15).

Before P2 each normalizer cleaned names its own way, so "RDW - CV" was unmapped in CBC while "SGPT (ALT)" mapped in
liver. Every panel now uses clean_test_name() for both the report name and its own alias keys. The alias tables are
unchanged: a name that mapped before maps to the same canonical name now; only spellings that differ from an alias by
case, spacing, "_", "-", ".", ":" or brackets are added.
"""
from __future__ import annotations

import re

_SEPARATORS = str.maketrans({
    "_": " ", "-": " ", "\u2013": " ", "\u2014": " ",
    "(": " ", ")": " ", "[": " ", "]": " ", ".": " ", ":": " ",
})
_TIGHT = re.compile(r"\s*([/%#])\s*")


def clean_test_name(raw_name: object) -> str:
    """Lower-case, separators to spaces, no spaces around "/", "%" and "#", single spaces."""
    if not isinstance(raw_name, str):
        return ""
    text = raw_name.strip().casefold().translate(_SEPARATORS)
    text = _TIGHT.sub(r"\1", text)
    return " ".join(text.split())


def build_alias_lookup(aliases: dict[str, str], panel: str) -> dict[str, str]:
    """Clean every alias key; two keys that clean alike must name the same test (checked at import)."""
    lookup: dict[str, str] = {}
    for key, canonical in aliases.items():
        cleaned = clean_test_name(key)
        if lookup.get(cleaned, canonical) != canonical:
            raise ValueError(f"{panel}: aliases {key!r} and another key clean to {cleaned!r} "
                             f"but name different tests ({lookup[cleaned]!r}, {canonical!r})")
        lookup[cleaned] = canonical
    return lookup


def unit_key(unit: object) -> str | None:
    """Comparable form of a printed unit: no spaces, case-folded. None when there is no unit."""
    if not isinstance(unit, str):
        return None
    key = "".join(unit.split()).casefold()
    return key or None
