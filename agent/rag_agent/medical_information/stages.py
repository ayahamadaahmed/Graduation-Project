"""The Medical RAG's stage in the ONE chat pipeline (``medmind.engine.discovery.turn.pipeline``), at the shared order's ``read_by_code``
position: after safety and the conversation lock, before the Booking Agent's turn. Code decides (``router``); no model is called to route.

Both chat APIs run it: the Global chat, and a provider's own chat, which is the same conversation on that provider's line. On a line the
answer keeps to that provider's tenant and offers what THIS place does; the tenant is the verified one of the line, never the message's.

An explanatory medical question, or a dose / own-result / diagnosis request, is answered here. The booking context is only read, to know
whether a booking is in progress; it is never written, so a booking is neither reset nor confirmed; ``booking_progress`` in the response says that it is open.
A booking message that refers to the last medical topic ("book this test tomorrow", "احجزلي التحليل ده بكرة"), or a "yes" to the question a
medical reply ended with, continues as the Booking Agent's turn with the request spelled out. While a booking is in progress neither a
"yes" nor a mixed message is taken from the Booking Agent (only a dose question still gets its safety notice).

``MEDMIND_MEDICAL_INFO=off`` or a knowledge base that did not load: the stage returns at once and every turn is the Booking Agent's.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("uvicorn.error")
_ONLY_WHEN_IDLE = frozenset({"offer_accepted", "mixed"})


def _engine_remembers(context, request) -> str | None:
    """What the conversation engine itself remembers of the reply the patient read last: "offer" (it knows what a "yes" means), "service" (it
    knows which test "احجزه" means), or None. Its own reading needs no model and keeps the catalog's name, so it always goes first."""
    from medmind.engine.discovery.turn.common import last_assistant_reply

    about = getattr(context, "asked_about", None)
    if about is None or not about.said or not str(last_assistant_reply(request) or "").startswith(about.said):
        return None
    if about.service:
        # it keeps the patient's own words: a spelling the catalog does not know ("soret dam") is better asked by the catalog's name from here
        from medmind.engine.discovery.planning.lab_tests import reading_terms

        if not reading_terms(about.service).concept_forms:
            return None
    return "offer" if about.offer else "service" if about.service else None


async def global_medical_stage(turn):
    from rag_agent.medical_information import chat as medical

    bridge = medical.current()
    if bridge is None:
        return None
    work = turn.work
    # The Global session rules come first and stay the Booking Agent's: a tenant header (400), no session store (503) or an unknown
    # session (404) is refused by its own validation in the next stage - this stage then does nothing.
    if getattr(work, "x_tenant_id", None) is not None:
        return None
    store = getattr(getattr(work.request.app, "state", None), "medmind_global_state_store", None)
    if store is None:
        return None
    try:
        context, _ = await store.get_global_context(session_id=work.payload.session_id)
    except Exception:  # noqa: BLE001 - PermissionError = unknown session: the next stage answers 404
        return None
    key = "global:" + str(work.payload.session_id)
    decision = bridge.route(key, work.payload.message)
    in_progress = bool(context is not None and (context.handoff is not None or context.pending_question is not None
                                                or getattr(context, "provider_selection", None) is not None
                                                or context.selected_option_id is not None))
    if decision is None or (in_progress and decision.reason in _ONLY_WHEN_IDLE):
        return None
    if decision.kind == "referent":
        known = _engine_remembers(context, work.request)
        if known == "offer" or (known == "service" and decision.reason == "referent"):
            return None
        work.payload = work.payload.model_copy(update={"message": decision.query})
        turn.message = decision.query
        return None
    from medmind.engine.discovery.session.line import line_of
    from medmind.engine.discovery.turn.api import GlobalChatResponse

    line = line_of(work.request)
    try:
        answered = await bridge.answer(key, decision, established_language=getattr(context, "conversation_language", None),
                                       tenant_key=line.tenant_key if line is not None else None, pending="in_progress" if in_progress else None)
    except Exception as exc:  # noqa: BLE001 - the booking turn runs as before
        logger.warning("global_medical_turn_failed error_type=%s", type(exc).__name__)
        return None
    offer = getattr(answered, "offer", None)               # optional: the contract of a turn is decision, answer and reply
    if offer:
        bridge.memory.offer(key, offer)
    turn.notes["agent"] = "medical_information"
    return GlobalChatResponse(session_id=work.payload.session_id, action="answer", reply=answered.reply, providers=[],
                              applied_filters=[], pending_filters=[],
                              **medical.response_fields(answered, booking_progress={"in_progress": in_progress}))
