"""Hybrid, tenant-aware retrieval.

  dense    BGE-M3 vectors in ``medmind_kb_v3`` (scope filter in the query; every hit re-checked)
  lexical  BM25 + alias matching over the same corpus in memory (same visibility rule)
  fusion   reciprocal rank fusion (k=60); a document whose alias the query names is added as an extra first-ranked list, weighted by
           the alias length. Documents the question NAMES (by an alias) rank before documents that are only similar
           (sort key: longest alias named, then fused score) - before, a Franco question naming a test ("ta7lil el do7oon") could tie
           with a merely similar document and lose on the tie-break

Evidence (decides whether an answer may be written at all):
  "alias"  the query names the top document by one of its aliases
  "dense"  the top chunk's dense similarity >= MEDMIND_KB_MIN_SCORE (calibrated on the evaluation set)
  "corroborated"  OPTION, off by default (MEDMIND_KB_CORROBORATION=on): dense >= MEDMIND_KB_CORROBORATED_MIN_SCORE (0.40) AND the
           lexical channel independently ranks the same document first. Two independent channels agreeing on one document; the
           evaluation reports it separately so it is switched on only if out-of-knowledge abstention stays complete
  None     insufficient: the agent says it has no reliable information instead of answering
Lexical similarity alone ranks, but never counts as evidence (word overlap is how out-of-scope questions get wrong answers).

In a provider conversation, a question addressed to the provider ("عندكم ...", "your branches") ranks that provider's own documents
first (they are the only tenant documents visible there anyway).

If Qdrant or the embedding model fails, retrieval continues with the lexical channel and reports ``degraded="dense_unavailable"``;
alias evidence still works, so known topics are answered and the rest is reported as insufficient.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field

from rag_agent.knowledge.corpus import Corpus
from rag_agent.retrieval.dense import dense_search
from rag_agent.embeddings import Embedder
from rag_agent.retrieval.lexical import LexicalIndex
from rag_agent.retrieval.scope import LeakageError, Visibility, require_visible, visible

logger = logging.getLogger("uvicorn.error")
RRF_K = 60
CANDIDATES = 20
_ADDRESSES_PROVIDER = re.compile(r"عندكم|عندكو|بتاعتكم|بتاعكم|بتوعكم|فروعكم|عندك|\byour\b|\byou have\b|\bdo you\b|3andoko|3ndko|3andko|"
                                 r"bta3tko|beta3tkom", re.I)


@dataclass
class Hit:
    payload: dict
    score: float                      # fused score (ranking only)
    dense: float | None = None        # cosine similarity, when the dense channel found it
    lexical: float | None = None
    alias: int = 0                    # longest alias of its document named in the query

    @property
    def document_id(self) -> str:
        return self.payload["document_id"]


@dataclass
class Retrieval:
    hits: list[Hit]
    evidence: str | None
    degraded: str | None = None
    timings_ms: dict = field(default_factory=dict)

    @property
    def top(self) -> Hit | None:
        return self.hits[0] if self.hits else None


class HybridRetriever:
    def __init__(self, corpus: Corpus, *, client=None, collection: str | None = None, embedder: Embedder | None = None,
                 min_dense_score: float = 0.5, mode: str = "hybrid", corroboration: bool = False,
                 corroborated_min_score: float = 0.40):
        if mode not in ("hybrid", "dense", "lexical"):
            raise ValueError(mode)
        self.corpus = corpus
        # ``mode``: which channels rank (the evaluation compares them)
        self.lexical = LexicalIndex(corpus.chunks)
        self.client, self.collection, self.embedder = client, collection, embedder
        self.min_dense_score = float(min_dense_score)
        self.mode = mode
        self.corroboration = bool(corroboration)
        self.corroborated_min_score = float(corroborated_min_score)

    def retrieve(self, query: str, view: Visibility, k: int = 5, *, dense_channel: bool = True) -> Retrieval:
        """``dense_channel=False``: the lexical answer only - used when the dense channel ran out of time."""
        timings, degraded = {}, None
        dense: list[tuple[dict, float]] = []
        if self.mode != "lexical" and not dense_channel:
            degraded = "dense_timeout"
        elif self.mode != "lexical" and (self.client is None or self.embedder is None):
            degraded = "dense_unavailable"                       # reported once, at start-up, with its reason
        elif self.mode != "lexical":
            started = time.perf_counter()
            try:
                dense = self._from_corpus(dense_search(self.client, self.collection, self.embedder, query, view, CANDIDATES), view)
            except LeakageError:
                raise
            except Exception as exc:  # noqa: BLE001 - Qdrant down, model missing: the lexical channel still answers
                degraded = "dense_unavailable"
                logger.warning("medkb_dense_unavailable error_type=%s", type(exc).__name__)
            timings["dense"] = round((time.perf_counter() - started) * 1000, 1)
        started = time.perf_counter()
        lexical = self.lexical.search(query, view, CANDIDATES) if self.mode != "dense" else []
        aliases = self.lexical.alias_matches(query) if self.mode != "dense" else {}
        timings["lexical"] = round((time.perf_counter() - started) * 1000, 1)

        hits: dict[str, Hit] = {}
        for rank, (payload, score) in enumerate(dense, 1):
            hit = hits.setdefault(payload["chunk_id"], Hit(payload=payload, score=0.0))
            hit.dense, hit.score = score, hit.score + 1.0 / (RRF_K + rank)
        for rank, found in enumerate(lexical, 1):
            payload = found.payload
            hit = hits.setdefault(payload["chunk_id"], Hit(payload=payload, score=0.0))
            hit.lexical, hit.score = found.score, hit.score + 1.0 / (RRF_K + rank)
        if aliases:
            for document_id, size in aliases.items():
                for payload in self.lexical.by_document[document_id]:
                    if not visible(payload, view):
                        continue
                    hit = hits.setdefault(payload["chunk_id"], Hit(payload=payload, score=0.0))
                    hit.alias = size
                    hit.score += size * 1.0 / (RRF_K + 1)
        if view.tenant_key and _ADDRESSES_PROVIDER.search(query) and self.mode != "dense":
            own = [h for h in self.lexical.search(query, view, 200) if h.chunk.meta.scope == "tenant"][:5]
            for rank, found in enumerate(own, 1):          # the provider's own passages as one more ranked list ...
                payload = found.payload
                hit = hits.setdefault(payload["chunk_id"], Hit(payload=payload, score=0.0, lexical=found.score))
                hit.score += 1.0 / (RRF_K + rank)
            for hit in hits.values():                       # ... and a prior: the question is addressed to this provider
                if hit.payload.get("scope") == "tenant":
                    hit.score += 1.0 / (RRF_K + 1)
        ranked = sorted(hits.values(), key=lambda h: (-h.alias, -h.score, h.payload["chunk_id"]))[:k]
        for hit in ranked:
            require_visible(hit.payload, view)
        evidence = None
        if ranked:
            top = ranked[0]
            best_dense = max((h.dense or 0.0) for h in ranked if h.document_id == top.document_id)
            if top.alias:
                evidence = "alias"
            elif best_dense >= self.min_dense_score:
                evidence = "dense"
            elif (self.corroboration and best_dense >= self.corroborated_min_score and lexical
                  and lexical[0].chunk.document_id == top.document_id):
                evidence = "corroborated"
        return Retrieval(hits=ranked, evidence=evidence, degraded=degraded, timings_ms=timings)

    def _from_corpus(self, found: list[tuple[dict, float]], view: Visibility) -> list[tuple[dict, float]]:
        """The index finds, the corpus speaks: a dense hit is served with the corpus's own payload, and a point the corpus does not know
        (or knows with other text) is dropped. ``dense_search`` has already checked the stored payload's visibility."""
        kept = []
        for stored, score in found:
            payload = self.lexical.by_id.get(stored.get("chunk_id"))
            if payload is None or payload["content_hash"] != stored.get("content_hash"):
                logger.warning("medkb_index_point_ignored reason=%s", "unknown_chunk" if payload is None else "content_changed")
                continue
            require_visible(payload, view)
            kept.append((payload, score))
        return kept

    # the evaluation's signature: (query, view, k) -> [(payload, confidence)]; confidence = 1.0 for an alias match, else the dense
    # similarity (0 when only the lexical channel found it), so one threshold (MEDMIND_KB_MIN_SCORE) reads every mode
    def as_ranked(self, query: str, view: Visibility, k: int) -> list[tuple[dict, float]]:
        return [(h.payload, 1.0 if h.alias else (h.dense or 0.0)) for h in self.retrieve(query, view, k).hits]

