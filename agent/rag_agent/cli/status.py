"""The knowledge index: where it is, and whether it matches the knowledge base. Read-only.

  python -m rag_agent status             storage, collections, and the same compatibility check the server makes at start-up
  python -m rag_agent status --verify    also loads BGE-M3: re-embeds sample chunks, asks probe questions, measures hybrid latency
  python -m rag_agent status --backups   lists the local backups

Exit code 0 = the index matches (with --verify: and the probes passed). Local mode: stop the server first.
"""
from __future__ import annotations

import argparse
import time

from rag_agent.embeddings import get_embedder
from rag_agent.ingestion.index import plan_ingestion
from rag_agent.knowledge.corpus import load_corpus
from rag_agent.settings import load_settings
from rag_agent.vector_store.compatibility import check_index, sample_vectors
from rag_agent.vector_store.qdrant import StorageBusy, StorageMissing, close_all, describe, open_client

PROBES = (("What is a CBC test?", "shared/medical_education/lab_tests/cbc"),
          ("يعني إيه السكر التراكمي؟", "shared/medical_education/lab_tests/hba1c"),
          ("What does a cardiologist treat?", "shared/medical_education/specialties/cardiology"))
REBUILD = "python -m rag_agent ingest --collection medmind_kb_v3_r2 --apply"


def _verify(client, corpus, embedder, settings) -> bool:
    from rag_agent.retrieval.dense import dense_search
    from rag_agent.retrieval.hybrid import HybridRetriever
    from rag_agent.retrieval.scope import Visibility

    similarity = sample_vectors(client, settings.collection, corpus, embedder)
    ok = similarity >= 0.99
    print(f"  {'PASS' if ok else 'FAIL'}  stored vectors are this model's: lowest similarity {similarity:.4f}")
    view = Visibility.from_settings(settings, None)
    for question, expected in PROBES:
        hits = dense_search(client, settings.collection, embedder, question, view, 3)
        document, score = (hits[0][0].get("document_id"), hits[0][1]) if hits else (None, 0.0)
        passed = document == expected and score >= settings.min_dense_score
        ok = ok and passed
        print(f"  {'PASS' if passed else 'FAIL'}  probe {question!r} -> {document} (dense {score:.3f})")
    retriever = HybridRetriever(corpus, client=client, collection=settings.collection, embedder=embedder, min_dense_score=settings.min_dense_score)
    timings = []
    for i in range(20):                                             # different questions: the query cache must not answer
        started = time.perf_counter()
        retriever.retrieve(f"question {i} about a blood test and its result", view, 6)
        timings.append((time.perf_counter() - started) * 1000)
    timings.sort()
    print(f"  INFO  hybrid retrieval, question not cached: p50 {timings[10]:.1f} ms, p95 {timings[18]:.1f} ms")
    return ok


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rag_agent status", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--backups", action="store_true")
    parser.add_argument("--embedder", default="bge-m3", help="the embedder the index was built with (hashing: tests only)")
    args = parser.parse_args(argv)
    settings = load_settings()
    print(f"where={describe(settings)}  collection={settings.collection}")
    print(f"medical answers: {'on' if settings.medical_info else 'OFF (MEDMIND_MEDICAL_INFO; a value set in this window wins over .env)'}")
    if args.backups:
        from rag_agent.vector_store.backup import list_backups

        for path in list_backups(settings):
            print("  backup:", path)
    corpus = load_corpus()
    print(f"knowledge base {corpus.kb.version}: {len({c.document_id for c in corpus.chunks})} documents, {len(corpus.chunks)} chunks")
    try:
        client = open_client(settings)
    except (StorageMissing, StorageBusy) as exc:
        print(f"PROBLEM: {exc}")
        if isinstance(exc, StorageMissing):
            print("If the collection is in a Qdrant server, set MEDMIND_KB_MODE=remote.")
        return 1
    try:
        print("collections:", ", ".join(sorted(c.name for c in client.get_collections().collections)) or "(none)")
        embedder = get_embedder(args.embedder)                      # its name and size only: no model is loaded without --verify
        report = check_index(client, settings.collection, corpus, embedder)
        print(f"points: {report.points} of {report.expected}")
        for problem in report.problems:
            print("PROBLEM:", problem)
        for warning in report.warnings:
            print("note:", warning)
        ok = report.compatible
        if not ok and report.exists:
            summary = plan_ingestion(client, settings.collection, corpus, embedder).summary()
            print("difference:", ", ".join(f"{k} {summary[k]}" for k in ("add", "update", "unchanged", "stale")))
        if not ok:
            print(f"The server will not use this index. Build a new one: {REBUILD}\nthen set MEDMIND_KB_COLLECTION to its name.")
        elif args.verify:
            ok = _verify(client, corpus, embedder, settings)
    finally:
        close_all()
    print("RESULT:", "OK" if ok else "NOT READY")
    return 0 if ok else 1
