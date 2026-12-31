"""Patient-history search: index an approved note, search a patient's documented history, show history beside a note.

What the service decides, and what it leaves to the store:

* **Who:** permission first (a caller without it learns nothing), then the note: another tenant's note looks like one that does
  not exist, and another doctor's note is refused. Which PATIENTS a doctor may read is decided by the store, on every read
  (row-level security and the live views): the patient reference in a search is a target, never evidence of access. A doctor
  who does not treat the patient gets ``no_history``, the same answer as a patient with no history.
* **What is indexed:** only an APPROVED, current note (a draft, a rejected note or a note replaced by a regeneration is not
  history), and only the text the doctor approved. Indexing is idempotent: the same note gives the same passages with the same ids.
* **What is returned:** passages as written, with citations, never a summary or an answer. A weak match is dropped, and
  nothing found is reported as nothing found. Nothing identifying a patient is sent to a model: the embedder is local.
* **Audit:** every read is recorded by the store in the same transaction as the read, and a read that cannot be recorded
  returns nothing (``HISTORY_UNAVAILABLE``). The record holds the hash of the query, never its text.
* **The current consultation stays apart:** ``note_history`` searches the patient's history with the note's own content and
  leaves that note out of the results.

Error messages never contain note, query or history text.
"""

from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime
from typing import Callable

from pydantic import TypeAdapter, ValidationError

from medscribe.core.history_chunker import ChunkDraft, chunk_id_for, chunk_note
from medscribe.core.history_embedder import normalise_text
from medscribe.core.history_ranker import MIN_SCORE, make_rank
from medscribe.domain.enums import ErrorCode, NoteStatus
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.history import (
    DEFAULT_TOP_K,
    MAX_QUERY_CHARS,
    MAX_TOP_K,
    Citation,
    HistoryPassage,
    HistorySearchRequest,
    HistorySearchResponse,
    HistorySourceKind,
    HistoryStatus,
    IndexResult,
)
from medscribe.domain.review import NoteDraft, ReviewerContext
from medscribe.domain.types import PERM_HISTORY_INDEX, PERM_HISTORY_VIEW, Ref, utcnow
from medscribe.ports.embedding import EmbeddingPort
from medscribe.ports.history_store import (
    PURPOSE_NOTE_REVIEW,
    PURPOSE_SEARCH,
    STATUS_ACTIVE,
    HistoryStore,
    NewChunk,
    Ranked,
)
from medscribe.ports.note_repository import NoteRepository

_DENIED = "The caller is not permitted to perform this action."
_NOTE_NOT_FOUND = "Note not found."
_UNAVAILABLE = "The patient's history could not be searched. Try again; if it keeps failing, contact support."
_REF = TypeAdapter(Ref)
ALL_KINDS = frozenset(HistorySourceKind)


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _unavailable() -> WorkflowError:
    return WorkflowError(ErrorCode.HISTORY_UNAVAILABLE, _UNAVAILABLE)


def query_sha256(query: str) -> str:
    """The hash recorded in the audit trail: of the query as it is matched (normalised), so equal searches have equal hashes."""

    return hashlib.sha256(normalise_text(query).encode("utf-8")).hexdigest()


def note_query(draft: NoteDraft) -> str | None:
    """What to search the history with for a note: its chief complaint, diagnoses and assessment, as the note states them."""

    soap = draft.current_version.soap
    items = []

    if soap.subjective.chief_complaint is not None:
        items.append(soap.subjective.chief_complaint)

    items += soap.assessment.diagnoses + soap.assessment.clinician_assessment + soap.assessment.clinical_impressions
    items += soap.subjective.reported_symptoms
    text = " ".join(" ".join(i.text.split()) for i in items)

    return text[:MAX_QUERY_CHARS].strip() or None


