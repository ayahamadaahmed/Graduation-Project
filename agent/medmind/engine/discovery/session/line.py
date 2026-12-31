"""One provider's own line on the Global engine (the provider chat API): the same conversation, kept to ONE verified provider.

Who the provider is comes from the caller's credential (the route), never from the conversation. Two independent things keep it there:
  * ``LineExecutor``: every public catalog call of the turn is made for this provider only, and a row of any other provider is dropped.
    Whatever a message, a model or an old session says, the engine cannot see another place;
  * ``pinned`` / ``on_line``: the conversation starts, and stays, with this place chosen, so the patient is never asked which place.
Bookings, moves and cancellations were already kept to the credential's providers by the bridge (``global_allowed_tenants``).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from medmind.engine.discovery.session.context import DisplayedProvider, GlobalDiscoveryContext, GlobalSearchCriteria

logger = logging.getLogger("uvicorn.error")

LAB = "diagnostic_lab"


@dataclass(frozen=True)
class ProviderLine:
    entry: DisplayedProvider                                       # the verified provider: id, official names, type, sector
    tenant_key: str
    knowledge: Callable[[str, str], Awaitable[str | None]] | None = None   # what the provider published about itself (hours, prices, rules)

    @property
    def provider_id(self) -> str:
        return str(self.entry.provider_id)

    @property
    def laboratory(self) -> bool:
        return self.entry.org_type == LAB

    def name(self, language: str) -> str:
        from medmind.engine.discovery.replies.doctor import display_name

        return display_name(self.entry.model_dump(mode="json"), language)


def line_of(request: Any) -> ProviderLine | None:
    return getattr(request.state, "global_line", None)


# ------------------------------------------------------------------------------------------------ the catalog, for this provider only
class LineExecutor:
    """The read-only Global tools of one turn, for one provider."""

    def __init__(self, executor: Any, line: ProviderLine) -> None:
        self._executor, self._line = executor, line

    def __getattr__(self, name: str) -> Any:
        return getattr(self._executor, name)

    async def call(self, name: str, **arguments: Any) -> Any:
        own, asked = self._line.provider_id, arguments.get("provider_id")
        if asked is not None and str(asked) != own:
            return []
        if name == "list_global_providers":
            entry = self._line.entry
            if arguments.get("org_type") not in (None, entry.org_type):
                return []
            return [{"id": own, "name": entry.provider_name, "name_ar": entry.provider_name_ar, "slug": self._line.tenant_key, "org_type": entry.org_type,
                     "default_language": "ar", "sector_type": entry.sector_type}]
        if asked is None:
            arguments["provider_id"] = int(own) if own.isdigit() else own
        found = await self._executor.call(name, **arguments)
        if isinstance(found, dict) and isinstance(found.get("result"), list):
            found = found["result"]
        if not isinstance(found, list):
            return found                                           # an error, read by the caller as every other
        return [row for row in found if isinstance(row, dict) and str(row.get("provider_id")) == own]


# ------------------------------------------------------------------------------------------------ the conversation, at this provider
def pinned(context: GlobalDiscoveryContext | None, line: ProviderLine, *, session_id: str) -> GlobalDiscoveryContext:
    """The conversation with this place chosen; unchanged when it already is."""
    if context is None:
        return GlobalDiscoveryContext(session_id=session_id, criteria=GlobalSearchCriteria(booking_type="discovery", provider_id=line.entry.provider_id),
                                      selected_provider=line.entry)
    chosen = context.selected_provider
    if chosen is not None and str(chosen.provider_id) == line.provider_id and str(context.criteria.provider_id) == line.provider_id:
        return context
    return context.model_copy(update={
        "selected_provider": line.entry, "criteria": context.criteria.model_copy(update={"provider_id": line.entry.provider_id}), "left_providers": ()})


def on_line(plan: Any, line: ProviderLine, message: str) -> tuple[Any, bool]:
    """(the plan at this provider, whether the patient asked for another place)."""
    from medmind.engine.discovery.choice.identity import resolve_provider_reference

    update: dict[str, Any] = {"provider_reference": None, "sector_type": None, "org_types": [line.entry.org_type] if plan.action == "search" else []}
    from medmind.engine.discovery.turn.named import place_words

    named = plan.provider_reference or place_words(plan, message, None)[0]      # the model's quote, or a place's name read by code
    elsewhere = False
    if named:
        shown = [{"provider_id": line.provider_id, "provider_name": line.entry.provider_name, "provider_name_ar": line.entry.provider_name_ar, "shown_number": 1}]
        elsewhere = resolve_provider_reference(named, shown).status != "resolved" and not _only_a_kind(named)
    if line.laboratory:
        if plan.action == "search":
            update["booking_type"] = "lab"
    elif plan.lab_tests:                                           # a test at a hospital is one of its services
        update.update(booking_type="doctor", lab_tests=None, service_query=plan.service_query or plan.lab_tests[0])
    elif plan.action == "search":
        update["booking_type"] = "doctor"
    if plan.search_scope == "new":
        update["search_scope"] = None if not any((plan.specialty, plan.doctor_name, plan.service_query, plan.lab_tests)) else "new"
    return plan.model_copy(update=update), elsewhere


def _only_a_kind(named: str) -> bool:
    """"المستشفى", "عندكم", "the clinic": no name in it."""
    from medmind.entity_resolution import normalize

    plain = {"المستشفي", "مستشفي", "العياده", "عياده", "المركز", "مركز", "المعمل", "معمل", "عندكم", "عندكو", "هنا", "المكان", "ده", "دي", "the", "a", "your",
             "hospital", "clinic", "center", "centre", "lab", "laboratory", "here", "place", "this", "mostashfa", "3eyada", "ma3mal", "hena", "3andoko", "3andokom"}
    return all(word in plain for word in normalize(named).split())


def only_here_text(line: ProviderLine, language: str) -> str:
    name = line.name(language)
    return (f"من هنا بنحجز في {name} بس. نكمل هناك؟ ممكن نقول التخصص أو الدكتور أو اليوم المطلوب." if language != "en" and not line.laboratory else
            f"من هنا بنحجز في {name} بس. نكمل هناك؟ ممكن نقول التحليل أو اليوم المطلوب." if language != "en" else
            f"From here we can only book at {name}. Shall we go on there? You can name {'the test' if line.laboratory else 'the specialty, the doctor'} or the day.")


def opening_text(line: ProviderLine, language: str, message: str = "", *, first: bool = True) -> str:
    """Said when the message asked for nothing (a greeting, "عايز أحجز", "شكرا"). The place is named once, at the start."""
    from medmind.engine.discovery.replies.reception import said_thanks, welcome_back

    if said_thanks(message):
        return welcome_back(language)
    name = line.name(language)
    if language == "en":
        return (f"Welcome to {name}. " if first else "Sure. ") + ("Which test is needed?" if line.laboratory else "Which specialty or doctor is needed?")
    return (f"أهلاً بحضرتك في {name}. " if first else "") + ("التحليل المطلوب إيه؟" if line.laboratory else "محتاجين أنهي تخصص أو دكتور؟")


async def line_answer(*, payload: Any, request: Any, context: GlobalDiscoveryContext, version: int, store: Any, reply: str, language: str) -> Any:
    """A fixed answer of this line: the conversation goes on as it was."""
    from medmind.engine.discovery.session.adapter import GlobalTurnAdapter
    from medmind.engine.discovery.turn.api import GlobalChatResponse
    from medmind.engine.discovery.turn.outcomes import TurnRefused

    kept = context.model_copy(update={"conversation_language": language})
    try:
        await store.save_global_context(session_id=payload.session_id, context=kept, expected_version=version)
    except RuntimeError as exc:
        raise TurnRefused(status_code=409, detail="Conversation was updated concurrently. Please retry your message.") from exc
    request.state.global_reply_fixed = True
    memory = getattr(request.app.state, "medmind_global_memory", None)
    if memory is not None:
        try:
            await GlobalTurnAdapter(memory=memory).remember_exchange(trusted_session_id=payload.session_id, context=kept, user_message=payload.message,
                                                                     assistant_reply=reply)
        except Exception:  # noqa: BLE001 - the answer does not depend on the history
            logger.exception("global_conversation_history_write_failed")
    return GlobalChatResponse(session_id=payload.session_id, action="clarify", reply=reply, providers=[], applied_filters=["provider_id"], pending_filters=[])


async def published(line: ProviderLine, message: str, language: str) -> str | None:
    """What the provider published about itself that answers this message; None when nothing does, or it cannot be read now."""
    if line.knowledge is None:
        return None
    try:
        return await line.knowledge(message, language)
    except Exception as exc:  # noqa: BLE001 - the ordinary answer stays
        logger.warning("global_line_knowledge_unavailable error_type=%s", type(exc).__name__)
        return None
