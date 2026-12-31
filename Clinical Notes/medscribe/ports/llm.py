"""Async provider-independent LLM interface for clinical extraction.

It also holds the provenance record of the calls made for one request: an adapter that talks to a real provider reports each call
(``report_llm_call``) into the record that is open in the current task (``recording_llm_calls``), so the note can store which provider and
which model ACTUALLY answered -- the model the provider reported in its response, not merely the model that was configured -- and whether a
fallback happened. Nothing of the prompt or the reply is recorded.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator, List, Optional, Protocol, Sequence, Tuple


class LLMPort(Protocol):

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        """Return a JSON object as text, without saving clinical input."""
        ...


@dataclass(frozen=True)
class LLMCallRecord:
    """One provider call: who was asked, which model was requested, which model the provider SAID answered (None when its response did
    not say), and whether the call succeeded."""

    provider: str
    requested_model: str
    reported_model: Optional[str]
    succeeded: bool


_CALLS: ContextVar[Tuple[List[LLMCallRecord], ...]] = ContextVar("medscribe_llm_calls", default=())


@contextmanager
def recording_llm_calls() -> Iterator[List[LLMCallRecord]]:
    """Collect the provider calls made inside this block (in this task and the tasks it starts). Blocks nest: a call is recorded in every
    block that is open (the extractor keeps one per attempt, so the answer it KEEPS is attributed to the attempt that gave it)."""

    calls: List[LLMCallRecord] = []
    token = _CALLS.set((*_CALLS.get(), calls))

    try:
        yield calls
    finally:
        _CALLS.reset(token)


def report_llm_call(record: LLMCallRecord) -> None:
    """Called by a provider adapter once per call. Does nothing outside ``recording_llm_calls``."""

    for calls in _CALLS.get():
        calls.append(record)


NOT_REPORTED = " (requested; the provider did not report the model)"


def answered_by(calls: Sequence[LLMCallRecord]) -> Optional[Tuple[str, str]]:
    """(provider, model) of the call that produced the answer -- the last successful one -- or None when no provider call was recorded
    (a scripted model). The provider says when it answered after another provider failed ("openai (fallback after groq failed)"); the model is
    the one the provider reported, else the requested one marked as such. Each at most 100 characters (the stored fields' limit)."""

    answered = [i for i, call in enumerate(calls) if call.succeeded]

    if not answered:
        return None

    last = calls[answered[-1]]
    failed = [call.provider for call in calls[: answered[-1]] if not call.succeeded and call.provider != last.provider]
    provider = last.provider + (f" (fallback after {failed[-1]} failed)" if failed else "")
    model = last.reported_model or (last.requested_model[: 100 - len(NOT_REPORTED)] + NOT_REPORTED)   # the marker is never cut off

    return provider[:100], model[:100]
