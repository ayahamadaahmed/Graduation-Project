"""Public discovery filters shared by provider, service and doctor search (Phase 1, Global AI).

Two optional filters narrow public discovery; neither widens it and neither reaches patient data:

  sector_type   "public" or "private" (the value stored in providers.sector_type); anything else is rejected, never guessed.
  location      free text (a governorate, a district, a city or part of an address), matched against the branch's governorate,
                addresses and names; a provider or doctor matches when at least one ACTIVE branch matches.

Location matching is a LIKE with every wildcard escaped (a user typing % or _ or [ cannot widen the search), tolerant to the common
Arabic spelling variants (alef with or without hamza, ya / alef-maqsura, ta-marbuta / ha, diacritics, tatweel) and to the leading
"al" article, so "المعادي", "معادي" and "المعاديّ" find the same branch.  NOTE: the character classes use SQL Server LIKE syntax;
run p9_location_match_READONLY.sql once to confirm the behaviour on your server's collation.
"""
from __future__ import annotations

import re

from sqlalchemy import and_, exists, literal, or_, select
from sqlalchemy.dialects.mssql import NVARCHAR

from app.models import Branch, Provider

SECTORS = ("public", "private")
LOCATION_MIN_LENGTH = 2
LOCATION_MAX_LENGTH = 100
LIKE_ESCAPE = "\\"

# characters treated as the same letter when matching
_VARIANT_GROUPS = (
    "اأإآٱ",  # alef, alef with hamza above/below, alef with madda, alef wasla
    "يى",                    # ya, alef maqsura
    "ةه",                    # ta marbuta, ha
)
_GROUP_OF = {ch: group for group in _VARIANT_GROUPS for ch in group}
_MARKS = re.compile("[ً-ٰٟـ]")  # harakat, superscript alef, tatweel
_SPACES = re.compile(r"\s+")
_LIKE_SPECIAL = {"%", "_", "[", LIKE_ESCAPE}
_ARTICLE = "ال"  # the Arabic article "al"


def hidden_tenants(setting: str | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(whole tenant keys, beginnings) of the PATIENT_HIDDEN_TENANTS setting."""
    said = [part.strip() for part in str(setting or "").split(",") if part.strip()]
    return tuple(p for p in said if not p.endswith("*")), tuple(p[:-1] for p in said if p.endswith("*") and p[:-1])


def shown_to_patients() -> list:
    """Conditions of every patient-facing search: places kept for testing (the PATIENT_HIDDEN_TENANTS setting) are left out, in SQL, so they never
    use up a result limit. No condition when nothing is hidden."""
    from app.core.config import get_settings

    keys, beginnings = hidden_tenants(getattr(get_settings(), "patient_hidden_tenants", ""))
    conditions = [Provider.tenant_key.notin_(keys)] if keys else []
    for begins in beginnings:
        escaped = "".join(LIKE_ESCAPE + ch if ch in _LIKE_SPECIAL else ch for ch in begins)
        conditions.append(Provider.tenant_key.notlike(escaped + "%", escape=LIKE_ESCAPE))
    return conditions


def normalize_sector(value: str | None) -> str | None:
    """None or blank means no filter; otherwise exactly public or private (any case)."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text not in SECTORS:
        raise ValueError("sector_type must be public or private.")
    return text


def normalize_location(value: str | None) -> str | None:
    """None or blank means no filter; otherwise 2 to 100 characters of text with the spaces collapsed."""
    if value is None:
        return None
    text = _SPACES.sub(" ", str(value)).strip()
    if not text:
        return None
    if not LOCATION_MIN_LENGTH <= len(text) <= LOCATION_MAX_LENGTH:
        raise ValueError("location must contain 2 to 100 characters.")
    return text


def location_pattern(term: str) -> str:
    """LIKE pattern (with ESCAPE '\\') for a normalized location term."""
    text = _MARKS.sub("", _SPACES.sub(" ", term).strip())
    # a leading article is dropped, so the search also matches names written without it
    if text.startswith(_ARTICLE) and len(text) - len(_ARTICLE) >= 3:
        text = text[len(_ARTICLE):]
    parts: list[str] = []
    for ch in text:
        group = _GROUP_OF.get(ch)
        if group is not None:
            parts.append("[" + group + "]")
        elif ch in _LIKE_SPECIAL:
            parts.append(LIKE_ESCAPE + ch)
        else:
            parts.append(ch)
    return "%" + "".join(parts) + "%"


def name_pattern(term: str) -> str:
    """
    Stabilization increment 1 (p51 audit: 22 specialty filters lost doctors when typed "الباطنه", "طب الاطفال", "الامراض الصدريه"):
    the same spelling-tolerant LIKE pattern as a location (alef / ya / ta-marbuta variants, diacritics, tatweel, a leading article,
    every wildcard escaped), for catalog NAMES (specialties, doctors). Use with ESCAPE '\\'.
    """
    return location_pattern(term)


def search_text(pattern: str):
    """The words of a search as ONE parameter type. Sent as the column's type, a parameter is declared with the length of its own value, and SQL Server
    prepares another plan for every length ("قلب", "أسنان", "علاج طبيعي"): seconds, while several copies of it wait for each other."""
    return literal(pattern, NVARCHAR(None))


def contains_clause(term: str, *columns):
    """True for a row where any of ``columns`` contains the term as it is written; every wildcard is escaped."""
    escaped = "".join(LIKE_ESCAPE + ch if ch in _LIKE_SPECIAL else ch for ch in term)
    pattern = search_text(f"%{escaped}%")
    return or_(*(column.like(pattern, escape=LIKE_ESCAPE) for column in columns))


def name_like_clause(term: str, *columns):
    """True for a row whose name in any of ``columns`` contains the term, with the spelling variants above."""
    pattern = search_text(name_pattern(term))
    return or_(*(column.like(pattern, escape=LIKE_ESCAPE) for column in columns))


def branch_location_clause(term: str):
    """True for a branch whose governorate, address or name contains the location."""
    pattern = search_text(location_pattern(term))
    return or_(
        Branch.governorate.like(pattern, escape=LIKE_ESCAPE),
        Branch.address_ar.like(pattern, escape=LIKE_ESCAPE),
        Branch.address_en.like(pattern, escape=LIKE_ESCAPE),
        Branch.name_ar.like(pattern, escape=LIKE_ESCAPE),
        Branch.name_en.like(pattern, escape=LIKE_ESCAPE),
    )


def provider_has_branch_in(term: str):
    """True for a provider with at least one active branch in the location."""
    return exists(
        select(Branch.id).where(
            and_(
                Branch.provider_id == Provider.id,
                Branch.is_active == 1,
                branch_location_clause(term),
            )
        )
    )


def apply_provider_filters(statement, *, sector_type: str | None, location: str | None):
    """Add the optional sector and location filters to a statement that selects from providers."""
    sector = normalize_sector(sector_type)
    place = normalize_location(location)
    if sector is not None:
        statement = statement.where(Provider.sector_type == sector)
    if place is not None:
        statement = statement.where(provider_has_branch_in(place))
    return statement


def optional_filters(sector_type: str | None = None, location: str | None = None) -> dict[str, str]:
    """The validated filters that are set, as keyword arguments (nothing is passed on for a filter that is not set)."""
    result: dict[str, str] = {}
    sector = normalize_sector(sector_type)
    place = normalize_location(location)
    if sector is not None:
        result["sector_type"] = sector
    if place is not None:
        result["location"] = place
    return result