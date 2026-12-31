"""MCP tools for a patient's own online consultation (Clinical Notes). They only forward to existing backend routes; the backend decides everything.

    start_consultation_verification   sends a one-time code to the phone of the online appointment (intent ``join``). ``confirm_patient_verification`` then gives a
                                      credential for the patient's own consultation ONLY: it can never book, view, cancel or reschedule, and a booking credential never opens these tools
    get_my_consultation_status        is this consultation open, who has consented, may it be recorded. Four fixed words, nothing else

Deliberately NOT available through MCP, here or in ``backend_credentials``: transcripts, audio, room tokens, notes, a patient's record, giving or withdrawing consent, and
starting, editing, approving or rejecting a note. Consent and approval are acts of the person on the signed-in portal page; the call itself runs on LiveKit."""
from typing import Literal

from mcp_server.backend_client import backend_client
from mcp_server.ids import EntityId, parse_entity_id
from mcp_server.tools.verification import start_patient_verification

_BASE = "/api/v1/patient-consultations"
_WORDS = {"status": ("open", "closing", "closed", "failed"), "doctor": ("none", "granted", "withdrawn"), "patient": ("none", "granted", "withdrawn")}


async def start_consultation_verification(*, tenant_id: str, phone: str, channel: Literal["whatsapp", "sms"] = "whatsapp", language: Literal["ar", "en"] = "ar"):
    return await start_patient_verification(tenant_id=tenant_id, phone=phone, intent="join", channel=channel, language=language)


async def get_my_consultation_status(*, tenant_id: str, consultation_id: EntityId) -> dict:
    cid = parse_entity_id(consultation_id, "consultation_id")
    state = await backend_client.request(tenant_id=tenant_id, method="POST", path=f"{_BASE}/{cid}/state", json={})
    # an allow-list: whatever the backend may add to this answer one day never reaches an agent by itself
    words = {k: state.get(k) if isinstance(state, dict) and state.get(k) in allowed else "unknown" for k, allowed in _WORDS.items()}
    return {
        "consultation_id": cid,
        "status": words["status"],
        "doctor_consent": words["doctor"],
        "patient_consent": words["patient"],
        "recording_authorized": isinstance(state, dict) and state.get("recording_authorized") is True,
    }
