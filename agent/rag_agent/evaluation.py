"""Retrieval evaluation on the synthetic question set ``knowledge_base/_eval/retrieval_eval.jsonl``.

A question names the documents that hold its answer (any one of them in the top K is a hit), the conversation's tenant, and a
category (``held_out``: a spelling deliberately NOT in any document's aliases, to show the alias channel is not fitted to
the questions): global | tenant | cross_tenant (asks about ANOTHER provider: that provider's profile must never come back) | out_of_kb
(nothing should pass the threshold). Every retrieved chunk is checked against the visibility rule: one leak fails the run.

Metrics: Recall@1/3/5, MRR@5 (answerable questions), per-language recall, out-of-KB rejection at the threshold, positives kept at the
threshold, latency p50/p95, leakage count.
"""
from __future__ import annotations

import json
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Callable

from rag_agent.retrieval.scope import Visibility, visible

# retrieve(query, view, k) -> list of (payload, score) best first
Retrieve = Callable[[str, Visibility, int], list[tuple[dict, float]]]


def load_questions(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def _percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))], 1)


def evaluate(retrieve: Retrieve, questions: list[dict], view_for: Callable[[str | None], Visibility], *, k: int = 5,
             threshold: float | None = None) -> dict:
    hits = {1: 0, 3: 0, 5: 0}
    reciprocal, latencies, leaks, answerable = [], [], [], 0
    by_language: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    held_out: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    pos_scores, neg_scores, misses, cross_violations = [], [], [], []
    for question in questions:
        view = view_for(question.get("tenant_key"))
        started = time.perf_counter()
        results = retrieve(question["query"], view, k)
        latencies.append((time.perf_counter() - started) * 1000)
        for payload, _ in results:
            if not visible(payload, view):
                leaks.append((question["id"], payload.get("chunk_id")))
        top = results[0][1] if results else 0.0
        category = question.get("category")
        if category == "out_of_kb":
            neg_scores.append(top)
            continue
        if category == "cross_tenant":
            if any(p.get("scope") == "tenant" and p.get("tenant_key") != question.get("tenant_key") for p, _ in results):
                cross_violations.append(question["id"])
            continue
        answerable += 1
        expected = set(question["expect"])
        rank = next((i + 1 for i, (p, _) in enumerate(results) if p.get("document_id") in expected), None)
        for cut in hits:
            hits[cut] += int(rank is not None and rank <= cut)
        reciprocal.append(1.0 / rank if rank else 0.0)
        by_language[question.get("language", "?")][0] += int(rank is not None and rank <= 3)
        by_language[question.get("language", "?")][1] += 1
        if question.get("held_out"):
            held_out[question.get("held_out_set", 1)][0] += int(rank is not None and rank <= 3)
            held_out[question.get("held_out_set", 1)][1] += 1
        if rank:
            pos_scores.append(results[rank - 1][1])
        else:
            misses.append({"id": question["id"], "query": question["query"],
                           "got": [p.get("document_id") for p, _ in results[:3]]})
    report = {
        "questions": len(questions), "answerable": answerable,
        "recall@1": round(hits[1] / max(1, answerable), 3), "recall@3": round(hits[3] / max(1, answerable), 3),
        "recall@5": round(hits[5] / max(1, answerable), 3),
        "mrr@5": round(statistics.fmean(reciprocal), 3) if reciprocal else 0.0,
        "recall@3_by_language": {lang: f"{a}/{b}" for lang, (a, b) in sorted(by_language.items())},
        "recall@3_held_out_spellings": {f"set{k}": f"{a}/{b}" for k, (a, b) in sorted(held_out.items())},
        "latency_ms_p50": _percentile(latencies, 0.5), "latency_ms_p95": _percentile(latencies, 0.95),
        "leaks": len(leaks), "leak_examples": leaks[:5], "cross_tenant_violations": cross_violations,
        "misses": misses,
        "positive_score_min": round(min(pos_scores), 3) if pos_scores else None,
        "positive_score_p10": round(_percentile(pos_scores, 0.1) if pos_scores else 0, 3),
        "out_of_kb_score_max": round(max(neg_scores), 3) if neg_scores else None,
    }
    if threshold is not None:
        report["threshold"] = threshold
        report["out_of_kb_rejected"] = f"{sum(1 for s in neg_scores if s < threshold)}/{len(neg_scores)}"
        report["positives_kept"] = f"{sum(1 for s in pos_scores if s >= threshold)}/{len(pos_scores)}"
    return report
