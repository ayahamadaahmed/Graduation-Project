"""Granting permissions and branches to staff (P2-18, decisions D-R1 and D-R2), for the Provider Admin.

Default deny: a new staff member has no permission and no branch until the Provider Admin grants them. Rules, each tested:
  * only receptionist, doctor and lab_staff memberships of the Provider Admin's own provider can be changed; never a Provider Admin and
    NEVER one's own access;
  * only codes in the role's grantable set can be granted (slot generation and staff management are never grantable; doctor and lab staff
    can only be granted read access for now, decision F1 is still open);
  * only active branches of the same provider can be granted;
  * a grant is revoked by setting revoked_at, never deleted (history stays); the active grants are always exactly the last list sent;
  * every grant and every revocation writes its own audit row (staff_audit_logs: the code or the branch id is in the action name, no
    personal data), in the same transaction as the change.
"""
import functools
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException

from app.models.staff_audit_log import StaffAuditLog
from app.repositories.staff_access_repository import StaffAccessRepository
from app.repositories.staff_admin_repository import StaffAdminRepository
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.security.permissions import ALL_CODES, GRANTABLE_BY_ROLE
from app.security.staff_context import StaffContext

MANAGEABLE_ROLES = tuple(GRANTABLE_BY_ROLE)


def _error(code: int, error: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": error, "message": message, **extra})


def _atomic(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except BaseException:
            self.grants.rollback()
            raise

    return wrapper


class StaffAccessAdminService:
    def __init__(self, *, grants: StaffAccessRepository, staff: StaffAdminRepository, audit: StaffAuditRepository, provider_id: UUID, clock=None) -> None:
        self.grants = grants
        self.staff = staff
        self.audit = audit
        self.provider_id = provider_id
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def _audit(self, actor: StaffContext, action: str, membership_id: UUID, outcome: str = "success") -> None:
        self.audit.add(
            StaffAuditLog(provider_id=actor.provider_id, user_id=actor.user_id, membership_id=actor.membership_id, patient_id=None,
                          action=action[:100], resource_type="staff_membership", resource_id=str(membership_id), outcome=outcome))

    def _target(self, actor: StaffContext, membership_id: UUID):
        if actor.provider_id != self.provider_id:
            raise _error(403, "PROVIDER_ACCESS_DENIED", "The credential does not belong to this provider.")
        found = self.staff.get_membership(provider_id=self.provider_id, membership_id=membership_id)
        if found is None:
            raise _error(404, "STAFF_NOT_FOUND", "No staff member of this provider matches this id.")
        membership, _user = found
        if membership.id == actor.membership_id or membership.user_id == actor.user_id:
            self._audit(actor, "staff.access.denied", membership.id, "denied")
            self.grants.commit()
            raise _error(409, "CANNOT_CHANGE_OWN_ACCESS", "A Provider Admin cannot change their own access.")
        if membership.role not in MANAGEABLE_ROLES:
            self._audit(actor, "staff.access.denied", membership.id, "denied")
            self.grants.commit()
            raise _error(403, "ROLE_NOT_MANAGEABLE", "This role can only be managed by a Platform Admin.")
        return membership

    def get_access(self, actor: StaffContext, membership_id: UUID) -> dict:
        membership = self._target(actor, membership_id)
        return {
            "membership_id": membership.id,
            "role": membership.role,
            "permissions": sorted(self.grants.active_permissions(provider_id=self.provider_id, membership_id=membership.id)),
            "branch_ids": sorted(self.grants.active_branch_ids(provider_id=self.provider_id, membership_id=membership.id), key=str),
        }

    @_atomic
    def set_permissions(self, actor: StaffContext, membership_id: UUID, codes: list[str]) -> dict:
        self._target(actor, membership_id)
        raise _error(409, "PERMISSIONS_ARE_ROLE_BASED",
                     "Permissions come from the staff member's role. Change the role's permissions, not one person's.")

    @_atomic
    def set_branches(self, actor: StaffContext, membership_id: UUID, branch_ids: list[UUID]) -> dict:
        membership = self._target(actor, membership_id)
        wanted = set(branch_ids)
        found = {b.id: b for b in self.grants.branches_by_ids(provider_id=self.provider_id, ids=list(wanted))}
        if len(found) != len(wanted) or any(not b.is_active for b in found.values()):
            raise _error(404, "BRANCH_NOT_FOUND", "Every branch must be an active branch of this provider.")
        granted, revoked = self.grants.replace_branches(
            provider_id=self.provider_id, membership_id=membership.id, branch_ids=wanted, by_user_id=actor.user_id, now=self._clock())
        for branch_id in sorted(granted, key=str):
            self._audit(actor, f"staff.branch.grant.{branch_id}", membership.id)
        for branch_id in sorted(revoked, key=str):
            self._audit(actor, f"staff.branch.revoke.{branch_id}", membership.id)
        self.grants.commit()
        return self.get_access(actor, membership_id)