"""Storage and audited reading of a patient's searchable history.

Three operations, and the service needs nothing else:

* ``source_chunks``  what is stored for one source (a note), whatever its status. Used to make indexing idempotent;
* ``add_chunks``     store new passages in ONE transaction: all or none. A passage that is already there (same source, version
                     and place) is ``VERSION_CONFLICT`` and changes nothing;
* ``read_ranked``    the one way to read history. It collects the passages the caller may read, hands them to ``rank`` (a pure
                     function the service supplies), writes the audit record of what is returned, and only then returns.

Rules for every implementation of ``read_ranked``:

* what the caller may read is decided by the store's own rules (row-level security and the live views in SQL), never by what the
  service passes in. A note that is not approved, a passage that was withdrawn and a record whose sharing grant has been revoked or
  has expired are not returned, and the rules are applied on every call: nothing is cached;
* the audit record (who, which patient, why, when, how many, which records, under which grants) is written in the same transaction
  as the read. If it cannot be written, raise ``WorkflowError(HISTORY_UNAVAILABLE)`` and return nothing: a read that leaves no
  trace must not reach the doctor. A read that finds nothing is recorded too;
* it never returns a partial answer: if everything the caller may read cannot be read, raise ``HISTORY_UNAVAILABLE``;
* ``note_id`` is the note under review when the purpose is ``note_review``; the record names it;
* the record holds no passage text, only references and hashes; messages and logs carry no history text (it is PHI).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable, Protocol, Sequence

from medscribe.domain.history import HistorySourceKind
from medscribe.domain.review import ReviewerContext
from medscribe.ports.embedding import Vector

STATUS_ACTIVE = "active"
STATUS_WITHDRAWN = "withdrawn"
MAX_CANDIDATES = 5_000  # more than this for one patient is an error, never a silent cut

PURPOSE_SEARCH = "history_search"
PURPOSE_NOTE_REVIEW = "note_review"


@dataclass(frozen=True)
class NewChunk:
    """A passage to store. ``text`` is PHI."""

    chunk_id: str
    tenant_id: str
    patient_ref: str
    source_kind: HistorySourceKind
    source_ref: str
    source_version: int
    chunk_no: int
    text: str = field(repr=False)
    text_sha256: str
    language: str
    occurred_on: date | None
    vector: Vector = field(repr=False)
    vector_model: str
    created_at: datetime
    note_id: str | None = None


@dataclass(frozen=True)
class StoredChunkInfo:
    chunk_id: str
    source_version: int
    chunk_no: int
    status: str
    text_sha256: str
    has_vector: bool


@dataclass(frozen=True)
class Candidate:
    """A passage the caller may read, before ranking. ``live`` passages come from the live record views (encounters, laboratory
    reports) and have no stored vector; stored passages have one when they were embedded. ``text`` is PHI."""

    passage_id: str
    source_kind: HistorySourceKind
    source_ref: str
    source_version: int | None
    chunk_no: int | None
    text: str = field(repr=False)
    language: str
    occurred_on: date | None
    source_tenant_id: str | None
    shared: bool
    live: bool = False
    vector: Vector | None = field(default=None, repr=False)
    vector_model: str | None = None


@dataclass(frozen=True)
class Ranked:
    candidate: Candidate
    score: float


@dataclass(frozen=True)
class RankOutcome:
    """What ``rank`` decided: the passages to return (best first), how many it looked at, and how many it could not compare."""

    ranked: tuple[Ranked, ...]
    considered: int
    not_searchable: int


Rank = Callable[[Sequence[Candidate]], RankOutcome]


class HistoryStore(Protocol):

    async def source_chunks(
        self, tenant_id: str, patient_ref: str, source_kind: HistorySourceKind, source_ref: str
    ) -> list[StoredChunkInfo]:
        ...

    async def add_chunks(self, chunks: Sequence[NewChunk]) -> None:
        ...

    async def read_ranked(
        self,
        ctx: ReviewerContext,
        patient_ref: str,
        *,
        purpose: str,
        source_kinds: frozenset[HistorySourceKind],
        query_sha256: str,
        embedding_model: str,
        rank: Rank,
        note_id: str | None = None,
    ) -> RankOutcome:
        ...
