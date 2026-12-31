"""MedMind knowledge ingestion. DRY RUN unless --apply.

  python -m rag_agent ingest                                        plan only: add / update / unchanged / stale (creates nothing)
  python -m rag_agent ingest --collection medmind_kb_v3_r2 --apply  backup first, then build a NEW collection version
  python -m rag_agent ingest --apply --in-place [--allow-remove]    change an existing collection instead (not the normal way)
  python -m rag_agent ingest --apply --snapshot                     remote mode: Qdrant snapshot of the collection first
  python -m rag_agent ingest --export chunks.jsonl                  write the chunks (text + metadata, no vectors) for review

An existing collection that differs from the knowledge base is never changed silently: a new version keeps the old one for rollback.
After a new version: set MEDMIND_KB_COLLECTION to its name and restart. Where the index is comes from rag_agent.settings; in local mode
stop the server first. Other options: --root, --qdrant-url URL|:memory:, --embedder bge-m3|hashing (hashing: tests only, *_test
collections), --no-backup, --report FILE (default logs\\medkb_ingest_*.json).

Never writes to medmind_knowledge or any non-versioned collection; never recreates or drops a collection; refuses a knowledge base with
content-rule errors and a collection built with another embedding model. Prints no document text.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from rag_agent.knowledge.corpus import KnowledgeBaseInvalid, load_corpus
from rag_agent.embeddings import get_embedder
from rag_agent.ingestion.index import IngestionRefused, apply_plan, plan_ingestion
from rag_agent.knowledge.paths import backend_root
from rag_agent.settings import load_settings


def main(argv=None) -> int:
    settings = load_settings()
    parser = argparse.ArgumentParser()
    parser.add_argument("--root")
    parser.add_argument("--collection", default=settings.collection)
    parser.add_argument("--qdrant-url", help="a server URL or :memory: (overrides MEDMIND_KB_MODE)")
    parser.add_argument("--no-backup", action="store_true")
    parser.add_argument("--embedder", default="bge-m3")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--in-place", action="store_true", help="change an existing collection (default: only a new version is written)")
    parser.add_argument("--allow-remove", action="store_true")
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--export")
    parser.add_argument("--report")
    args = parser.parse_args(argv)

    try:
        corpus = load_corpus(args.root)
    except KnowledgeBaseInvalid as exc:
        print("REFUSED: the knowledge base has errors (python -m rag_agent check lists them):")
        for problem in exc.problems[:20]:
            print("  ", problem)
        return 2
    print(f"knowledge base {corpus.kb.version} at {corpus.kb.root}: {len(corpus.chunks)} chunks")
    if args.export:
        with open(args.export, "w", encoding="utf-8") as handle:
            for chunk in corpus.chunks:
                handle.write(json.dumps(chunk.payload(), ensure_ascii=False) + "\n")
        print(f"exported {len(corpus.chunks)} chunks to {args.export}")

    from qdrant_client import QdrantClient

    from rag_agent.vector_store.backup import backup
    from rag_agent.vector_store.qdrant import StorageBusy, StorageMissing, close_all, describe, open_client

    report_backup = None
    if args.qdrant_url:
        client, where = QdrantClient(location=args.qdrant_url), args.qdrant_url
    else:
        where = describe(settings)
        try:
            client = open_client(settings)
        except StorageMissing:
            client = QdrantClient(location=":memory:")            # an index that does not exist yet: everything is "add"
            where += " (does not exist yet)"
        except StorageBusy as exc:
            print(f"REFUSED: {exc}")
            return 2
    print(f"index: {where}")
    embedder = get_embedder(args.embedder)
    try:
        plan = plan_ingestion(client, args.collection, corpus, embedder)
    except PermissionError as exc:
        print(f"REFUSED: {exc}")
        return 2
    summary = plan.summary()
    print(f"plan for {args.collection} ({'exists' if plan.exists else 'will be created'}): add {summary['add']}, update "
          f"{summary['update']}, unchanged {summary['unchanged']}, stale {summary['stale']}"
          + ("" if args.allow_remove or not plan.stale else " (stale points are KEPT without --allow-remove)"))
    for problem in plan.problems:
        print(f"PROBLEM: {problem}")
    report = {"mode": "apply" if args.apply else "dry-run", "where": where, "backup": str(report_backup) if report_backup else None,
              "plan": summary,
              "stale_ids": plan.stale, "changed_ids": [c.chunk_id for c in plan.add + plan.update]}
    changes = len(plan.add) + len(plan.update) + (len(plan.stale) if args.allow_remove else 0)
    if plan.exists and changes and (plan.unchanged or plan.update or plan.stale) and not args.in_place:
        plan.problems.append(f"{args.collection} exists and differs from the knowledge base: build a new version instead "
                             "(--collection medmind_kb_v3_r2), or add --in-place to change this one")
        print(f"PROBLEM: {plan.problems[-1]}")
    code = 0 if not plan.problems else 2
    if args.apply and not plan.problems and changes and not args.qdrant_url and settings.mode == "local":
        close_all()                                               # the files are copied while nothing has them open
        if not args.no_backup:
            report_backup = backup(settings)
            report["backup"] = str(report_backup) if report_backup else None
            print(f"backup: {report_backup}" if report_backup else "backup: nothing to back up yet (first ingestion)")
        client = open_client(settings, create=True)
    if args.apply and not plan.problems:
        if args.snapshot and plan.exists and not args.qdrant_url and settings.mode == "local":
            print("snapshot: not available in local mode (the automatic file backup above is the local equivalent)")
        elif args.snapshot and plan.exists:
            snapshot = client.create_snapshot(args.collection)
            report["snapshot"] = getattr(snapshot, "name", str(snapshot))
            print(f"snapshot: {report['snapshot']}")
        try:
            report["result"] = apply_plan(client, plan, corpus, embedder, allow_remove=args.allow_remove)
            print("applied:", json.dumps({k: report["result"][k] for k in ("created", "removed", "kept_stale", "points_after", "verified", "seconds")}))
        except IngestionRefused as exc:
            print(f"FAILED: {exc}")
            code = 3
    target = Path(args.report) if args.report else backend_root() / "logs" / f"medkb_ingest_{datetime.now():%Y%m%d_%H%M%S}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"report: {target}")
    if not args.qdrant_url:
        close_all()                                            # releases the local storage lock
    return code

