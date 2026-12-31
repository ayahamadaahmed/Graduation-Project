"""Short spoken sentences for the phone: trusted provider facts, reworded. It finds nothing and decides nothing.

Component 2: the wording comes through the shared model layer, Qwen first and GPT as the fallback, inside one short time limit (a caller is
waiting). A sentence is used only when it keeps every trusted name and the exact price and adds no number or price of its own. Otherwise,
and when no model answers in time, the caller says the server's own fixed sentence (None is returned).
"""
from __future__ import annotations

import logging
import re
from typing import Any

from medmind.models import budget as budgets
from medmind.models.requests import InvalidModelOutput, ModelPair

logger = logging.getLogger("uvicorn.error")

_PRICE_WORDS = re.compile(r"(?i)جنيه|جنيهات|دولار|\begp\b|\bpounds?\b|\bprice\b|\bcosts?\b|سعر|بسعر|مجان|\bfree\b")
_EXTRA_TEXT_LIMIT = 160        # words around the names: a greeting and a question, not another list
_LONGEST_LIST, _LONGEST_DETAILS = 320, 220

_SYSTEM = ("You word trusted facts of a healthcare provider as ONE short, natural spoken sentence of a phone receptionist. Use only the facts "
           "given. Say every service name exactly as written. Never add, change or guess a service, price, doctor, branch, time, availability or "
           "medical statement. No greeting, no list, no markdown. Return only the sentence.")


def _plain(text: str) -> str:
    return " ".join(str(text).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")).casefold().split())


def grounded_service_reply(reply: str, names: list[str]) -> bool:
    """D6: a reworded service list is used only when it says every trusted name as written, adds no number and no price, and is
    not much longer than the names. Otherwise the server's own sentence is used. (A service invented in words only, inside that
    length, is what these checks cannot see.)"""
    said = _plain(reply)
    wanted = [_plain(name) for name in names]
    if not all(name in said for name in wanted):
        return False
    rest = said
    for name in sorted(wanted, key=len, reverse=True):
        rest = rest.replace(name, " ")
    return not re.search(r"\d", rest) and not _PRICE_WORDS.search(rest) and len(" ".join(rest.split())) <= _EXTRA_TEXT_LIMIT


def _grounded_details(reply: str, name: str, price: str) -> bool:
    """The exact price when there is one, and no other number."""
    said = _plain(reply)
    if price and _plain(price) not in said:
        return False
    rest = said.replace(_plain(name), " ")
    if price:
        rest = rest.replace(_plain(price), " ")
    return not re.search(r"\d", rest)


class QwenResponseVerbalizer:
    """``client``, ``model`` and ``service_tier`` are the application's Qwen connection; ``use_fallback`` adds its GPT model."""

    def __init__(self, *, client: Any, model: str, service_tier: str, timeout_seconds: float = 0.8, max_tokens: int = 100) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero.")
        if max_tokens <= 0:
            raise ValueError("max_tokens must be greater than zero.")
        self.client, self.model, self.service_tier = client, model, service_tier
        self.timeout = self.timeout_seconds = timeout_seconds
        self.max_tokens = max_tokens
        self.fallback: Any = None

    def use_fallback(self, model: Any) -> "QwenResponseVerbalizer":
        if self.fallback is None:
            self.fallback = model
        return self

    async def _say(self, facts: str, language: str, usable) -> str | None:
        def parse(text: str) -> str:
            sentence = " ".join(text.split())
            if not sentence or not usable(sentence):
                raise InvalidModelOutput("not grounded in the facts")
            return sentence

        models = ModelPair(primary=self, fallback=self.fallback, max_tokens=self.max_tokens, label="verbalizer", temperature=0.4,
                           primary_timeout=self.timeout_seconds, fallback_timeout=max(1.0, self.timeout_seconds), fallback_attempts=1, answer="text")
        asked = f"Language: {'English' if language == 'en' else 'Egyptian Arabic'}\n{facts}"
        try:
            with budgets.scope("verbalizer", self.timeout_seconds + max(1.0, self.timeout_seconds), record=False):
                return await models.complete(_SYSTEM, asked, parse)
        except Exception as exc:  # noqa: BLE001 - the fixed sentence is always there
            logger.info("response_verbalizer_fixed_sentence reason=%s", type(exc).__name__)
            return None

    async def verbalize_services(self, *, service_names: list[str], language: str, has_more: bool) -> str | None:
        names = [name.strip() for name in service_names if isinstance(name, str) and name.strip()]
        if not names:
            return None
        facts = "Services:\n" + "\n".join(f"- {name}" for name in names) + f"\nMore services exist: {'yes, say so' if has_more else 'no'}"
        return await self._say(facts, language, lambda s: len(s) <= _LONGEST_LIST and grounded_service_reply(s, names))

    async def verbalize_service_details(self, *, service_name: str, price_text: str | None, service_type: str | None, language: str) -> str | None:
        name, price, kind = ((value or "").strip() for value in (service_name, price_text, service_type))
        if not name:
            return None
        facts = f"Service: {name}\nPrice: {price or 'not known, do not mention a price'}\nType: {kind or 'not known'}"
        return await self._say(facts, language, lambda s: len(s) <= _LONGEST_DETAILS and _grounded_details(s, name, price))
