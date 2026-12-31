"""Building the knowledge subsystem for a running process. One instance per process, built lazily on first use.

``build_runtime`` loads the corpus (content rules enforced), opens Qdrant through ``rag_agent.vector_store.qdrant.open_client`` (Folder 16: local
persistent storage by default, or a server; search only, never created here), uses the existing BGE-M3 model, and returns the
retriever and the Medical Information Agent. If the corpus is missing or invalid it raises; if the index is missing, busy or Qdrant /
the model is unavailable, the retriever still works in lexical mode (``degraded``).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from rag_agent.medical_information.agent import MedicalInformationAgent
from rag_agent.knowledge.corpus import Corpus, load_corpus
from rag_agent.retrieval.hybrid import HybridRetriever
from rag_agent.settings import KBSettings, load_settings
from rag_agent.vector_store.compatibility import IndexReport, check_index

logger = logging.getLogger("uvicorn.error")


@dataclass
class Runtime:
    corpus: Corpus
    retriever: HybridRetriever
    agent: MedicalInformationAgent
    settings: KBSettings
    index: IndexReport | None = None        # None: no index could be opened


def build_runtime(*, models: Any = None, root=None, client=None, embedder=None, settings: KBSettings | None = None) -> Runtime:
    settings = settings or load_settings()
    corpus = load_corpus(root)
    if client is None:
        from rag_agent.vector_store.qdrant import describe, open_client

        try:
            client = open_client(settings)
        except Exception as exc:  # noqa: BLE001 - missing / busy index, unreachable server: lexical retrieval only
            logger.error("medkb_dense_off where=%s reason=%s detail=%s", describe(settings), type(exc).__name__, str(exc)[:200])
    index = None
    if client is not None and embedder is not None:
        try:
            index = check_index(client, settings.collection, corpus, embedder)
        except Exception as exc:  # noqa: BLE001 - an index that cannot be read is not used
            logger.error("medkb_dense_off where=%s reason=%s", settings.collection, type(exc).__name__)
            client = None
        if index is not None and not index.compatible:
            logger.error("medkb_index_incompatible collection=%s problems=%s - dense retrieval is OFF, lexical retrieval continues; "
                         "build a new versioned collection (see rag_agent/README.md)", settings.collection, "; ".join(index.problems)[:600])
            client = None
        elif index is not None and index.warnings:
            logger.warning("medkb_index_warnings collection=%s %s", settings.collection, "; ".join(index.warnings)[:300])
    retriever = HybridRetriever(corpus, client=client, collection=settings.collection, embedder=embedder,
                                min_dense_score=settings.min_dense_score, corroboration=settings.corroboration,
                                corroborated_min_score=settings.corroborated_min_score)
    agent = MedicalInformationAgent(retriever, models=models, settings=settings)
    logger.info("medkb_runtime_ready kb_version=%s chunks=%d mode=%s collection=%s dense=%s answer_models=%s", corpus.kb.version,
                len(corpus.chunks), settings.mode, settings.collection, client is not None and embedder is not None, models is not None)
    return Runtime(corpus=corpus, retriever=retriever, agent=agent, settings=settings, index=index)


_shared: Runtime | None = None


def share(runtime: Runtime | None) -> None:
    """The one runtime of this process (``rag_agent.lifecycle``): the chat stage and the provider knowledge route use the same one."""
    global _shared
    _shared = runtime


def shared() -> Runtime | None:
    return _shared
