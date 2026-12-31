"""MCP tools for the phone-based booking routes (F2 redesign): the ONLY patient tools. Each needs the verified-PHONE credential of the current
call (bound by the server from the ``patient_credential`` argument) for the SAME phone as in the arguments. A national ID is a parameter only
of ``confirm_patient_booking``, as a claim typed for a NEW booking; it authorizes nothing."""
from typing import Literal
from mcp_server.ids import EntityId, parse_entity_id

from mcp_server.backend_client import backend_client

_BASE = "/api/v1/patient-bookings"
BookingChannel = Literal["web", "mobile", "voice", "whatsapp"]


async def confirm_patient_booking(
    *,
    tenant_id: str,
    national_id: str,
    patient_name: str,
    phone: str,
    slot_id: EntityId,
    service_id: EntityId,
    idempotency_key: str,
    channel: BookingChannel,
    preferred_language: Literal["ar", "en"] = "ar",
    notes: str | None = None,
):
    payload = {"national_id": national_id, "patient_name": patient_name, "phone": phone, "preferred_language": preferred_language,
               "slot_id": parse_entity_id(slot_id, "slot_id"), "service_id": parse_entity_id(service_id, "service_id"), "channel": channel, "notes": notes}
    return await backend_client.request(tenant_id=tenant_id, method="POST", path=f"{_BASE}/confirm", json=payload, idempotency_key=idempotency_key)


async def confirm_patient_lab_booking(
    *,
    tenant_id: str,
    national_id: str,
    patient_name: str,
    phone: str,
    lab_slot_id: EntityId,
    service_ids: list[EntityId],
    idempotency_key: str,
    channel: BookingChannel,
    preferred_language: Literal["ar", "en"] = "ar",
    notes: str | None = None,
):
    """L-2: ONE lab time with its tests (1 to 5), the same credential rules as ``confirm_patient_booking``; the national ID is a claim."""
    payload = {"national_id": national_id, "patient_name": patient_name, "phone": phone, "preferred_language": preferred_language,
               "lab_slot_id": parse_entity_id(lab_slot_id, "lab_slot_id"), "service_ids": [parse_entity_id(item, "service_ids") for item in service_ids], "channel": channel, "notes": notes}
    return await backend_client.request(tenant_id=tenant_id, method="POST", path=f"{_BASE}/lab/confirm", json=payload,
                                        idempotency_key=idempotency_key)


async def get_verified_patient_profile(*, tenant_id: str, phone: str, national_id: str):
    """p45: the display name and preferred language the caller may reuse (match only for the national ID's own record with THIS verified phone
    and a profile at this provider); the same shape otherwise."""
    return await backend_client.request(tenant_id=tenant_id, method="POST", path=f"{_BASE}/profile", json={"phone": phone, "national_id": national_id})


async def list_my_bookings(*, tenant_id: str, phone: str, language: Literal["ar", "en"] = "ar", limit: int = 10):
    return await backend_client.request(tenant_id=tenant_id, method="POST", path=f"{_BASE}/list", json={"phone": phone, "language": language, "limit": limit})


async def cancel_my_booking(*, tenant_id: str, phone: str, appointment_reference: str, idempotency_key: str, reason: str | None = None):
    return await backend_client.request(tenant_id=tenant_id, method="POST", path=f"{_BASE}/{appointment_reference}/cancel",
                                        json={"phone": phone, "reason": reason}, idempotency_key=idempotency_key)


async def reschedule_my_booking(*, tenant_id: str, phone: str, appointment_reference: str, new_slot_id: EntityId, idempotency_key: str, reason: str | None = None):
    return await backend_client.request(tenant_id=tenant_id, method="POST", path=f"{_BASE}/{appointment_reference}/reschedule",
                                        json={"phone": phone, "new_slot_id": parse_entity_id(new_slot_id, "new_slot_id"), "reason": reason}, idempotency_key=idempotency_key)
