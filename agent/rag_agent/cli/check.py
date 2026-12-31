"""MedMind knowledge base check (read-only).   python -m rag_agent check [--root PATH]

Prints the knowledge-base root (rag_agent/knowledge_base), its version, and per scope / document type /
language counts of the passages the reader finds; reports every document that fails the format or metadata rules and every content
rule finding (rag_agent.knowledge.validate: personal data, prices or availability in general content, doses, duplicates). It reads files only: no
Qdrant, no model, no database. Exit code 1 when the root is missing, a document is invalid, or a content rule reports an error.
"""
from __future__ import annotations

import argparse
from collections import Counter

from rag_agent.knowledge.markdown import DocumentFormatError, read_document
from rag_agent.knowledge.paths import KnowledgeBaseNotFound, iter_documents, kb_root, open_kb
from rag_agent.knowledge.validate import validate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root")
    args = parser.parse_args(argv)
    print(f"knowledge base root: {kb_root(args.root)}")
    try:
        kb = open_kb(args.root)
    except KnowledgeBaseNotFound as exc:
        print(f"PROBLEM: {exc}")
        return 1
    counts = {name: Counter() for name in ("scope", "document_type", "language", "review_status", "tenant_key")}
    problems, documents, passages, read = [], 0, 0, []
    for file in iter_documents(kb.root):
        try:
            meta, sections = read_document(kb.root, file, kb.manifest)
        except (DocumentFormatError, ValueError) as exc:
            problems.append(str(exc))
            continue
        documents += 1
        read.append((meta, sections))
        for section in sections:
            passages += 1
            counts["scope"][meta.scope] += 1
            counts["document_type"][meta.document_type] += 1
            counts["language"][section.language] += 1
            counts["review_status"][meta.review_status] += 1
            counts["tenant_key"][meta.tenant_key or "(global)"] += 1
    print(f"version {kb.version}: {documents} documents, {passages} passages")
    for name, values in counts.items():
        print(f"  {name}: " + ", ".join(f"{k}={n}" for k, n in sorted(values.items())))
    findings = validate(read)
    for problem in problems:
        print(f"PROBLEM: {problem}")
    for finding in findings:
        print(f"{finding.level.upper()}: {finding.rule} {finding.where}: {finding.detail}")
    errors = len(problems) + sum(1 for f in findings if f.level == "error")
    print("RESULT:", "OK" if not errors else f"{errors} error(s)")
    return 1 if errors else 0

