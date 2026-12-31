"""Provider Admin: branch management (P3-05). Staff credential with the role provider_admin only (enforced by the route registry);
the provider is the one in the credential. A branch of another provider is "not found"."""
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.ids import EntityIdPath
from app.api.dependencies import DatabaseSession
from app.api.trust import ProtectedProvider, ProtectedStaff
from app.repositories.branch_admin_repository import BranchAdminRepository
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.schemas.branch_admin import BranchCreateRequest, BranchListResponse, BranchRead, BranchUpdateRequest
from app.services.branch_admin_service import BranchAdminService

API = "/api/v1/admin/branches"
_P_CREATE = ProtectedProvider("POST", API)
_P_LIST = ProtectedProvider("GET", API)
_P_GET = ProtectedProvider("GET", API + "/{branch_id}")
_P_PATCH = ProtectedProvider("PATCH", API + "/{branch_id}")
_P_ON = ProtectedProvider("POST", API + "/{branch_id}/activate")
_P_OFF = ProtectedProvider("POST", API + "/{branch_id}/deactivate")
_S_CREATE = ProtectedStaff("POST", API)
_S_LIST = ProtectedStaff("GET", API)
_S_GET = ProtectedStaff("GET", API + "/{branch_id}")
_S_PATCH = ProtectedStaff("PATCH", API + "/{branch_id}")
_S_ON = ProtectedStaff("POST", API + "/{branch_id}/activate")
_S_OFF = ProtectedStaff("POST", API + "/{branch_id}/deactivate")

router = APIRouter(prefix="/admin/branches", tags=["admin branches"])


def _service(provider, session) -> BranchAdminService:
    """Built from the provider of the VERIFIED credential of this very route (never from a header or a body field)."""
    return BranchAdminService(
        repository=BranchAdminRepository(session),
        audit=StaffAuditRepository(session),
        provider_id=provider.id,
        published=getattr(provider, "verification_status", None) == "verified",
    )


def _read(branch) -> BranchRead:
    return BranchRead(
        id=branch.id, provider_id=branch.provider_id, code=branch.code, mrn_code=(branch.mrn_code or None), name_ar=branch.name_ar,
        name_en=branch.name_en, address_ar=branch.address_ar, address_en=branch.address_en, governorate=branch.governorate,
        latitude=float(branch.latitude) if branch.latitude is not None else None,
        longitude=float(branch.longitude) if branch.longitude is not None else None, phone=branch.phone, whatsapp=branch.whatsapp,
        timezone=branch.timezone, is_active=bool(branch.is_active), created_at=branch.created_at, updated_at=branch.updated_at,
    )


@router.post("", response_model=BranchRead, status_code=status.HTTP_201_CREATED)
def create_branch(data: BranchCreateRequest, provider: _P_CREATE, staff: _S_CREATE, session: DatabaseSession) -> BranchRead:
    return _read(_service(provider, session).create(staff, data.model_dump()))


@router.get("", response_model=BranchListResponse)
def list_branches(
    provider: _P_LIST, staff: _S_LIST, session: DatabaseSession,
    is_active: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BranchListResponse:
    rows, total = _service(provider, session).list(staff, is_active=is_active, limit=limit, offset=offset)
    return BranchListResponse(items=[_read(b) for b in rows], total=total, limit=limit, offset=offset)


@router.get("/{branch_id}", response_model=BranchRead)
def get_branch(branch_id: EntityIdPath, provider: _P_GET, staff: _S_GET, session: DatabaseSession) -> BranchRead:
    return _read(_service(provider, session).get(staff, branch_id))


@router.patch("/{branch_id}", response_model=BranchRead)
def update_branch(branch_id: EntityIdPath, data: BranchUpdateRequest, provider: _P_PATCH, staff: _S_PATCH, session: DatabaseSession) -> BranchRead:
    return _read(_service(provider, session).update(staff, branch_id, data.changes()))


@router.post("/{branch_id}/activate", response_model=BranchRead)
def activate_branch(branch_id: EntityIdPath, provider: _P_ON, staff: _S_ON, session: DatabaseSession) -> BranchRead:
    return _read(_service(provider, session).set_active(staff, branch_id, True))


@router.post("/{branch_id}/deactivate", response_model=BranchRead)
def deactivate_branch(branch_id: EntityIdPath, provider: _P_OFF, staff: _S_OFF, session: DatabaseSession) -> BranchRead:
    return _read(_service(provider, session).set_active(staff, branch_id, False))