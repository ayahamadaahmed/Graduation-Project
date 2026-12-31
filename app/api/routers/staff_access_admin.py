from typing import Annotated
"""Provider Admin: grant permissions and branches to staff (P2-18). Provider Admin role only (route registry); the provider is the one in
the credential; nobody changes their own access."""

from fastapi import APIRouter, Path

from app.core.ids import MAX_ID
from app.api.dependencies import DatabaseSession
from app.api.trust import ProtectedProvider, ProtectedStaff
from app.repositories.staff_access_repository import StaffAccessRepository
from app.repositories.staff_admin_repository import StaffAdminRepository
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.schemas.staff_access_admin import BranchesRequest, PermissionsRequest, StaffAccessRead
from app.services.staff_access_admin_service import StaffAccessAdminService

EntityIdPath = Annotated[int, Path(gt=0, le=MAX_ID)]

API = "/api/v1/admin/staff/{membership_id}"
_P_GET, _S_GET = ProtectedProvider("GET", API + "/access"), ProtectedStaff("GET", API + "/access")
_P_PERM, _S_PERM = ProtectedProvider("PUT", API + "/permissions"), ProtectedStaff("PUT", API + "/permissions")
_P_BR, _S_BR = ProtectedProvider("PUT", API + "/branches"), ProtectedStaff("PUT", API + "/branches")

router = APIRouter(prefix="/admin/staff", tags=["admin staff access"])


def _service(provider, session) -> StaffAccessAdminService:
    return StaffAccessAdminService(
        grants=StaffAccessRepository(session), staff=StaffAdminRepository(session), audit=StaffAuditRepository(session), provider_id=provider.id)


@router.get("/{membership_id}/access", response_model=StaffAccessRead)
def get_access(membership_id: EntityIdPath, provider: _P_GET, actor: _S_GET, session: DatabaseSession):
    return _service(provider, session).get_access(actor, membership_id)


@router.put("/{membership_id}/permissions", response_model=StaffAccessRead)
def set_permissions(membership_id: EntityIdPath, data: PermissionsRequest, provider: _P_PERM, actor: _S_PERM, session: DatabaseSession):
    return _service(provider, session).set_permissions(actor, membership_id, data.permissions)


@router.put("/{membership_id}/branches", response_model=StaffAccessRead)
def set_branches(membership_id: EntityIdPath, data: BranchesRequest, provider: _P_BR, actor: _S_BR, session: DatabaseSession):
    return _service(provider, session).set_branches(actor, membership_id, data.branch_ids)