"""Optional public-discovery filters for the MCP tools and the backend client (Phase 1, Global AI).

Install as  mcp_server\\discovery_filters.py.  Same rules as the backend (app\\repositories\\public_filters.py): sector is exactly
"public" or "private", location is 2 to 100 characters of text; None or blank means "no filter".  Nothing here is sent to the backend
unless it is set, so a call without filters is byte-for-byte the call the tools made before.
"""
from __future__ import annotations

import re

SECTORS = ("public", "private")
LOCATION_MIN_LENGTH = 2
LOCATION_MAX_LENGTH = 100
_SPACES = re.compile(r"\s+")


def public_filters(
    sector_type: str | None = None,
    location: str | None = None,
) -> dict[str, str]:
    """The validated filters that are set, ready to be used as keyword arguments or query parameters."""
    result: dict[str, str] = {}
    if sector_type is not None and str(sector_type).strip():
        sector = str(sector_type).strip().lower()
        if sector not in SECTORS:
            raise ValueError("sector_type must be public or private.")
        result["sector_type"] = sector
    if location is not None and str(location).strip():
        place = _SPACES.sub(" ", str(location)).strip()
        if not LOCATION_MIN_LENGTH <= len(place) <= LOCATION_MAX_LENGTH:
            raise ValueError("location must contain 2 to 100 characters.")
        result["location"] = place
    return result