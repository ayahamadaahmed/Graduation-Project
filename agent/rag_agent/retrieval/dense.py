"""Dense search in a medkb collection: the scope filter in the query, the visibility check on every hit."""
from __future__ import annotations

from rag_agent.embeddings import Embedder
from rag_agent.ingestion.index import VECTOR_NAME
from rag_agent.retrieval.scope import Visibility, qdrant_filter, require_visible


def dense_search(client, collection: str, embedder: Embedder, query: str, view: Visibility, k: int = 5) -> list[tuple[dict, float]]:
    vector = embedder.embed_query(query)
    response = client.query_points(collection, query=vector.tolist(), using=VECTOR_NAME, query_filter=qdrant_filter(view), limit=k,
                                   with_payload=True, with_vectors=False)
    results = []
    for point in response.points:
        payload = dict(point.payload or {})
        require_visible(payload, view)
        results.append((payload, float(point.score)))
    return results
