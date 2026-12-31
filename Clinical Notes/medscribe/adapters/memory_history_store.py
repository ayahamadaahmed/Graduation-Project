"""In-memory history store for tests, demos and the MVP.

Not a production store: nothing is persisted. It follows the rules the ``HistoryStore`` interface states, with the access decision
a registry (``allow``) in place of row-level security: a doctor reads a patient's history only after ``allow(tenant, doctor, patient)``.
All methods are ``async`` but contain no ``await``, so each one runs to completion without another task interleaving.

``audit`` holds the records (hashes and references only, never passage text). ``fail_audit`` makes the audit write fail, to show that a
read nobody can record returns nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.history import HistorySourceKind
from medscribe.domain.review import ReviewerContext
from medscribe.ports.history_store import (
    MAX_CANDIDATES,
    STATUS_ACTIVE,
    STATUS_WITHDRAWN,
    Candidate,
    NewChunk,
    Rank,
    RankOutcome,
    StoredChunkInfo,
)

_UNAVAILABLE = "The patient's history could not be searched. Try again; if it keeps failing, contact support."
_CONFLICT = "A passage for this note and version is already stored."


@dataclass
class _Stored:
    chunk: NewChunk
    status: str = STATUS_ACTIVE


@dataclass(frozen=True)
class HistoryAuditRecord:
    tenant_id: str
    doctor_id: str
    patient_id: str
    purpose: str
    request_id: str | None
    note_id: str | None
    query_sha256: str
    embedding_model: str
    source_kinds: tuple[str, ...]
    considered: int
    returned: int
    shared: int
    passage_ids: tuple[str, ...]


@dataclass
class InMemoryHistoryStore:
    fail_audit: bool = False
    audit: list[HistoryAuditRecord] = field(default_factory=list)
    _chunks: dict[tuple[str, str], _Stored] = field(default_factory=dict)
    _access: set[tuple[str, str, str]] = field(default_factory=set)
    _approved: dict[tuple[str, str], bool] = field(default_factory=dict)
    _live: dict[tuple[str, str, str], list[Candidate]] = field(default_factory=dict)

    def __len__(self) -> int:
        return len(self._chunks)

    # --- test and demo controls (the SQL store gets these from the database) ----------------------------------------------------

    def allow(self, tenant_id: str, doctor_ref: str, patient_ref: str) -> None:
        self._access.add((tenant_id, doctor_ref, patient_ref))

    def disallow(self, tenant_id: str, doctor_ref: str, patient_ref: str) -> None:
        self._access.discard((tenant_id, doctor_ref, patient_ref))

    def set_note_approved(self, tenant_id: str, note_id: str, approved: bool) -> None:
        """A note that is not approved any more (rejected, regenerated) is not returned, whatever was indexed."""

        self._approved[(tenant_id, note_id)] = approved

    def withdraw_note(self, tenant_id: str, note_id: str) -> None:
        for stored in self._chunks.values():
            if stored.chunk.tenant_id == tenant_id and stored.chunk.note_id == note_id:
                stored.status = STATUS_WITHDRAWN

    def set_live(self, tenant_id: str, doctor_ref: str, patient_ref: str, candidates: Sequence[Candidate]) -> None:
        """Encounters and laboratory reports the doctor can see right now. Calling it again replaces them (a revoked grant: pass fewer)."""

        self._live[(tenant_id, doctor_ref, patient_ref)] = list(candidates)

    def stored(self) -> list[NewChunk]:
        return [s.chunk for s in self._chunks.values()]

    # --- HistoryStore ----------------------------------------------------------------------------------------------------------

    async def source_chunks(self, tenant_id, patient_ref, source_kind, source_ref) -> list[StoredChunkInfo]:
        return [
            StoredChunkInfo(
                chunk_id=s.chunk.chunk_id, source_version=s.chunk.source_version, chunk_no=s.chunk.chunk_no, status=s.status,
                text_sha256=s.chunk.text_sha256, has_vector=True,
            )
            for s in self._chunks.values()
            if (s.chunk.tenant_id, s.chunk.patient_ref, s.chunk.source_kind, s.chunk.source_ref)
            == (tenant_id, patient_ref, source_kind, source_ref)
        ]

    async def add_chunks(self, chunks: Sequence[NewChunk]) -> None:
        places = {(c.tenant_id, c.source_kind, c.source_ref, c.source_version, c.chunk_no) for c in self._chunks_list()}
        ids = {(c.tenant_id, c.chunk_id) for c in self._chunks_list()}
        seen_places: set[tuple] = set()
        seen_ids: set[tuple] = set()

        for c in chunks:  # check everything first, then write: all passages or none
            place = (c.tenant_id, c.source_kind, c.source_ref, c.source_version, c.chunk_no)

            if place in places or place in seen_places or (c.tenant_id, c.chunk_id) in ids | seen_ids:
                raise WorkflowError(ErrorCode.VERSION_CONFLICT, _CONFLICT)

            if not c.text.strip() or not c.source_ref or c.source_version < 1 or c.chunk_no < 1:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "The passage is not valid.")

            seen_places.add(place)
            seen_ids.add((c.tenant_id, c.chunk_id))

        for c in chunks:
            self._chunks[(c.tenant_id, c.chunk_id)] = _Stored(c)

    def _chunks_list(self) -> list[NewChunk]:
        return [s.chunk for s in self._chunks.values()]

    async def read_ranked(
        self, ctx: ReviewerContext, patient_ref, *, purpose, source_kinds, query_sha256, embedding_model, rank: Rank,
        note_id: str | None = None,
    ) -> RankOutcome:
        candidates: list[Candidate] = []

        if (ctx.tenant_id, ctx.doctor_ref, patient_ref) in self._access:
            for s in self._chunks.values():
                c = s.chunk

                if c.tenant_id != ctx.tenant_id or c.patient_ref != patient_ref or s.status != STATUS_ACTIVE:
                    continue

                if c.source_kind is HistorySourceKind.NOTE and not self._approved.get((c.tenant_id, c.source_ref), True):
                    continue

                if c.source_kind not in source_kinds:
                    continue

                candidates.append(
                    Candidate(
                        passage_id=c.chunk_id, source_kind=c.source_kind, source_ref=c.source_ref, source_version=c.source_version,
                        chunk_no=c.chunk_no, text=c.text, language=c.language, occurred_on=c.occurred_on,
                        source_tenant_id=c.tenant_id, shared=False, live=False, vector=c.vector, vector_model=c.vector_model,
                    )
                )

            candidates += [c for c in self._live.get((ctx.tenant_id, ctx.doctor_ref, patient_ref), []) if c.source_kind in source_kinds]

        if len(candidates) > MAX_CANDIDATES:
            raise WorkflowError(ErrorCode.HISTORY_UNAVAILABLE, _UNAVAILABLE)

        outcome = rank(candidates)

        if self.fail_audit:
            raise WorkflowError(ErrorCode.HISTORY_UNAVAILABLE, _UNAVAILABLE)

        self.audit.append(
            HistoryAuditRecord(
                tenant_id=ctx.tenant_id, doctor_id=ctx.doctor_ref, patient_id=patient_ref, purpose=purpose,
                request_id=None if ctx.request_id is None else str(ctx.request_id)[:128], note_id=note_id, query_sha256=query_sha256,
                embedding_model=embedding_model, source_kinds=tuple(sorted(k.value for k in source_kinds)),
                considered=outcome.considered, returned=len(outcome.ranked), shared=sum(1 for r in outcome.ranked if r.candidate.shared),
                passage_ids=tuple(r.candidate.passage_id for r in outcome.ranked),
            )
        )

        return outcome
