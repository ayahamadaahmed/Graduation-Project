"""Binding of a verified-PHONE credential to the request it is used on (F2, redesigned 2026-11-03).

A credential proves control of a phone, nothing else. Authentication says "this is a valid credential"; this module says "and it is for
THIS phone and THIS operation". Staff credentials pass untouched (staff authorization is role and permission based).

  * ``require_operation``: the credential must allow the operation (a booking credential cannot cancel; a manage credential cannot book);
  * ``verified_phone``: the phone the caller states must be the phone the credential was issued for (compared as keyed hashes). It returns
    the normalized phone, which the route then uses to find ONLY the appointments tied to that phone. A national ID is never used.
  * the old national-ID routes (``/appointments``, ``/patients/...``) no longer accept a patient credential at all: ``enforce_patient_binding``
    and ``enforce_result_owner`` refuse it, so a service can never reach a patient or an appointment through a national ID.
Every refusal is the same shape and never says whether the other thing exists.
"""
from fastapi import HTTPException

from app.core.config import get_settings
from app.security.patient_auth import hash_phone
from app.security.principals import AuthContext

DENIED = ("PATIENT_OPERATION_DENIED", "This verified credential does not allow this operation.")
MISMATCH = ("PATIENT_BINDING_MISMATCH", "The verified credential does not belong to this phone.")


def _deny(pair: tuple[str, str]) -> HTTPException:
    return HTTPException(status_code=403, detail={"code": pair[0], "message": pair[1]})


def is_phone_credential(context: AuthContext) -> bool:
    return context.kind == "service_patient" and context.patient is not None


def require_operation(context: AuthContext, operation: str) -> None:
    if not is_phone_credential(context) or operation not in context.patient.operations:
        raise _deny(DENIED)


def verified_phone(context: AuthContext, phone: str) -> str:
    """The normalized phone, if (and only if) the credential was issued for it."""
    from app.services.patient_service import PatientService

    if not is_phone_credential(context):
        raise _deny(DENIED)
    try:
        normalized = PatientService._normalize_phone(phone)
    except HTTPException:
        raise _deny(MISMATCH) from None
    if hash_phone(get_settings(), normalized) != context.patient.phone_hash:
        raise _deny(MISMATCH)
    return normalized


def enforce_patient_binding(context: AuthContext, *, operation: str = "", **_ignored) -> None:
    """For the old national-ID routes: staff pass; a patient credential is never accepted there."""
    if context.kind == "service_patient":
        raise _deny(DENIED)


def enforce_result_owner(context: AuthContext, owner_patient_id=None, *, not_found_code: str = "", not_found_message: str = "") -> None:
    if context.kind == "service_patient":
        raise HTTPException(status_code=404, detail={"code": not_found_code or "NOT_FOUND", "message": not_found_message or "Not found."})


def booking_origin(context: AuthContext) -> tuple[str, str] | None:
    """(created_by_type, created_by_reference) taken from the verified credential, never from the request body."""
    if not is_phone_credential(context) or context.service is None:
        return None
    return "ai_agent", f"{context.service.service}:{context.patient.challenge_id}"