"""The Medical Information Agent: general, grounded medical education in Egyptian Arabic and English (Franco and mixed input
answered in Arabic, the conversation-language rule of the Booking Agent).

    emergency check (medmind.safety.guard) -> retrieval (medical document types, conversation scope) -> boundary (dose /
    interpretation / diagnosis: fixed notice + general passage) -> evidence? -> model answer (Qwen -> GPT, checked) or extractive answer

It never reads patient records, never changes booking state and never produces availability or prices. Its only link to booking is
``suggested_actions`` ({"type": "book_service", "service": <catalog name>} / {"type": "book_specialty", ...}): suggestions the Booking
Agent re-checks against its own catalog and MCP, never an instruction.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field

from rag_agent.medical_information.answer import Completer, extractive_answer, patient_text, write_answer
from rag_agent.medical_information.safety import GENERAL_INFO_LEAD, NOTICES, classify
from rag_agent.ingestion.chunking import title_for
from rag_agent.retrieval.hybrid import HybridRetriever, Retrieval
from rag_agent.knowledge.schema import MEDICAL_DOCUMENT_TYPES
from rag_agent.retrieval.scope import Visibility
from rag_agent.settings import KBSettings, load_settings

logger = logging.getLogger("uvicorn.error")

# ``message`` is what the patient reads: the explanation, or a safety notice. Its sources, each with its ``review_status``, are in ``sources`` for the API
# response. That the content is a graduation demo, not yet medically reviewed, is said ONCE by the window that shows the conversation, never in an answer.
INSUFFICIENT = {
    "ar": "ملقتش معلومة موثوقة عن ده في المعلومات الطبية المتاحة عندي، فمش هقدر أجاوب عليه. الأفضل تسأل دكتور مختص.",
    "en": "I couldn't find reliable information about this in the medical information available to me, so I can't answer it. "
          "A clinician is the right person to ask.",
}
UNAVAILABLE = {
    "ar": "المعلومات الطبية مش متاحة دلوقتي. جرّب تاني بعد شوية، أو اسأل الدكتور مباشرة.",
    "en": "Medical information isn't available right now. Please try again shortly, or ask a clinician directly.",
}
MEDICAL_TYPES = tuple(sorted(MEDICAL_DOCUMENT_TYPES))
# "what is X" asks for the definition: the document's own order (what it is -> why -> preparation -> results). Other questions
# ("do I need to fast for X?") get the sections retrieval ranked first.
_DEFINITION = re.compile(r"^\s*(?:what(?:'s| is| are)\b|define\b|explain\b|tell me about\b)|يعني (?:ا|إ)يه|(?:ا|إ)يه (?:هو|هي)|ما (?:هو|هي)|"
                         r"\bya3ni (?:eh|ehh|a)\b|\beh (?:howa|heya|hya)\b", re.I)


@dataclass
class MedicalAnswer:
    status: str                                    # answered | insufficient | boundary | emergency | unavailable
    message: str
    language: str
    sources: list[dict] = field(default_factory=list)
    topic: str | None = None
    document_id: str | None = None
    related_service: str | None = None
    related_specialty: str | None = None
    suggested_actions: list[dict] = field(default_factory=list)
    writer: str | None = None                      # model | extractive | fixed
    evidence: str | None = None
    degraded: str | None = None
    boundary: str | None = None
    timings_ms: dict = field(default_factory=dict)


# a Franco question word makes the message Egyptian Arabic, also when the test's name is all the rest ("sokkar tarakomy da eh")
_FRANCO_QUESTION = re.compile(r"\b(?:ya3ni|eh|ehh|leh|lazem|a3raf|ma3na|asoom|ma3lomat|by2ees|bey2ees|by3mel|bey3mel)\b", re.I)


def reply_language(message: str, established: str | None = None) -> str:
    """The conversation's language rule (medmind), plus the Franco question words of medical questions."""
    from medmind.engine.discovery.replies.doctor import conversation_language

    return "ar" if _FRANCO_QUESTION.search(message or "") else conversation_language(message, established)


