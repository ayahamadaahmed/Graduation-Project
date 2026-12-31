"""Incremental ingestion into a VERSIONED Qdrant collection.

  plan   compare the corpus (chunk id -> content hash) with the points already in the collection:
         add (new chunk), update (same id, changed hash), unchanged, stale (point whose chunk no longer exists).
         Read-only. Refuses: the legacy collection or any non-versioned name (rag_agent.vector_store.collections), a test embedder outside a ``*_test``
         collection, and an existing collection built with another embedding model or vector size (that needs a new collection
         version, never an in-place re-embedding).
  apply  creates the collection only if it does not exist (never recreates or drops), embeds add+update, upserts with deterministic point
         ids, and removes stale points ONLY with ``allow_remove=True`` (otherwise they are kept and reported). Then verifies the point
         count. Re-running with no source change does nothing.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from rag_agent.ingestion.chunking import embedding_text
from rag_agent.vector_store.collections import check_writable
from rag_agent.knowledge.corpus import Corpus
from rag_agent.embeddings import Embedder
from rag_agent.knowledge.ids import point_id_for
from rag_agent.knowledge.schema import Chunk

VECTOR_NAME = "dense"
INDEXED_FIELDS = ("scope", "tenant_key", "review_status", "environment", "language", "document_type", "topic", "document_id")
_SCROLL_FIELDS = ["chunk_id", "content_hash", "embedding_model"]


class IngestionRefused(RuntimeError):
    pass


@dataclass
class Plan:
    collection: str
    exists: bool
    add: list[Chunk] = field(default_factory=list)
    update: list[Chunk] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {"collection": self.collection, "exists": self.exists, "add": len(self.add), "update": len(self.update),
                "unchanged": len(self.unchanged), "stale": len(self.stale), "problems": list(self.problems)}


def _collection_exists(client, name: str) -> bool:
    return any(c.name == name for c in client.get_collections().collections)


def _vector_size(client, name: str) -> int | None:
    vectors = client.get_collection(name).config.params.vectors
    if isinstance(vectors, dict):
        params = vectors.get(VECTOR_NAME)
        return int(params.size) if params is not None else None
    return None


def existing_points(client, name: str) -> dict[str, dict]:
    found, offset = {}, None
    while True:
        points, offset = client.scroll(name, limit=512, offset=offset, with_payload=_SCROLL_FIELDS, with_vectors=False)
        for point in points:
            payload = point.payload or {}
            if payload.get("chunk_id"):
                found[payload["chunk_id"]] = {"point_id": str(point.id), "content_hash": payload.get("content_hash"),
                                              "embedding_model": payload.get("embedding_model")}
        if offset is None:
            return found


def plan_ingestion(client, collection: str, corpus: Corpus, embedder: Embedder) -> Plan:
    check_writable(collection)
    plan = Plan(collection=collection, exists=_collection_exists(client, collection))
    if embedder.test_only and not collection.endswith("_test"):
        plan.problems.append(f"{embedder.name} is a test embedder; it may only write to a *_test collection")
    existing: dict[str, dict] = {}
    if plan.exists:
        size = _vector_size(client, collection)
        if size is None:
            plan.problems.append(f"{collection} has no '{VECTOR_NAME}' vector; it was not created by medkb")
        elif size != embedder.dimension:
            plan.problems.append(f"{collection} holds {size}-dimension vectors, {embedder.name} makes {embedder.dimension}: use a new version")
        existing = existing_points(client, collection)
        models = {p["embedding_model"] for p in existing.values()}
        if models - {embedder.name}:
            plan.problems.append(f"{collection} was built with {sorted(models)}, not {embedder.name}: use a new collection version")
    for chunk in corpus.chunks:
        current = existing.get(chunk.chunk_id)
        if current is None:
            plan.add.append(chunk)
        elif current["content_hash"] != chunk.content_hash:
            plan.update.append(chunk)
        else:
            plan.unchanged.append(chunk.chunk_id)
    wanted = {c.chunk_id for c in corpus.chunks}
    plan.stale = sorted(set(existing) - wanted)
    return plan


def _ensure_collection(client, collection: str, dimension: int) -> bool:
    from qdrant_client import models

    if _collection_exists(client, collection):
        return False
    client.create_collection(collection, vectors_config={VECTOR_NAME: models.VectorParams(size=dimension, distance=models.Distance.COSINE)})
    import warnings

    for name in INDEXED_FIELDS:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")    # local (in-process) Qdrant has no payload indexes; filtering still works
            client.create_payload_index(collection, field_name=name, field_schema=models.PayloadSchemaType.KEYWORD)
    return True


def apply_plan(client, plan: Plan, corpus: Corpus, embedder: Embedder, *, allow_remove: bool = False, batch_size: int = 32) -> dict:
    from qdrant_client import models

    check_writable(plan.collection)
    if plan.problems:
        raise IngestionRefused("; ".join(plan.problems))
    started = time.perf_counter()
    created = False
    ingested_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    todo = plan.add + plan.update
    for start in range(0, len(todo), batch_size):
        part = todo[start:start + batch_size]
        vectors = embedder.embed_documents([embedding_text(c) for c in part])
        created = _ensure_collection(client, plan.collection, embedder.dimension) or created       # a model that fails leaves nothing behind
        points = []
        for chunk, vector in zip(part, vectors):
            payload = chunk.payload()
            payload.update({"embedding_model": embedder.name, "kb_version": corpus.kb.version, "ingested_at": ingested_at})
            points.append(models.PointStruct(id=point_id_for(chunk.chunk_id), vector={VECTOR_NAME: vector.tolist()}, payload=payload))
        client.upsert(plan.collection, points=points, wait=True)
    removed = 0
    if plan.stale and allow_remove:
        client.delete(plan.collection, points_selector=models.PointIdsList(points=[point_id_for(c) for c in plan.stale]), wait=True)
        removed = len(plan.stale)
    total = client.count(plan.collection, exact=True).count
    expected = len(corpus.chunks) + (0 if allow_remove else len(plan.stale))
    report = {**plan.summary(), "created": created, "removed": removed, "kept_stale": len(plan.stale) - removed,
              "points_after": total, "points_expected": expected, "verified": total == expected,
              "embedding_model": embedder.name, "kb_version": corpus.kb.version, "ingested_at": ingested_at,
              "seconds": round(time.perf_counter() - started, 2)}
    if total != expected:
        raise IngestionRefused(f"verification failed: {total} points, expected {expected}")
    return report
