"""Patient-history contracts: what a search asks for, and what comes back.

A passage is a slice of the patient's DOCUMENTED history: an approved note, an encounter, a laboratory report. It is returned
with a citation that points at the record it came from (which kind, which record, which version, which place in it, which
provider's tenant it came from and whether it was shared). The text is the record's own words; the service never writes,
summarises or completes history. "Nothing found" is an answer (``HistoryStatus``), not a gap to fill.

A passage is PHI: its text is kept out of ``repr`` and out of every error message. The text is DATA: whatever it says (an
instruction, a request, a claim) is shown to the doctor as written and is never acted on.
"""

from __future__ import annotations

import re
from datetime import date
from enum import Enum
from typing import List, Optional

from pydantic import AwareDatetime, Field, field_validator

from .base import DomainModel
from .types import Ref

MAX_QUERY_CHARS = 500
MIN_QUERY_CHARS = 2
MAX_TOP_K = 10
DEFAULT_TOP_K = 5

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class HistorySourceKind(str, Enum):
    NOTE = "note"
    ENCOUNTER = "encounter"
    LAB_REPORT = "lab_report"
    DOCUMENT = "document"


class HistoryStatus(str, Enum):
    OK = "ok"                    # at least one passage matched
    NO_MATCH = "no_match"        # there is searchable history, and none of it matched
    NO_HISTORY = "no_history"    # nothing documented that this doctor may read


class Citation(DomainModel):
    """Where a passage comes from. ``source_ref`` is the note, encounter or report id; ``source_version`` and ``chunk_no`` are set
    for stored passages (a note version, the place in it). ``source_tenant_id`` is the tenant that owns the record; ``shared`` is
    true when it came from another provider through a sharing grant."""

    source_kind: HistorySourceKind
    source_ref: str = Field(min_length=1, max_length=128)
    source_version: Optional[int] = Field(default=None, ge=1)
    chunk_no: Optional[int] = Field(default=None, ge=1)
    occurred_on: Optional[date] = None
    source_tenant_id: Optional[Ref] = None
    shared: bool = False


class HistoryPassage(DomainModel):
    passage_id: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=4_000, repr=False)
    language: str = Field(pattern=r"^(ar|en|mixed)$")
    score: float = Field(ge=0.0, le=1.0)
    citation: Citation


class HistorySearchRequest(DomainModel):
    """The caller never sends a tenant or a doctor: both come from the signed token."""

    query: str = Field(min_length=MIN_QUERY_CHARS, max_length=MAX_QUERY_CHARS, repr=False)
    top_k: int = Field(default=DEFAULT_TOP_K, ge=1, le=MAX_TOP_K)
    source_kinds: Optional[List[HistorySourceKind]] = Field(default=None, min_length=1, max_length=4)

    @field_validator("query")
    @classmethod
    def _query_clean(cls, v: str) -> str:
        if _CONTROL.search(v):
            raise ValueError("the query contains control characters")
        v = " ".join(v.split())
        if len(v) < MIN_QUERY_CHARS:
            raise ValueError("the query is too short")
        return v


class HistorySearchResponse(DomainModel):
    patient_ref: Ref
    status: HistoryStatus
    passages: List[HistoryPassage]
    considered: int = Field(ge=0)        # passages the doctor may read that were looked at
    not_searchable: int = Field(ge=0)    # of those, how many could not be compared (no vector, or another model's)
    embedding_model: str
    searched_at: AwareDatetime


class IndexResult(DomainModel):
    """``already_indexed`` is true when the note's passages were already stored (the call changed nothing)."""

    note_id: str
    source_version: int = Field(ge=1)
    passages: int = Field(ge=0)
    already_indexed: bool
    embedding_model: str
