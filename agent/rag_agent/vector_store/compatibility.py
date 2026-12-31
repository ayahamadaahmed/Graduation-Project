"""Does an existing collection match this corpus and this embedding model? Read-only.

The runtime runs ``check_index`` once at start-up and serves dense retrieval only when it reports no problem: an index built from other
text, another model or another chunking is refused loudly (``medkb_index_incompatible``), never used silently. Lexical retrieval still
works in the meantime. Problems are fixed by building a NEW versioned collection; an incompatible one is never rewritten in place.

  problems   missing collection, wrong vector name / size / distance, another embedding model, missing or unknown chunk ids, changed
             content hashes, wrong point ids, or stored text / visibility metadata that differs from the corpus
  warnings   differences that cannot change an answer (another kb_version label, a descriptive field)

``sample_vectors`` additionally re-embeds a few chunks and compares them with the stored vectors. It loads the model, so it belongs to
the operator tool, not to start-up.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from rag_agent.ingestion.chunking import embedding_text
from rag_agent.ingestion.index import VECTOR_NAME
from rag_agent.knowledge.ids import point_id_for

_ANSWER_FIELDS = ("text", "scope", "tenant_key", "review_status", "environment", "document_type", "language", "document_id", "section")
_DESCRIPTIVE_FIELDS = ("title", "topic", "aliases", "related_service", "related_specialty", "source", "updated_at", "content_version")


@dataclass
class IndexReport:
    collection: str
    exists: bool = False
    points: int = 0
    expected: int = 0
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def compatible(self) -> bool:
        return self.exists and not self.problems

    def summary(self) -> dict:
        return {"collection": self.collection, "exists": self.exists, "compatible": self.compatible, "points": self.points,
                "expected": self.expected, "problems": list(self.problems), "warnings": list(self.warnings)}


def _scroll(client, name: str):
    offset = None
    while True:
        points, offset = client.scroll(name, limit=256, offset=offset, with_payload=True, with_vectors=False)
        yield from points
        if offset is None:
            return


def _examples(items) -> str:
    items = sorted(items)
    return ", ".join(items[:3]) + (", ..." if len(items) > 3 else "")


def check_index(client, collection: str, corpus, embedder) -> IndexReport:
    report = IndexReport(collection=collection, expected=len(corpus.chunks))
    if not any(c.name == collection for c in client.get_collections().collections):
        report.problems.append("collection does not exist")
        return report
    report.exists = True
    vectors = client.get_collection(collection).config.params.vectors
    params = vectors.get(VECTOR_NAME) if isinstance(vectors, dict) else None
    if params is None:
        report.problems.append(f"no '{VECTOR_NAME}' vector")
    else:
        if int(params.size) != int(embedder.dimension):
            report.problems.append(f"vector size {params.size}, {embedder.name} makes {embedder.dimension}")
        if str(getattr(params.distance, "value", params.distance)).lower() != "cosine":
            report.problems.append(f"distance {params.distance}, expected Cosine")
    wanted = corpus.by_id
    seen, unknown, moved, hashes, content = set(), set(), set(), set(), set()
    models, versions, described = set(), set(), set()
    for point in _scroll(client, collection):
        report.points += 1
        payload = point.payload or {}
        chunk_id = str(payload.get("chunk_id") or f"point {point.id}")
        models.add(str(payload.get("embedding_model")))
        versions.add(str(payload.get("kb_version")))
        chunk = wanted.get(chunk_id)
        if chunk is None:
            unknown.add(chunk_id)
            continue
        seen.add(chunk_id)
        if str(point.id) != point_id_for(chunk_id):
            moved.add(chunk_id)
        if payload.get("content_hash") != chunk.content_hash:
            hashes.add(chunk_id)
            continue
        expected = chunk.payload()
        if any(payload.get(name) != expected[name] for name in _ANSWER_FIELDS):
            content.add(chunk_id)
        described.update(name for name in _DESCRIPTIVE_FIELDS if payload.get(name) != expected[name])
    if models - {embedder.name}:
        report.problems.append(f"built with {sorted(models)}, not {embedder.name}")
    for found, text in ((set(wanted) - seen, "corpus chunks missing from the index"), (unknown, "points that are not in the corpus"),
                        (moved, "points with an unexpected id"), (hashes, "chunks whose content hash differs"),
                        (content, "points whose stored text or visibility metadata differs")):
        if found:
            report.problems.append(f"{len(found)} {text} ({_examples(found)})")
    if versions - {corpus.kb.version}:
        report.warnings.append(f"kb_version label {sorted(versions)}, corpus is {corpus.kb.version}")
    if described:
        report.warnings.append(f"descriptive fields differ: {sorted(described)} (the corpus values are the ones used)")
    return report


def sample_vectors(client, collection: str, corpus, embedder, *, count: int = 8) -> float:
    """The lowest cosine similarity between ``count`` re-embedded chunks and their stored vectors (about 1.0 when they match)."""
    import numpy as np

    step = max(1, len(corpus.chunks) // count)
    chunks = corpus.chunks[::step][:count]
    stored = {str(p.id): p.vector for p in client.retrieve(collection, ids=[point_id_for(c.chunk_id) for c in chunks], with_vectors=True)}
    lowest = 1.0
    for chunk, fresh in zip(chunks, embedder.embed_documents([embedding_text(c) for c in chunks])):
        vector = stored.get(point_id_for(chunk.chunk_id))
        if vector is None:
            return 0.0
        old = np.asarray(vector[VECTOR_NAME] if isinstance(vector, dict) else vector, dtype="float32")
        if old.shape != fresh.shape:
            return 0.0
        lowest = min(lowest, float(np.dot(old, fresh) / ((np.linalg.norm(old) * np.linalg.norm(fresh)) or 1.0)))
    return lowest
