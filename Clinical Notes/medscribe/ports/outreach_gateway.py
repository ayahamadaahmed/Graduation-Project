"""What leaves this system: the interfaces to the booking system, the notification system and the outbound calling system.

Nothing in the Clinical Notes agent knows how a patient is reached. A gateway is a small adapter, owned by the team that owns the
system behind it, that takes ONE authorized outreach request and returns a receipt or raises. This module is the whole contract;
**no real gateway exists yet**. Until one is configured, sending is refused (``INTEGRATION_UNAVAILABLE``) and the request stays
authorized. ``RecordingGateway`` (adapters/recording_gateway.py) is for tests and demos: it records what it was given and sends nothing.

What a gateway must do (this is the missing contract to agree with the owners of each system):

* **Idempotency.** ``dispatch.idempotency_key`` is the id of the outreach request and is the same on every retry of that request. The
  gateway must deliver at most one message, call or booking per key. A retry after a timeout is safe only because of this.
* **Recipient.** The gateway resolves the recipient from ``patient_ref`` and ``tenant_id`` in its own system, honouring the patient's
  contact preferences and opt-outs. This agent never holds a phone number, an address or a contact detail.
* **Refusal.** A definite "no" (no contact on file, the patient opted out, the slot is gone) is ``GatewayRejected`` with a short code.
  Any other failure (timeout, crash, an unreadable answer) is an unknown outcome: the service records it as such and the request
  can be sent again with the same key.
* **Receipt.** ``GatewayReceipt.reference`` is the gateway's own identifier of what it accepted (1 to 128 characters of letters,
  digits and ``_ - . : / = +``). It is stored; it is never a message body.
* **Content.** ``dispatch.content`` is the wording a clinician authorized. The gateway must not alter it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from medscribe.domain.follow_up import FollowUpKind, FollowUpPriority
from medscribe.domain.outreach import OutreachChannel


@dataclass(frozen=True)
class OutreachDispatch:
    outreach_id: str
    idempotency_key: str  # always equal to outreach_id; named so for what the gateway must do with it
    tenant_id: str
    patient_ref: str
    doctor_ref: str  # the clinician who authorized it
    channel: OutreachChannel
    language: str  # "ar" or "en"
    content: str = field(repr=False)
    item_kind: FollowUpKind = FollowUpKind.OTHER
    priority: FollowUpPriority = FollowUpPriority.ROUTINE
    timeframe_days: int | None = None
    due_on: date | None = None


@dataclass(frozen=True)
class GatewayReceipt:
    reference: str


class GatewayRejected(Exception):
    """The gateway refused this request for a reason that retrying will not change. ``code`` is short and PHI-free."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class OutreachGateway(Protocol):

    async def send(self, dispatch: OutreachDispatch) -> GatewayReceipt:
        ...


@dataclass(frozen=True)
class OutreachGateways:
    """The gateway of each channel. A channel without one cannot be sent: there is no default."""

    booking: OutreachGateway | None = None
    notification: OutreachGateway | None = None
    voice_call: OutreachGateway | None = None

    def for_channel(self, channel: OutreachChannel) -> OutreachGateway | None:
        return {
            OutreachChannel.BOOKING: self.booking,
            OutreachChannel.NOTIFICATION: self.notification,
            OutreachChannel.VOICE_CALL: self.voice_call,
        }[channel]
