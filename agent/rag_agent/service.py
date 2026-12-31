"""Provider (reception) knowledge for the provider chat: ``create_rag_service().answer(tenant_id=, query=, language=)``.

The same corpus, retriever, models and answer checks as the Medical Information Agent - no second pipeline, collection or model client.
It answers from the provider's own reception documents and the shared service / platform guidance. It never reads ``provider_profile``
documents: branches, doctors, specialties, services, prices, schedules and preparation come from SQL Server through MCP.

    1. a dose / own-result / diagnosis request -> the Medical Information Agent's fixed reply (an emergency was answered by the
       pipeline's own safety check before this route is asked)
    2. a price question -> "not available" here; the engine's catalog answers it
    3. provider + shared passages, in the conversation's tenant scope -> grounded answer (Qwen -> GPT, checked)
    4. nothing there, and the message is a question -> general medical education (the Medical Information Agent, its own evidence rule)
    5. nothing at all -> a clear "not available" answer, ``supported=False``
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Callable

from rag_agent.medical_information.agent import retrieve_within
from rag_agent.medical_information.answer import write_answer
from rag_agent.medical_information.prompts import RECEPTION_PROMPT
from rag_agent.medical_information.router import is_explanatory
from rag_agent.medical_information.runtime import shared
from rag_agent.medical_information.safety import classify
from rag_agent.ingestion.chunking import title_for
from rag_agent.retrieval.scope import Visibility

logger = logging.getLogger("uvicorn.error")

RECEPTION_TYPES = ("platform_guidance", "provider_faq", "service_info")
PASSAGES = 4
# a price is the live catalog's (SQL Server through MCP): no passage is even looked for
_PRICE_QUESTION = re.compile(r"\b(?:price[sd]?|costs?|how much (?:is|are|does|do|for)|b ?kam|bekam|se3r|as3ar)\b|(?<!\w)(?:بكام|بكم)(?!\w)|(?<!\w)(?:ال|ب)?(?:سعر(?!ات)|[أا]سعار|تكلف[ةه])", re.I)
NOT_FOUND = {"ar": "المعلومة دي مش متوفرة في معلومات المكان اللي عندي. تقدر تسأل الاستقبال مباشرة.",
             "en": "I couldn't find that in this provider's information. Reception can confirm it for you."}
UNAVAILABLE = {"ar": "مش قادر أجاوب من معلومات المكان حالياً.", "en": "I couldn't answer that from the provider's information right now."}


@dataclass
class RAGAnswer:
    answer: str
    supported: bool
    sources: list[str] = field(default_factory=list)              # titles of the documents the answer uses
    retrieved_chunks: list[dict] = field(default_factory=list)


class RAGService:
    def __init__(self, runtime: Callable[[], object]):
        self._runtime = runtime

    async def answer(self, *, tenant_id: str, query: str, language: str, limit: int = PASSAGES) -> RAGAnswer:
        if not (tenant_id or "").strip():
            raise ValueError("tenant_id is required.")
        if not (query or "").strip():
            raise ValueError("query is required.")
        lang = "en" if language == "en" else "ar"
        try:
            runtime = self._runtime()
            if runtime is None:
                raise RuntimeError("the knowledge base is not loaded")
            if classify(query) is not None:
                return await self._medical(runtime, tenant_id, query, lang)
            if _PRICE_QUESTION.search(query):
                return RAGAnswer(NOT_FOUND[lang], False)
            view = Visibility.from_settings(runtime.settings, tenant_id, document_types=RECEPTION_TYPES)
            found = await retrieve_within(runtime.retriever, query, view, 8, runtime.settings.retrieval_timeout_seconds)
        except Exception as exc:  # noqa: BLE001 - no knowledge base, or a suspect retrieval (LeakageError): never answer from it
            logger.warning("provider_knowledge_unavailable error_type=%s", type(exc).__name__)
            return RAGAnswer(UNAVAILABLE[lang], False)
        passages = self._passages(found, lang, runtime.settings.provider_min_dense_score, limit)
        written = None
        if passages and runtime.agent.models is not None:
            try:
                written = await write_answer(runtime.agent.models, query, passages, lang, prompt=RECEPTION_PROMPT)
            except Exception as exc:  # noqa: BLE001 - both models failed, or every answer was rejected: nothing is said rather than guessed
                logger.info("provider_knowledge_unanswered reason=%s", type(exc).__name__)
        if written is not None and written.sufficient:
            cited = [passages[n - 1] for n in written.sources]
            return RAGAnswer(written.text, True, list(dict.fromkeys(p["title"] for p in cited)), cited)
        # this route is also asked about messages that only start a booking ("محتاج أعمل تحليل"): those are never answered with education
        return await self._medical(runtime, tenant_id, query, lang) if is_explanatory(query) else RAGAnswer(NOT_FOUND[lang], False)

    @staticmethod
    def _passages(found, lang: str, minimum: float, limit: int) -> list[dict]:
        """Passages the dense channel found similar enough, or whose document the query names. Word overlap alone is not evidence."""
        kept = [h for h in found.hits if h.alias or (h.dense or 0.0) >= minimum]
        kept = [h for h in kept if h.payload["language"] == lang] or kept
        return [{"score": h.dense if h.dense is not None else 1.0, "chunk_id": h.payload["chunk_id"], "document_id": h.document_id,
                 "tenant_id": h.payload["tenant_key"], "title": _title(h.payload, lang), "category": h.payload["document_type"],
                 "section": h.payload["section"], "text": h.payload["text"], "content": h.payload["text"],
                 "review_status": h.payload["review_status"], "source_url": None} for h in kept[:limit]]

    @staticmethod
    async def _medical(runtime, tenant_id: str, query: str, lang: str) -> RAGAnswer:
        answer = await runtime.agent.answer(query, language=lang, tenant_key=tenant_id)
        if answer.status in ("answered", "boundary", "emergency"):
            return RAGAnswer(answer.message, True, list(dict.fromkeys(s["title"] for s in answer.sources)))
        return RAGAnswer(NOT_FOUND[lang], False)


def _title(payload: dict, lang: str) -> str:
    return title_for(payload.get("title", ""), lang)


def create_rag_service() -> RAGService:
    """Uses the process's one runtime (``rag_agent.lifecycle``), looked up at each question; cheap to create."""
    return RAGService(shared)
