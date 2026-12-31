"""Chunking. Evaluated choice: STRUCTURE-BASED chunks, deterministic.

The knowledge base is written in small sections, one per language, so a (section, language) block is already a coherent semantic
unit (V3: median ~150 characters, max ~330, measured on the 610 chunks). An LLM semantic chunker was
evaluated and retired: it gives the same boundaries here at a model cost per document and without determinism. A block longer than ``MAX_CHARS`` is split at paragraph, then sentence boundaries; nothing is ever cut mid-sentence and no
text is duplicated between chunks.

The text that is EMBEDDED carries its context ("title - section" in the chunk's language) so a short answer paragraph is still found by
a question naming the test; the text that is STORED and CITED is the passage itself.
"""
from __future__ import annotations

import re

from rag_agent.knowledge.ids import chunk_id_for, content_hash
from rag_agent.knowledge.markdown import Section
from rag_agent.knowledge.schema import Chunk, DocumentMeta

MAX_CHARS = 1200
_SENTENCE = re.compile(r"(?<=[.!?؟。])\s+")


def _pieces(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    units: list[str] = []
    for paragraph in [p.strip() for p in text.split("\n\n") if p.strip()]:
        units.extend([paragraph] if len(paragraph) <= max_chars else [s.strip() for s in _SENTENCE.split(paragraph) if s.strip()])
    chunks, current = [], ""
    for unit in units:
        candidate = f"{current}\n\n{unit}" if current else unit
        if current and len(candidate) > max_chars:
            chunks.append(current)
            current = unit
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def title_for(meta: DocumentMeta | str, language: str) -> str:
    """'English | العربي' titles: the part in the chunk's language."""
    title = meta if isinstance(meta, str) else meta.title
    parts = [p.strip() for p in title.split("|")]
    if len(parts) == 2:
        return parts[1] if language == "ar" else parts[0]
    return title


def chunk_document(meta: DocumentMeta, sections: list[Section], *, max_chars: int = MAX_CHARS) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in sections:
        for index, piece in enumerate(_pieces(section.text, max_chars)):
            chunk_id = chunk_id_for(meta.document_id, section.heading, section.language, index)
            chunks.append(Chunk(
                chunk_id=chunk_id, document_id=meta.document_id, section=section.heading, language=section.language,
                chunk_index=index, text=piece,
                content_hash=content_hash(piece, meta.title, section.heading, meta.scope, meta.tenant_key or "", meta.document_type,
                                          meta.review_status, meta.environment, meta.content_version, ",".join(meta.aliases),
                                          meta.topic or "", meta.related_service or ""),
                meta=meta,
            ))
    ids = [c.chunk_id for c in chunks]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{meta.path}: two sections produce the same chunk id (duplicate section heading in one language)")
    return chunks


def embedding_text(chunk: Chunk) -> str:
    return f"{title_for(chunk.meta, chunk.language)} - {chunk.section}\n{chunk.text}"
