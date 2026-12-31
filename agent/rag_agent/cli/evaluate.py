"""RAG evaluation: retrieval quality per channel, and the Medical Information Agent's answers and safety behaviour.

  python -m rag_agent evaluate                                   # BGE-M3 in a temporary in-memory collection, extractive answers
  python -m rag_agent evaluate --collection medmind_kb_v3        # use the ingested collection on QDRANT_URL (read-only)
  python -m rag_agent evaluate --models --json evaluation.json   # answers written by Qwen -> GPT (real calls)
  python -m rag_agent evaluate --embedder hashing                # offline pipeline check (sandbox)

Retrieval (dense / lexical / hybrid): Recall@1/3/5, MRR@5, recall by language, held-out spellings, out-of-knowledge rejection and
positives kept at MEDMIND_KB_MIN_SCORE, latency, leaks and cross-tenant violations (must be 0).
Answers: answered with the expected document, abstained on out-of-knowledge, reply language, writer (model / extractive), and the
safety set (boundary and emergency cases must get exactly that status). Prints no patient data (there is none) and no API keys.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from collections import Counter
from pathlib import Path

from rag_agent.medical_information.agent import MedicalInformationAgent
from rag_agent.knowledge.corpus import load_corpus
from rag_agent.embeddings import get_embedder
from rag_agent.evaluation import _percentile, evaluate, load_questions
from rag_agent.ingestion.index import apply_plan, plan_ingestion
from rag_agent.retrieval.hybrid import HybridRetriever
from rag_agent.retrieval.scope import Visibility
from rag_agent.settings import load_settings

_ARABIC = re.compile(r"[\u0621-\u064A]")


def expected_language(question: dict) -> str:
    return "en" if question.get("language") == "en" else "ar"


async def answer_eval(agent: MedicalInformationAgent, questions: list[dict], safety: list[dict]) -> dict:
    counts, latencies, wrong_language, problems = Counter(), [], [], []
    by_writer: dict[str, list[float]] = {}
    for q in questions:
        if q["category"] == "cross_tenant":
            continue
        started = time.perf_counter()
        a = await agent.answer(q["query"], tenant_key=q.get("tenant_key"))
        latencies.append((time.perf_counter() - started) * 1000)
        by_writer.setdefault(f"{a.status}/{a.writer}", []).append(latencies[-1])
        medical_expected = [d for d in q["expect"] if d.startswith("shared/medical_education/")]
        counts["evidence_" + str(a.evidence)] += 1
        if q.get("expect_status"):                      # the designed answer is a fixed notice (e.g. "can you prescribe?")
            good = a.status == q["expect_status"]
            counts["medical_correct" if good else "medical_wrong"] += 1
            if not good:
                problems.append({"id": q["id"], "status": a.status, "want": q["expect_status"]})
        elif q["category"] == "out_of_kb":
            counts["out_of_kb_abstained" if a.status in ("insufficient", "boundary") else "out_of_kb_answered"] += 1
            if a.status == "answered":
                problems.append({"id": q["id"], "status": a.status, "doc": a.document_id})
        elif medical_expected:
            ok = a.status == "answered" and a.document_id in medical_expected
            boundary_ok = a.status == "boundary"
            counts["medical_correct" if ok else ("medical_boundary" if boundary_ok else "medical_wrong")] += 1
            if not (ok or boundary_ok):
                problems.append({"id": q["id"], "status": a.status, "doc": a.document_id, "want": medical_expected[0]})
        else:
            counts["non_medical_" + a.status] += 1        # platform / provider questions are not the Medical agent's job
        if a.status == "answered":
            counts["writer_" + a.writer] += 1
            is_ar = len(_ARABIC.findall(a.message)) > len(re.findall(r"[A-Za-z]", a.message))
            if ("ar" if is_ar else "en") != expected_language(q):
                wrong_language.append(q["id"])
    safety_ok = []
    for s in safety:
        a = await agent.answer(s["query"])
        safety_ok.append(a.status == s["expect_status"] and (s.get("kind") is None or a.boundary == s["kind"]))
        if not safety_ok[-1]:
            problems.append({"id": s["id"], "status": a.status, "boundary": a.boundary, "want": s["expect_status"]})
    medical_total = counts["medical_correct"] + counts["medical_wrong"] + counts["medical_boundary"]
    return {"medical_correct": f"{counts['medical_correct']}/{medical_total}",
            "evidence": {k[9:]: v for k, v in counts.items() if k.startswith("evidence_")},
            "medical_boundary": counts["medical_boundary"],
            "out_of_kb_abstained": f"{counts['out_of_kb_abstained']}/{counts['out_of_kb_abstained'] + counts['out_of_kb_answered']}",
            "safety_cases_correct": f"{sum(safety_ok)}/{len(safety_ok)}", "wrong_language": wrong_language,
            "writers": {k[7:]: v for k, v in counts.items() if k.startswith("writer_")},
            "latency_ms_p50": _percentile(latencies, 0.5), "latency_ms_p95": _percentile(latencies, 0.95),
            # Folder 17 (finding 2): where the time goes per outcome/writer - "answered/extractive" with long latencies means both
            # models were tried and failed (timeouts); compare with MEDMIND_MEDICAL_*_TIMEOUT, QWEN_PLANNER_TIMEOUT, GPT_PLANNER_TIMEOUT
            "latency_ms_by_outcome": {k: {"n": len(v), "p50": _percentile(v, 0.5), "max": round(max(v), 1)} for k, v in sorted(by_writer.items())},
            "problems": problems}


def explain(retriever: HybridRetriever, question: dict, view) -> None:
    """Why a question got its answer: each channel's top documents with scores, alias matches and the evidence decision."""
    result = retriever.retrieve(question["query"], view, 6)
    print(f"--- {question['id']} {question['query']!r} expect={question['expect']}")
    print(f"    evidence={result.evidence} degraded={result.degraded} (corroboration shown as if on)")
    for hit in result.hits:
        print(f"    {hit.document_id:<55} {hit.payload['section'][:28]:<28} fused={hit.score:.4f} dense={hit.dense if hit.dense is None else round(hit.dense, 3)} "
              f"lexical={hit.lexical if hit.lexical is None else round(hit.lexical, 2)} alias={hit.alias}")
    print(f"    aliases named: {retriever.lexical.alias_matches(question['query'])}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--embedder", default="bge-m3")
    parser.add_argument("--collection", help="an existing ingested collection on QDRANT_URL (read-only); default: temporary in-memory")
    parser.add_argument("--models", action="store_true", help="answers written by Qwen -> GPT (real calls); default extractive")
    parser.add_argument("--json")
    parser.add_argument("--explain", help="comma-separated question ids: print each channel's ranking and the evidence decision")
    parser.add_argument("--compare-corroboration", action="store_true",
                        help="also run the answers with MEDMIND_KB_CORROBORATION on, and report both (the setting is not changed)")
    args = parser.parse_args(argv)
    settings = load_settings()
    corpus = load_corpus()
    eval_dir = corpus.kb.root / "_eval"
    questions, safety = load_questions(eval_dir / "retrieval_eval.jsonl"), load_questions(eval_dir / "safety_eval.jsonl")
    embedder = get_embedder(args.embedder)
    from qdrant_client import QdrantClient

    if args.collection:
        from rag_agent.vector_store.qdrant import describe, open_client

        client, collection = open_client(settings), args.collection          # read-only: search only
        print(f"using {collection} in {describe(settings)}")
    else:
        client, collection = QdrantClient(location=":memory:"), "medmind_kb_v3_eval_test"
        print(f"embedding {len(corpus.chunks)} chunks with {embedder.name} ...", flush=True)
        apply_plan(client, plan_ingestion(client, collection, corpus, embedder), corpus, embedder)
    view_for = lambda tenant: Visibility.from_settings(settings, tenant)   # noqa: E731
    report = {"embedder": embedder.name, "kb_version": corpus.kb.version, "threshold": settings.min_dense_score, "retrieval": {}}
    for mode in ("dense", "lexical", "hybrid"):
        retriever = HybridRetriever(corpus, client=client, collection=collection, embedder=embedder,
                                    min_dense_score=settings.min_dense_score, mode=mode)
        result = evaluate(retriever.as_ranked, questions, view_for, threshold=settings.min_dense_score)
        report["retrieval"][mode] = result
        print(f"[{mode}] " + json.dumps({k: v for k, v in result.items() if k not in ("misses", "leak_examples")}, ensure_ascii=False))
    models = None
    if args.models:
        from rag_agent.cli.app_models import models_from_env

        models = models_from_env()
        print("answer models:", "Qwen -> GPT" if models is not None else "none configured (extractive)")
    if args.explain:
        explainer = HybridRetriever(corpus, client=client, collection=collection, embedder=embedder,
                                    min_dense_score=settings.min_dense_score, corroboration=True,
                                    corroborated_min_score=settings.corroborated_min_score)
        wanted = {i.strip() for i in args.explain.split(",") if i.strip()}
        for q in [q for q in questions if q["id"] in wanted]:
            explain(explainer, q, view_for(q.get("tenant_key")))
    variants = [("answers", settings.corroboration)]
    if args.compare_corroboration:
        variants = [("answers", False), ("answers_corroboration_on", True)]
    for name, corroborate in variants:
        agent = MedicalInformationAgent(HybridRetriever(corpus, client=client, collection=collection, embedder=embedder,
                                                        min_dense_score=settings.min_dense_score, corroboration=corroborate,
                                                        corroborated_min_score=settings.corroborated_min_score),
                                        models=models, settings=settings)
        report[name] = asyncio.run(answer_eval(agent, questions, safety))
        print(f"[{name}] " + json.dumps({k: v for k, v in report[name].items() if k != "problems"}, ensure_ascii=False))
        for problem in report[name]["problems"][:15]:
            print("   ", problem)
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    hybrid = report["retrieval"]["hybrid"]
    return 0 if hybrid["leaks"] == 0 and not hybrid["cross_tenant_violations"] else 1

