"""
How a Global turn refuses (TurnRefused: a status and a fixed detail, turned into HTTP by the router) and the patient-safe
words of a degraded answer (the planner or the catalog unavailable). No web framework here.

Folder 07B-2: moved here unchanged from app/api/routers/global_ai.py (see docs/FOLDER_07B2_GLOBAL_ENGINE.md).
"""
from __future__ import annotations

import logging
from typing import Any, Sequence

logger = logging.getLogger(__name__)


class TurnRefused(Exception):
    """
    A Global turn that cannot be answered as asked: an HTTP-like status (400, 404, 409, 422, 503) and a FIXED detail, never patient
    data. The router (app/api/routers/global_ai.py) turns it into exactly the HTTP answer it was before Folder 07B-2; a 503 of a chat
    turn becomes the patient-safe degraded answer (pipeline.DegradedAnswer).
    """

    def __init__(self, status_code: int, detail: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail)
        self.status_code, self.detail, self.headers = status_code, detail, headers


class PlanningUnavailable(TurnRefused):
    """
    p37: the planner models could not plan this message in time. Still HTTP 503 with the same detail (clients and monitoring retry
    on it), plus Retry-After and a short patient-facing reply in the patient's language. The session state, the shown lists and the
    conversation history are exactly as before this message: nothing was saved, searched or remembered for it.
    """

    def __init__(self, language: str) -> None:
        super().__init__(status_code=503, detail="Global AI understanding unavailable.", headers={"Retry-After": "2"})
        self.language = language


PLANNING_UNAVAILABLE_REPLY = {
    "ar": "معلش، حصل تأخير عندنا ومقدرتش أكمّل الطلب ده دلوقتي. ممكن نجرّب نفس الرسالة تاني بعد لحظات؟",
    "en": "Sorry, there was a delay on our side and I couldn't finish that just now. Could you send the same message again in a moment?",
}


# GA-3: any other 503 of a chat turn (the catalog behind MCP unreachable, the booking assistant unavailable, ...) gets the same safe
# shape as the planner failure: the SAME status and detail (clients and monitoring keep reading them), plus Retry-After, a short
# reply in the patient's language and retryable. Fixed words only: no error text, id or patient data is ever put in the reply.
CATALOG_UNAVAILABLE_REPLY = {
    "ar": "معلش، مقدرتش أوصل لبيانات الأماكن والمواعيد دلوقتي. ممكن تبعت رسالتك تاني بعد لحظات؟",
    "en": "Sorry, I couldn't reach the information about places and appointments just now. Could you send your message again in a moment?",
}


BOOKING_UNAVAILABLE_REPLY = {
    "ar": "معلش، مساعد الحجز مقدرش يكمّل دلوقتي. ممكن تبعت رسالتك تاني بعد لحظات؟",
    "en": "Sorry, the booking assistant couldn't continue just now. Could you send your message again in a moment?",
}


SERVICE_UNAVAILABLE_REPLY = {
    "ar": "معلش، الخدمة مش متاحة دلوقتي. ممكن تبعت رسالتك تاني بعد لحظات؟",
    "en": "Sorry, the service isn't available just now. Could you send your message again in a moment?",
}


def unavailable_kind(detail: str) -> str:
    """GA-3: which fixed reply a 503 detail gets (catalog / booking / service)."""
    if "discovery" in detail.lower():
        return "catalog"
    if detail.startswith("The booking assistant"):
        return "booking"
    return "service"


def degraded_answer(exc: TurnRefused, *, message: str, history: Sequence[Any] | None) -> tuple[str, str]:
    """GA-3: (detail, reply) of a 503 raised during a chat turn (the planner's own failure has PlanningUnavailable): the SAME detail,
    and a fixed reply in the patient's language. Moved unchanged from the router's unavailable_response."""
    from medmind.engine.discovery.replies.doctor import conversation_language

    try:
        language = conversation_language(message, history=history or ())
    except Exception:                                                         # the safe answer itself must never fail
        language = "ar"
    language = language if language in ("ar", "en") else "ar"
    detail = exc.detail if isinstance(exc.detail, str) else "Global AI unavailable."
    kind = unavailable_kind(detail)
    replies = {"catalog": CATALOG_UNAVAILABLE_REPLY, "booking": BOOKING_UNAVAILABLE_REPLY, "service": SERVICE_UNAVAILABLE_REPLY}[kind]
    logger.warning("global_chat_unavailable kind=%s", kind)
    return detail, replies[language]
