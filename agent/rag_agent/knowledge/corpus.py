"""The knowledge base as chunks: read every document, run the content rules, chunk. One function, used by ingestion, evaluation and
the lexical index, so they always see the same corpus."""
from __future__ import annotations

from dataclasses import dataclass

from rag_agent.ingestion.chunking import chunk_document
from rag_agent.knowledge.markdown import DocumentFormatError, read_document
from rag_agent.knowledge.paths import KnowledgeBaseInfo, iter_documents, open_kb
from rag_agent.knowledge.schema import Chunk
from rag_agent.knowledge.validate import Finding, validate


class KnowledgeBaseInvalid(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__(f"{len(problems)} knowledge base error(s): " + "; ".join(problems[:5]))
        self.problems = problems


@dataclass(frozen=True)
class Corpus:
    kb: KnowledgeBaseInfo
    chunks: list[Chunk]
    findings: list[Finding]

    @property
    def by_id(self) -> dict[str, Chunk]:
        return {c.chunk_id: c for c in self.chunks}


def load_corpus(root=None, *, strict: bool = True) -> Corpus:
    kb = open_kb(root)
    documents, problems = [], []
    for file in iter_documents(kb.root):
        try:
            documents.append(read_document(kb.root, file, kb.manifest))
        except (DocumentFormatError, ValueError) as exc:
            problems.append(str(exc))
    findings = validate(documents)
    problems += [f"{f.rule} {f.where}: {f.detail}" for f in findings if f.level == "error"]
    if problems and strict:
        raise KnowledgeBaseInvalid(problems)
    chunks = [chunk for meta, sections in documents for chunk in chunk_document(meta, sections)]
    return Corpus(kb=kb, chunks=chunks, findings=findings)
