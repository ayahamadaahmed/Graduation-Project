"""Embedding benchmark - dense retrieval only, on the synthetic question set.

  python -m rag_agent benchmark                         # BGE-M3 (the current model) and the hashing baseline
  python -m rag_agent benchmark --embedder bge-m3 --json benchmark.json

Each embedder gets its own temporary IN-MEMORY Qdrant collection (nothing is written to your Qdrant server), the V3 corpus is embedded,
and every question is searched with the conversation's scope filter. Reports Recall@1/3/5, MRR, per-language recall, latency,
leakage and the score gap between answerable and out-of-knowledge questions (used to calibrate the threshold). The hashing embedder is
a character n-gram baseline, not a candidate: it shows how much the semantic model adds.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from rag_agent.knowledge.corpus import load_corpus
from rag_agent.retrieval.dense import dense_search
from rag_agent.embeddings import get_embedder
from rag_agent.evaluation import evaluate, load_questions
from rag_agent.ingestion.index import apply_plan, plan_ingestion
from rag_agent.retrieval.scope import Visibility
from rag_agent.settings import load_settings


def run(embedder_name: str, corpus, questions, k: int) -> dict:
    from qdrant_client import QdrantClient

    client = QdrantClient(location=":memory:")
    embedder = get_embedder(embedder_name)
    collection = "medmind_kb_v3_bench_test"
    started = time.perf_counter()
    plan = plan_ingestion(client, collection, corpus, embedder)
    apply_plan(client, plan, corpus, embedder)
    index_seconds = time.perf_counter() - started
    settings = load_settings()
    report = evaluate(lambda q, view, kk: dense_search(client, collection, embedder, q, view, kk), questions,
                      lambda tenant: Visibility.from_settings(settings, tenant), k=k)
    return {"embedder": embedder.name, "dimension": embedder.dimension, "chunks": len(corpus.chunks),
            "index_seconds": round(index_seconds, 1), **report}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--embedder", action="append")
    parser.add_argument("--root")
    parser.add_argument("--questions")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--json")
    args = parser.parse_args(argv)
    corpus = load_corpus(args.root)
    questions = load_questions(Path(args.questions) if args.questions else corpus.kb.root / "_eval" / "retrieval_eval.jsonl")
    results = []
    for name in args.embedder or ["bge-m3", "hashing"]:
        print(f"== {name}: embedding {len(corpus.chunks)} chunks ...", flush=True)
        result = run(name, corpus, questions, args.k)
        results.append(result)
        print(json.dumps({k: v for k, v in result.items() if k != "misses"}, ensure_ascii=False))
        for miss in result["misses"][:10]:
            print("   miss", miss["id"], miss["query"], "->", miss["got"])
    if args.json:
        Path(args.json).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if all(r["leaks"] == 0 and not r["cross_tenant_violations"] for r in results) else 1

