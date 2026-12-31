"""What went wrong with a provider call, without leaking a credential.

The adapters deliberately keep only the exception type. For a person running a
live check that is too little ("BadRequestError" does not say the model name is
wrong), so these wrappers record the status code and a scrubbed, shortened
message of every failed call. Scrubbing removes the configured keys and
anything shaped like a provider key; the prompt is never recorded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

_KEY_SHAPED = re.compile(r"\b(?:sk|gsk|xai|pk|rk)[-_][A-Za-z0-9_\-]{8,}|\bBearer\s+\S+", re.IGNORECASE)
MAX_MESSAGE_CHARS = 240


def scrub(text: str, secrets: tuple[str, ...] = ()) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[redacted]")

    text = _KEY_SHAPED.sub("[redacted]", text)
    text = " ".join(text.split())

    return text[:MAX_MESSAGE_CHARS]


@dataclass(frozen=True)
class ProviderFailure:
    provider: str
    error_type: str
    status_code: int | None
    message: str

    def line(self) -> str:
        status = f" status={self.status_code}" if self.status_code is not None else ""

        return f"{self.provider}: {self.error_type}{status}: {self.message}"


@dataclass
class FailureLog:
    secrets: tuple[str, ...] = ()
    failures: list[ProviderFailure] = field(default_factory=list)

    def record(self, provider: str, error: BaseException) -> None:
        status = getattr(error, "status_code", None)
        self.failures.append(
            ProviderFailure(
                provider=provider,
                error_type=type(error).__name__,
                status_code=status if isinstance(status, int) else None,
                message=scrub(str(error), self.secrets),
            )
        )


class DiagnosticGroq:
    """Wraps an ``AsyncGroq``; behaves the same and records failures."""

    def __init__(self, client: Any, log: FailureLog) -> None:
        self._client = client
        self._log = log
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> Any:
        try:
            return await self._client.chat.completions.create(**kwargs)
        except Exception as error:
            self._log.record("groq", error)
            raise


class _DiagnosticBound:
    def __init__(self, bound: Any, log: FailureLog) -> None:
        self._bound = bound
        self._log = log

    async def ainvoke(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return await self._bound.ainvoke(*args, **kwargs)
        except Exception as error:
            self._log.record("openai", error)
            raise


class DiagnosticChatModel:
    """Wraps a LangChain chat model; behaves the same and records failures."""

    def __init__(self, chat_model: Any, log: FailureLog) -> None:
        self._chat_model = chat_model
        self._log = log
        self.model_name = getattr(chat_model, "model_name", "unknown")

    def bind(self, **kwargs: Any) -> _DiagnosticBound:
        return _DiagnosticBound(self._chat_model.bind(**kwargs), self._log)