"""MCP tools for phone verification by one-time code (F2 redesign). They only forward to the backend routes ``/patient-verification/...``;
the backend decides everything. A code proves control of a PHONE, nothing more: no national ID is a parameter of any of these tools.

``intent="book"``   : the phone the patient is registering for a new booking; the code is sent to it.
``intent="manage"`` : the phone the patient says is tied to an existing appointment; a code is sent only if an upcoming appointment of this
                      provider really has this phone, and the answer is the same either way.
``confirm`` returns the short-lived ``patient_credential``. It is meant for the agent RUNTIME (deterministic code), which keeps it and passes
it as the ``patient_credential`` argument of the phone-based booking tools for that phone only. It must never be shown to the model or to the
patient, and never be logged."""
from typing import Literal
from mcp_server.ids import EntityId, parse_entity_id

from mcp_server.backend_client import backend_client

_BASE = "/api/v1/patient-verification/challenges"


async def start_patient_verification(
    *,
    tenant_id: str,
    phone: str,
    intent: Literal["book", "manage", "cancel", "reschedule"],
    channel: Literal["whatsapp", "sms"] = "whatsapp",
    language: Literal["ar", "en"] = "ar",
):
    payload = {"phone": phone, "intent": intent, "channel": channel, "language": language}
    return await backend_client.request(tenant_id=tenant_id, method="POST", path=_BASE, json=payload)


async def confirm_patient_verification(*, tenant_id: str, challenge_id: EntityId, code: str):
    return await backend_client.request(tenant_id=tenant_id, method="POST", path=f"{_BASE}/{parse_entity_id(challenge_id, 'challenge_id')}/verify", json={"code": code})


async def revoke_patient_verification(*, tenant_id: str, challenge_id: EntityId):
    return await backend_client.request(tenant_id=tenant_id, method="POST", path=f"{_BASE}/{parse_entity_id(challenge_id, 'challenge_id')}/revoke", json={})