class HistoryService:

    def __init__(
        self,
        store: HistoryStore,
        notes: NoteRepository,
        embedder: EmbeddingPort,
        *,
        now: Callable[[], datetime] = utcnow,
        min_score: float = MIN_SCORE,
    ) -> None:
        self._store = store
        self._notes = notes
        self._embedder = embedder
        self._now = now
        self._min_score = min_score

    # --- helpers ---------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext, permission: str) -> None:
        if not isinstance(ctx, ReviewerContext) or permission not in ctx.permissions:
            raise _denied()

    async def _load_note(self, ctx: ReviewerContext, note_id: str):
        record = await self._notes.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOTE_NOT_FOUND)

        if record.draft.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return record

    async def _embed(self, texts: list[str]):
        try:
            vectors = await asyncio.to_thread(self._embedder.embed, texts)
        except Exception:
            raise _unavailable() from None

        if len(vectors) != len(texts) or any(len(v) != self._embedder.dim for v in vectors):
            raise _unavailable()

        return vectors

    # --- index -----------------------------------------------------------------------------------------------------------------

    async def index_note(self, ctx: ReviewerContext, note_id: str) -> IndexResult:
        """Make an approved note searchable. Calling it again changes nothing."""

        self._authorize(ctx, PERM_HISTORY_INDEX)

        record = await self._load_note(ctx, note_id)
        draft = record.draft

        if draft.status is not NoteStatus.APPROVED or record.superseded_by is not None or draft.approval is None:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "Only an approved, current note can be added to the patient's history.")

        if not draft.patient_ref:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note has no patient reference.")

        version = draft.approval.version
        drafts = chunk_note(draft)

        if not drafts:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note has no content to add to the history.")

        done = await self._already_indexed(ctx, draft, version, drafts)

        if done is not None:
            return done

        vectors = await self._embed([d.text for d in drafts])
        now = self._now()
        chunks = [
            NewChunk(
                chunk_id=chunk_id_for(ctx.tenant_id, HistorySourceKind.NOTE.value, draft.note_id, version, d.chunk_no),
                tenant_id=ctx.tenant_id, patient_ref=draft.patient_ref, source_kind=HistorySourceKind.NOTE, source_ref=draft.note_id,
                source_version=version, chunk_no=d.chunk_no, text=d.text, text_sha256=d.sha256, language=d.language,
                occurred_on=draft.approval.approved_at.date(), vector=vector, vector_model=self._embedder.model_name, created_at=now,
                note_id=draft.note_id,
            )
            for d, vector in zip(drafts, vectors)
        ]

        try:
            await self._store.add_chunks(chunks)
        except WorkflowError as exc:
            if exc.code not in (ErrorCode.VERSION_CONFLICT, ErrorCode.INVALID_INPUT):
                raise

            # another request indexed this note at the same moment: what it stored is the note's passages
            done = await self._already_indexed(ctx, draft, version, drafts)

            if done is None:
                raise

            return done

        return IndexResult(
            note_id=draft.note_id, source_version=version, passages=len(chunks), already_indexed=False,
            embedding_model=self._embedder.model_name,
        )

    async def _already_indexed(self, ctx: ReviewerContext, draft: NoteDraft, version: int, drafts: list[ChunkDraft]) -> IndexResult | None:
        stored = await self._store.source_chunks(ctx.tenant_id, draft.patient_ref, HistorySourceKind.NOTE, draft.note_id)

        if not stored:
            return None

        active = sorted((s for s in stored if s.status == STATUS_ACTIVE and s.source_version == version), key=lambda s: s.chunk_no)
        wanted = [(d.chunk_no, d.sha256) for d in drafts]

        if [(s.chunk_no, s.text_sha256) for s in active] == wanted and len(active) == len(stored):
            return IndexResult(
                note_id=draft.note_id, source_version=version, passages=len(active), already_indexed=True,
                embedding_model=self._embedder.model_name,
            )

        # something else is stored for this note (another version, a withdrawn or a different passage): never mix it with new passages
        raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The note's stored history passages do not match the approved note.")

    # --- search ----------------------------------------------------------------------------------------------------------------

    async def search(self, ctx: ReviewerContext, patient_ref: str, request: HistorySearchRequest) -> HistorySearchResponse:
        self._authorize(ctx, PERM_HISTORY_VIEW)

        return await self._search(ctx, patient_ref, request.query, request.top_k, request.source_kinds, PURPOSE_SEARCH, frozenset())

    async def note_history(self, ctx: ReviewerContext, note_id: str, *, top_k: int = DEFAULT_TOP_K) -> HistorySearchResponse:
        """The patient's documented history that relates to this note, with the note itself left out."""

        self._authorize(ctx, PERM_HISTORY_VIEW)

        if not 1 <= top_k <= MAX_TOP_K:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"top_k must be between 1 and {MAX_TOP_K}.")

        record = await self._load_note(ctx, note_id)
        draft = record.draft

        if not draft.patient_ref:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note has no patient reference.")

        query = note_query(draft)

        if query is None:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note has no content to search the history with.")

        return await self._search(
            ctx, draft.patient_ref, query, top_k, None, PURPOSE_NOTE_REVIEW, frozenset({(HistorySourceKind.NOTE, draft.note_id)}),
            note_id=draft.note_id,
        )

    async def _search(self, ctx, patient_ref, query, top_k, source_kinds, purpose, exclude, note_id=None) -> HistorySearchResponse:
        try:
            patient = _REF.validate_python(patient_ref)
        except ValidationError:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The patient reference is not valid.") from None

        kinds = ALL_KINDS if not source_kinds else frozenset(source_kinds)
        (vector,) = await self._embed([query])
        rank = make_rank(self._embedder, vector, top_k=top_k, min_score=self._min_score, exclude=exclude)
        outcome = await self._store.read_ranked(
            ctx, patient, purpose=purpose, source_kinds=kinds, query_sha256=query_sha256(query),
            embedding_model=self._embedder.model_name, rank=rank, note_id=note_id,
        )

        if outcome.considered == 0:
            status = HistoryStatus.NO_HISTORY
        elif outcome.ranked:
            status = HistoryStatus.OK
        else:
            status = HistoryStatus.NO_MATCH

        return HistorySearchResponse(
            patient_ref=patient, status=status, passages=[self._passage(r) for r in outcome.ranked], considered=outcome.considered,
            not_searchable=outcome.not_searchable, embedding_model=self._embedder.model_name, searched_at=self._now(),
        )

    @staticmethod
    def _passage(ranked: Ranked) -> HistoryPassage:
        c = ranked.candidate

        return HistoryPassage(
            passage_id=c.passage_id, text=c.text, language=c.language, score=ranked.score,
            citation=Citation(
                source_kind=c.source_kind, source_ref=c.source_ref, source_version=c.source_version, chunk_no=c.chunk_no,
                occurred_on=c.occurred_on, source_tenant_id=c.source_tenant_id, shared=c.shared,
            ),
        )
