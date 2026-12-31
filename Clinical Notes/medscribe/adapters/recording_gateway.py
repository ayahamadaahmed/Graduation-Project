"""A gateway for tests and demos that SENDS NOTHING: it records what it was given and answers as it was told to.

This is not an integration. A test that passes with it shows that the outreach service hands over the right authorized request, at
most once per request, and handles a refusal or a failure correctly. It shows nothing about any booking, notification or calling system.
"""

from __future__ import annotations

import asyncio

from medscribe.ports.outreach_gateway import GatewayReceipt, GatewayRejected, OutreachDispatch


class RecordingGateway:

    def __init__(self, *, name: str = "recording") -> None:
        self._name = name
        self.dispatches: list[OutreachDispatch] = []  # every call, including repeats
        self._receipts: dict[str, str] = {}  # idempotency key -> receipt: a repeat of a key returns the same receipt, as a real gateway must
        self._reject: str | None = None
        self._fail: BaseException | None = None
        self._delay: float = 0.0

    def reject_with(self, code: str | None) -> None:
        self._reject = code

    def fail_with(self, error: BaseException | None) -> None:
        self._fail = error

    def delay(self, seconds: float) -> None:
        self._delay = seconds

    @property
    def delivered(self) -> int:
        """How many distinct requests the gateway would have delivered (a repeated key counts once)."""

        return len(self._receipts)

    async def send(self, dispatch: OutreachDispatch) -> GatewayReceipt:
        self.dispatches.append(dispatch)

        if self._delay:
            await asyncio.sleep(self._delay)

        if self._reject is not None:
            raise GatewayRejected(self._reject)

        if self._fail is not None:
            raise self._fail

        reference = self._receipts.setdefault(dispatch.idempotency_key, f"{self._name}:{len(self._receipts) + 1}")

        return GatewayReceipt(reference)
