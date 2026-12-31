"""Adapters between the agent workflows and the phone-based MCP tools (F2 redesign, 2026-11-03).

The workflows were written around national-ID tools. A service can no longer reach a patient or an appointment through a national ID, so:

  * ``lookup_patient``, ``resolve_patient`` and ``update_patient_profile`` are answered HERE, locally, without any call: nothing about a stored
    patient is ever read, and no patient record is created before the phone is verified. The "patient" the workflow works with is only what the
    caller typed in this conversation (``PENDING_PATIENT_ID``); the booking is created later, after the one-time code, by
    ``confirm_patient_booking`` (which registers the patient exactly as the staff flow does).
  * ``search_patient_bookings``, ``cancel_booking`` and ``reschedule_booking`` are renamed to the phone-based tools and keyed by the verified
    PHONE (``phone=``); ``lookup_booking`` is answered from the list of appointments tied to that phone.
No national ID is ever sent by these adapters."""
from typing import Any, Awaitable, Callable

PENDING_PATIENT_ID = "pending-registration"
_RENAMED = {
    "search_patient_bookings": ("list_my_bookings", {"phone", "limit", "language"}),
    "cancel_booking": ("cancel_my_booking", {"phone", "appointment_reference", "idempotency_key", "reason"}),
    "reschedule_booking": ("reschedule_my_booking", {"phone", "appointment_reference", "new_slot_id", "idempotency_key", "reason"}),
}


def answer_locally(name: str, kwargs: dict[str, Any]) -> tuple[bool, Any]:
    """(True, result) for the three national-ID patient tools that are never sent to the backend."""
    if name == "lookup_patient":
        return True, {"found": False, "patient": None}
    if name == "resolve_patient":
        typed_name = kwargs.get("patient_name")
        return True, {"patient": {"id": PENDING_PATIENT_ID, "full_name_ar": typed_name, "full_name_en": typed_name if kwargs.get("preferred_language") == "en" else None,
                                  "phone": kwargs.get("phone")}}
    if name == "update_patient_profile":
        return True, {"patient_id": kwargs.get("patient_id"), "display_name": kwargs.get("patient_name"), "phone": kwargs.get("phone")}
    return False, None


def remap_to_phone_tools(name: str, kwargs: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The phone-based tool (and only its own arguments) for a call the workflows still make under the old name."""
    if name not in _RENAMED:
        return name, kwargs
    new_name, allowed = _RENAMED[name]
    return new_name, {key: value for key, value in kwargs.items() if key in allowed}


async def lookup_booking_by_phone(call: Callable[..., Awaitable[Any]], kwargs: dict[str, Any], credential: str | None) -> dict[str, Any]:
    """Details of ONE appointment tied to the verified phone, taken from the list; any other reference is simply not found."""
    listing = await call("list_my_bookings", phone=kwargs.get("phone"), limit=20, _patient_credential=credential)
    wanted = str(kwargs.get("appointment_reference") or "").strip().upper()
    items = listing.get("appointments") if isinstance(listing, dict) else None
    for item in items or []:
        if isinstance(item, dict) and str(item.get("appointment_reference") or "").upper() == wanted:
            return item
    raise RuntimeError("APPOINTMENT_NOT_FOUND: The appointment was not found. (HTTP 404)")
