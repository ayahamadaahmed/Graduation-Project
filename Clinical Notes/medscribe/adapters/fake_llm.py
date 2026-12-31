
"""Deterministic in-memory LLM for unit tests; never calls a network."""

from __future__ import annotations

from collections.abc import Sequence


class FakeLLM:

    def __init__(
        self,
        responses: Sequence[str],
    ) -> None:

        self._responses = list(responses)
        self.calls = 0

    async def generate_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:

        self.calls += 1

        if not self._responses:
            raise RuntimeError(
                "No FakeLLM response configured"
            )

        return self._responses.pop(0)