async def retrieve_within(retriever: HybridRetriever, message: str, view: Visibility, k: int, seconds: float) -> Retrieval:
    """Retrieval with a deadline. When the dense channel is slow (first model load, busy CPU, remote Qdrant), the lexical channel
    answers instead: a topic named by its alias must not become "not available" because an embedding was late."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(retriever.retrieve, message, view, k), timeout=seconds)
    except (asyncio.TimeoutError, TimeoutError):
        logger.warning("medkb_dense_timeout seconds=%s", seconds)
        return await asyncio.to_thread(retriever.retrieve, message, view, k, dense_channel=False)


class MedicalInformationAgent:
    def __init__(self, retriever: HybridRetriever, *, models: Completer | None = None, settings: KBSettings | None = None, k: int = 6):
        self.retriever = retriever
        self.models = models
        self.settings = settings or load_settings()
        self.k = k

    async def answer(self, message: str, *, language: str | None = None, tenant_key: str | None = None) -> MedicalAnswer:
        started = time.perf_counter()
        lang = language if language in ("ar", "en") else reply_language(message)
        from medmind.safety.guard import check_message, reply_for

        alert = check_message(message)
        if alert is not None:
            return MedicalAnswer("emergency", reply_for(alert, lang), lang, writer="fixed")
        view = Visibility.from_settings(self.settings, tenant_key, document_types=MEDICAL_TYPES)
        try:
            found = await retrieve_within(self.retriever, message, view, self.k, self.settings.retrieval_timeout_seconds)
        except Exception as exc:  # noqa: BLE001 - includes LeakageError: never answer from a suspect retrieval
            logger.warning("medkb_retrieval_failed error_type=%s", type(exc).__name__)
            return MedicalAnswer("unavailable", UNAVAILABLE[lang], lang, writer="fixed", degraded="retrieval_failed")
        top = found.top
        meta = self._meta(top) if top and found.evidence else {}
        base = dict(language=lang, evidence=found.evidence, degraded=found.degraded, topic=meta.get("topic"),
                    document_id=meta.get("document_id"), related_service=meta.get("related_service"),
                    related_specialty=meta.get("related_specialty"), suggested_actions=self._suggestions(meta))
        boundary = classify(message)
        if boundary is not None:
            parts = [NOTICES[boundary.kind][lang]]
            sources = []
            if meta and meta.get("document_type") in ("lab_test_info", "medical_education"):
                passages = self._passages(found, lang, limit=1, document_order=True)   # what it IS, never the results section
                if passages:
                    parts.append(f"{GENERAL_INFO_LEAD[lang]} {patient_text(passages[0]['text'])}")
                    sources = [self._source(passages[0])]
            return MedicalAnswer("boundary", "\n\n".join(parts), sources=sources, writer="fixed", boundary=boundary.kind,
                                 timings_ms=self._timings(found, started), **base)
        if not found.evidence:
            return MedicalAnswer("insufficient", INSUFFICIENT[lang], writer="fixed", timings_ms=self._timings(found, started),
                                 **{**base, "suggested_actions": []})
        passages = self._passages(found, lang, limit=5, document_order=bool(_DEFINITION.search(message)))
        writer = "extractive"
        written = None
        if self.models is not None:
            try:
                written = await write_answer(self.models, message, passages, lang)
                writer = "model"
            except Exception as exc:  # noqa: BLE001 - both models failed or every answer was rejected
                logger.info("medkb_answer_extractive reason=%s", type(exc).__name__)
        if written is not None and not written.sufficient:
            return MedicalAnswer("insufficient", INSUFFICIENT[lang], writer="model", timings_ms=self._timings(found, started),
                                 **{**base, "suggested_actions": []})
        if written is None:
            written = extractive_answer([p for p in passages if p["document_id"] == passages[0]["document_id"]])
        cited = [passages[n - 1] for n in written.sources]
        sources = list({s["document_id"] + s["section"]: s for s in (self._source(p) for p in cited)}.values())
        return MedicalAnswer("answered", written.text, sources=sources, writer=writer, timings_ms=self._timings(found, started), **base)

    # ---- helpers
    def _meta(self, hit) -> dict:
        p = hit.payload
        return {k: p.get(k) for k in ("document_id", "topic", "related_service", "related_specialty", "document_type", "title")}

    def _passages(self, found: Retrieval, lang: str, limit: int, document_order: bool = False) -> list[dict]:
        """The top document's passages in the reply language - the sections retrieval ranked first, then the rest in document order -
        followed by the next documents' retrieved passages."""
        top_id = found.top.document_id
        document = self.retriever.lexical.by_document.get(top_id, [])
        same = [p for p in document if p["language"] == lang] or list(document)
        ranked_sections = [] if document_order else [h.payload["section"] for h in found.hits if h.document_id == top_id]
        first = {s: i for i, s in reversed(list(enumerate(ranked_sections)))}
        same.sort(key=lambda p: first.get(p["section"], len(first)))          # stable: the rest stays in document order
        others = [h.payload for h in found.hits if h.document_id != top_id and h.payload.get("language") == lang]
        chosen = same + others
        out = []
        for payload in chosen[:limit]:
            out.append({"chunk_id": payload["chunk_id"], "document_id": payload["document_id"], "section": payload["section"],
                        "text": payload["text"], "title": _title(payload, lang), "review_status": payload.get("review_status")})
        return out

    @staticmethod
    def _source(passage: dict) -> dict:
        return {"document_id": passage["document_id"], "title": passage["title"], "section": passage["section"],
                "review_status": passage.get("review_status")}

    @staticmethod
    def _suggestions(meta: dict) -> list[dict]:
        actions = []
        if meta.get("related_service"):
            actions.append({"type": "book_service", "service": meta["related_service"]})
        if meta.get("related_specialty"):
            actions.append({"type": "book_specialty", "specialty": meta["related_specialty"]})
        return actions

    @staticmethod
    def _timings(found: Retrieval, started: float) -> dict:
        return {**found.timings_ms, "total": round((time.perf_counter() - started) * 1000, 1)}


def _title(payload: dict, lang: str) -> str:
    return title_for(payload.get("title", ""), lang)
