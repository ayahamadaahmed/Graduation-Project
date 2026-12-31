"""What every Qdrant collection holds. Read-only.

  python -m rag_agent inspect           the knowledge index, where rag_agent.settings says it is (local: stop the server first)
  python -m rag_agent inspect --url URL another Qdrant server, e.g. the one with the retired medmind_knowledge collection

For each collection: its vector configuration, point count and the payload values that decide retrieval scope. No vectors are read, no
document text is printed, nothing is created, changed or deleted.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter

KEYS = ("tenant_id", "category", "language", "scope", "review_status", "source_type", "tenant_key", "provider_id")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url")
    parser.add_argument("--json")
    parser.add_argument("--max-points", type=int, default=50000)
    args = parser.parse_args(argv)
    from qdrant_client import QdrantClient

    if not args.url:
        from rag_agent.settings import load_settings
        from rag_agent.vector_store.qdrant import describe, open_client

        settings = load_settings()
        client, args.url = open_client(settings), describe(settings)
    else:
        client = QdrantClient(location=args.url)          # a URL, or ":memory:" for a self-test
    report = {"url": args.url, "collections": {}}
    for item in client.get_collections().collections:
        info = client.get_collection(item.name)
        vectors = info.config.params.vectors
        if hasattr(vectors, "size"):
            vector_config = {"size": vectors.size, "distance": str(vectors.distance)}
        else:
            vector_config = {name: {"size": v.size, "distance": str(v.distance)} for name, v in (vectors or {}).items()}
        sparse = list((info.config.params.sparse_vectors or {}).keys()) if getattr(info.config.params, "sparse_vectors", None) else []
        counts = {key: Counter() for key in KEYS}
        seen, offset = 0, None
        while seen < args.max_points:
            points, offset = client.scroll(item.name, limit=512, offset=offset, with_payload=list(KEYS), with_vectors=False)
            for point in points:
                payload = point.payload or {}
                for key in KEYS:
                    if key in payload:
                        counts[key][str(payload[key])] += 1
            seen += len(points)
            if offset is None:
                break
        report["collections"][item.name] = {
            "points": info.points_count, "vectors": vector_config, "sparse_vectors": sparse,
            "payload_counts": {k: dict(v.most_common(40)) for k, v in counts.items() if v},
        }
        print(f"\n== {item.name}: {info.points_count} points, vectors {vector_config}, sparse {sparse or '-'}")
        for key, values in counts.items():
            if values:
                print(f"   {key}: " + ", ".join(f"{k}={n}" for k, n in values.most_common(20)))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=1)
    return 0

