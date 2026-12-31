"""Staff permission, branch scope and audit in front of the SHARED booking routes (Receptionist Booking).

The receptionist uses exactly the same routes and the same booking core as the AI agents (create, cancel, reschedule, view); nothing is
re-implemented. What this module adds, for a STAFF caller only (a verified patient is bound by ``patient_binding`` instead):
  * the permission of the route was already checked by the trust layer (registry ``permission``); here the BRANCH is checked: a slot,
    appointment or result of a branch the staff member was not granted is "not found" (never "forbidden"), and the refusal is audited;
  * the caller identity written into the booking history comes from the verified credential, never from the request body;
  * one ``staff_audit_logs`` row (ids only) is added to the SAME database transaction as the booking: the booking core commits once at
    the end, so the row is saved together with the booking and disappears with it if the booking fails or is rolled back.
A Provider Admin passes every branch check (all branches of the own provider).
"""
from typing import Iterable

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.staff_audit_log import StaffAuditLog
from app.repositories.staff_availability_repository import StaffAvailabilityRepository
from app.security.principals import AuthContext


def is_staff(context: AuthContext) -> bool:
    return context.kind == "staff" and context.staff is not None


def _restricted_branches(context: AuthContext):
    """The granted branch ids of a branch-restricted staff member; None when every branch is allowed (Provider Admin) or the caller is not staff."""
    if not is_staff(context):
        return None
    scope = context.scope
    if scope is None:       # a booking route without a permission in the registry: never allow a restricted role through
        if context.staff.role == "provider_admin":
            return None
        raise HTTPException(status_code=500, detail={"code": "SCOPE_NOT_LOADED", "message": "This route does not load a staff scope."})
    return scope.branch_ids


def _audit(context: AuthContext, session: Session, action: str, resource_type: str, resource_id, outcome: str = "success") -> None:
    staff = context.staff
    session.add(StaffAuditLog(provider_id=staff.provider_id, user_id=staff.user_id, membership_id=staff.membership_id, patient_id=None,
                              action=action, resource_type=resource_type, resource_id=str(resource_id) if resource_id is not None else None,
                              outcome=outcome))


def audit_booking(context: AuthContext, session: Session, action: str, resource_type: str, resource_id) -> None:
    """Added to the open transaction (not committed here): saved with the booking, gone if the booking is rolled back."""
    if is_staff(context):
        _audit(context, session, action, resource_type, resource_id)
        session.flush()


def _deny(context: AuthContext, session: Session, action: str, resource_type: str, resource_id, code: str, message: str):
    _audit(context, session, action, resource_type, resource_id, "denied")
    session.commit()
    raise HTTPException(status_code=404, detail={"code": code, "message": message})


def require_slot_in_scope(context: AuthContext, session: Session, provider_id: int, slot_id: int, *, action: str) -> None:
    allowed = _restricted_branches(context)
    if allowed is None:
        return
    branch = StaffAvailabilityRepository(session).slot_branch(provider_id=provider_id, slot_id=slot_id)
    if branch is None or branch not in allowed:
        _deny(context, session, action, "availability_slot", slot_id, "SLOT_NOT_FOUND", "The slot was not found for this provider.")


def require_new_slot_in_scope(context: AuthContext, session: Session, provider_id: int, reference: str, slot_id: int, *, action: str) -> None:
    """The time an appointment is moved to (a lab slot for a laboratory appointment), by the same branch rule."""
    allowed = _restricted_branches(context)
    if allowed is None:
        return
    branch = StaffAvailabilityRepository(session).new_slot_branch(provider_id=provider_id, reference=reference, slot_id=slot_id)
    if branch is None or branch not in allowed:
        _deny(context, session, action, "availability_slot", slot_id, "SLOT_NOT_FOUND", "The slot was not found for this provider.")


def require_appointment_in_scope(context: AuthContext, session: Session, provider_id: int, reference: str, *, action: str) -> None:
    allowed = _restricted_branches(context)
    if allowed is None:
        return
    branch = StaffAvailabilityRepository(session).appointment_branch(provider_id=provider_id, reference=reference)
    if branch is None or branch not in allowed:
        _deny(context, session, action, "appointment", reference, "APPOINTMENT_NOT_FOUND", "The appointment was not found for this provider.")


def require_result_in_scope(context: AuthContext, session: Session, branch_id: int | None, *, action: str, reference: str | None = None) -> None:
    """After loading a record that carries its branch: another branch answers exactly like "not found"."""
    allowed = _restricted_branches(context)
    if allowed is None:
        return
    if branch_id is None or branch_id not in allowed:
        _deny(context, session, action, "appointment", reference, "APPOINTMENT_NOT_FOUND", "The appointment was not found for this provider.")


def branches_of(context: AuthContext, session: Session, provider_id: int, references: Iterable[str]) -> dict[str, int] | None:
    """None = no filtering needed; otherwise {reference: branch_id} for list results that do not carry the branch id themselves."""
    if _restricted_branches(context) is None:
        return None
    return StaffAvailabilityRepository(session).branches_of_references(provider_id=provider_id, references=list(references))


def allowed_branches(context: AuthContext) -> frozenset[int] | None:
    return _restricted_branches(context)


def staff_identity(context: AuthContext) -> tuple[str, str] | None:
    """('staff', user id) from the verified credential; None for a caller that is not staff."""
    return ("staff", str(context.staff.user_id)) if is_staff(context) else None