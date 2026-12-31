"""The bridge between the chat pipeline and the Medical Information Agent.

One ``MedicalChat`` per process (``rag_agent.lifecycle`` installs it at start-up; the pipeline stage reads ``current()``). Switch: ``MEDMIND_MEDICAL_INFO``
("on" by default, "off": the stage returns at once and every turn is the Booking Agent's).

What it keeps per conversation (in process, bounded, 30-minute expiry, no patient data): the turn count, the last medical topic (topic
key, title, catalog service name) - for the follow-up ("do I need to fast for it?") and the hand-off ("book this test tomorrow") - and,
for the NEXT turn only, the request behind the question the reply ended with ("shall I continue with the booking?"), so that a plain
"yes" reaches the Booking Agent as that request. Text with a phone / national-id shaped number is never kept. It never reads or writes booking state, verification data, locks, idempotency keys or the journal.

If the knowledge base cannot be loaded the bridge stays OFF and the chat works exactly as before (one log line). Any error inside a
medical turn returns the agent's "not available" answer; it never fails the booking turn.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from rag_agent.medical_information.agent import MedicalAnswer, reply_language
from rag_agent.medical_information.router import Decision, decide
from rag_agent.settings import load_settings

logger = logging.getLogger("uvicorn.error")
MEMORY_SECONDS = 1800
MEMORY_SESSIONS = 5000

# ``current()`` and ``route`` / ``answer`` are the contract with the conversation engine (medmind): do not rename them or change the arguments here alone.
# A reply is the explanation alone. It does not say that a booking is still open (the response's ``booking_progress`` does, and the engine keeps the booking) and
# offers none by itself; "احجزلي التحليل ده" after it is understood without an offer. The one addition: the patient's OWN second request in the same message.
CONTINUE_REQUEST = {"ar": "وبالنسبة لباقي طلبك، تحب أكمل فيه دلوقتي؟", "en": "About the rest of your request: shall I continue with it now?"}
RESEND_REQUEST = {"ar": "وبالنسبة لباقي طلبك، ابعته تاني في رسالة لوحده وأكمل معاك.",
                  "en": "About the rest of your request: please send it again on its own and I'll continue."}

_installed: "MedicalChat | None" = None


def enabled() -> bool:
    return load_settings().medical_info


def current() -> "MedicalChat | None":
    return _installed if (_installed is not None and enabled()) else None


def install(chat: "MedicalChat | None") -> "MedicalChat | None":
    global _installed
    _installed = chat
    return chat


@dataclass
class MedicalTurn:
    decision: Decision
    answer: MedicalAnswer | None = None
    reply: str = ""
    offer: str | None = None        # the request a "yes" to this reply's last question means (the stage keeps it, if the reply is shown)


class _Memory:
    def __init__(self):
        self._items: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()

    def tick(self, key: str) -> tuple[int, dict | None]:
        now = time.monotonic()
        with self._lock:
            item = self._items.pop(key, None)
            if item is None or now - item["at"] > MEMORY_SECONDS:
                item = {"turns": 0, "topic": None, "offer": None}
            item["turns"] += 1
            offer, item["offer"] = item["offer"], None                  # an offer lives for exactly one turn
            item["at"] = now
            self._items[key] = item
            while len(self._items) > MEMORY_SESSIONS:
                self._items.popitem(last=False)
            memory = {**(item["topic"] or {}), **({"offer": offer} if offer else {})}
            return item["turns"], (memory or None)

    def turns(self, key: str) -> int:
        with self._lock:
            item = self._items.get(key)
            return int(item["turns"]) if item else 0

    def remember(self, key: str, topic: dict) -> None:
        with self._lock:
            if key in self._items:
                self._items[key]["topic"] = topic

    def offer(self, key: str, text: str) -> None:
        with self._lock:
            if key in self._items:
                self._items[key]["offer"] = {"text": text, "turn": self._items[key]["turns"]}


class MedicalChat:
    def __init__(self, runtime):
        self.runtime = runtime
        self.memory = _Memory()

    def route(self, key: str, message: str) -> Decision | None:
        """Counts the turn and decides; None = the Booking Agent's turn, unchanged."""
        turn, memory = self.memory.tick(key)
        try:
            decision = decide(self.runtime.retriever, message, memory, turn)
        except Exception as exc:  # noqa: BLE001 - routing never breaks a booking turn
            logger.warning("medkb_route_failed error_type=%s", type(exc).__name__)
            return None
        if decision is not None:
            logger.info("medical_route kind=%s reason=%s", decision.kind, decision.reason)
        return decision

    async def answer(self, key: str, decision: Decision, *, established_language: str | None, tenant_key: str | None,
                     pending: str | None) -> MedicalTurn:
        """``pending``: a booking is open: its own next step is not mixed with the rest of this message."""
        runtime = self.runtime
        answer = await runtime.agent.answer(decision.query, language=reply_language(decision.query, established_language), tenant_key=tenant_key)
        if answer.status in ("answered", "boundary") and answer.topic:
            self.memory.remember(key, {"topic": answer.topic, "turn": self.memory.turns(key), "related_service": answer.related_service,
                                       "title": _topic_title(runtime, answer.document_id, answer.language)})
        parts, offer = [answer.message], None
        lang = answer.language
        if answer.status == "emergency":
            pass                                                            # nothing is added to an emergency reply
        elif pending is None and decision.reason in ("mixed", "boundary") and decision.continuation:
            service = f" ({answer.related_service})" if decision.continuation_bare and answer.related_service else ""
            parts.append(CONTINUE_REQUEST[lang])
            offer = decision.continuation + service
        elif pending is None and decision.reason == "mixed":
            parts.append(RESEND_REQUEST[lang])
        logger.info("medical_answer status=%s writer=%s evidence=%s degraded=%s boundary=%s topic=%s total_ms=%s", answer.status,
                    answer.writer, answer.evidence, answer.degraded, answer.boundary, answer.topic, answer.timings_ms.get("total"))
        return MedicalTurn(decision=decision, answer=answer, reply="\n\n".join(parts), offer=offer)


def response_fields(turn: MedicalTurn, *, booking_progress: dict | None) -> dict[str, Any]:
    """The additive fields of a medical answer, as ``GlobalChatResponse`` and ``AIChatResponse`` declare them."""
    answer = turn.answer
    return {"agent": "medical_information", "response_type": f"medical_{answer.status}", "sources": list(answer.sources),
            "suggested_actions": list(answer.suggested_actions), "booking_progress": booking_progress}


def _topic_title(runtime, document_id: str | None, language: str) -> str | None:
    from rag_agent.ingestion.chunking import title_for

    for chunk in runtime.corpus.chunks:
        if chunk.document_id == document_id:
            return title_for(chunk.meta, language)
    return None
