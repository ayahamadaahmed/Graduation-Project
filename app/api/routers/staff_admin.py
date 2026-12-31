"""Provider Admin: staff management (P3-07). Staff credential with the role provider_admin only (enforced by the route registry); the
provider is the one in the credential."""
from typing import Annotated

from fastapi import APIRouter, Query, status, Path

from app.core.ids import MAX_ID
from app.api.dependencies import DatabaseSession, StaffSessionServiceDependency, build_staff_session_service
from app.api.trust import ProtectedProvider, ProtectedStaff
from app.core.config import get_settings
from app.repositories.auth_repository import AuthRepository
from app.repositories.platform_repository import AccountSecurityRepository
from app.repositories.staff_admin_repository import StaffAdminRepository
from app.repositories.staff_audit_repository import StaffAuditRepository
from app.schemas.staff_admin import StaffCreateRequest, StaffCreateResponse, StaffListResponse, StaffRead
from app.schemas.staff_session import StaffSessionsEndedResponse
from app.services.staff_access_service import StaffAccessService
from app.services.staff_admin_service import StaffAdminService

EntityIdPath = Annotated[int, Path(gt=0, le=MAX_ID)]

API = "/api/v1/admin/staff"
_P_CREATE = ProtectedProvider("POST", API)
_P_LIST = ProtectedProvider("GET", API)
_P_ON = ProtectedProvider("POST", API + "/{membership_id}/activate")
_P_OFF = ProtectedProvider("POST", API + "/{membership_id}/deactivate")
_P_RESET = ProtectedProvider("POST", API + "/{membership_id}/reset-password")
_S_CREATE = ProtectedStaff("POST", API)
_S_LIST = ProtectedStaff("GET", API)
_S_ON = ProtectedStaff("POST", API + "/{membership_id}/activate")
_S_OFF = ProtectedStaff("POST", API + "/{membership_id}/deactivate")
_S_RESET = ProtectedStaff("POST", API + "/{membership_id}/reset-password")
_S_SESSIONS_REVOKE = ProtectedStaff("POST", API + "/{membership_id}/sessions/revoke")

router = APIRouter(prefix="/admin/staff", tags=["admin staff"])


def _service(provider, session) -> StaffAdminService:
    settings = get_settings()
    auth = AuthRepository(session)
    security = AccountSecurityRepository(session)
    return StaffAdminService(
        repository=StaffAdminRepository(session),
        audit=StaffAuditRepository(session),
        security=security,
        staff_access=StaffAccessService(auth, security=security, settings=settings),
        settings=settings,
        provider_id=provider.id,
        sessions=build_staff_session_service(session),
    )


def _read(membership, user) -> StaffRead:
    return StaffRead(
        membership_id=membership.id, user_id=user.id, email=user.email, role=membership.role, doctor_id=membership.doctor_id,
        is_active=bool(membership.is_active), account_active=bool(user.is_active), created_at=membership.created_at,
    )


@router.post("", response_model=StaffCreateResponse, status_code=status.HTTP_201_CREATED)
def create_staff(data: StaffCreateRequest, provider: _P_CREATE, actor: _S_CREATE, session: DatabaseSession) -> StaffCreateResponse:
    created = _service(provider, session).create(actor, email=data.email, role=data.role, doctor_id=data.doctor_id,
                                                full_name_en=data.full_name_en, full_name_ar=data.full_name_ar, phone=data.phone)
    return StaffCreateResponse(
        user_id=created.user_id, membership_id=created.membership_id, email=created.email, role=created.role,
        temporary_password=created.temporary_password,
    )


@router.get("", response_model=StaffListResponse)
def list_staff(
    provider: _P_LIST, actor: _S_LIST, session: DatabaseSession,
    role: str | None = Query(None, pattern="^(provider_admin|receptionist|doctor|lab_staff)$"),
    is_active: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> StaffListResponse:
    rows, total = _service(provider, session).list(actor, role=role, is_active=is_active, limit=limit, offset=offset)
    return StaffListResponse(items=[_read(m, u) for m, u in rows], total=total, limit=limit, offset=offset)


@router.post("/{membership_id}/activate", response_model=StaffRead)
def activate_staff(membership_id: EntityIdPath, provider: _P_ON, actor: _S_ON, session: DatabaseSession) -> StaffRead:
    return _read(*_service(provider, session).set_active(actor, membership_id, True))


@router.post("/{membership_id}/deactivate", response_model=StaffRead)
def deactivate_staff(membership_id: EntityIdPath, provider: _P_OFF, actor: _S_OFF, session: DatabaseSession) -> StaffRead:
    return _read(*_service(provider, session).set_active(actor, membership_id, False))


@router.post("/{membership_id}/reset-password", response_model=StaffCreateResponse)
def reset_staff_password(membership_id: EntityIdPath, provider: _P_RESET, actor: _S_RESET, session: DatabaseSession) -> StaffCreateResponse:
    created = _service(provider, session).reset_password(actor, membership_id)
    return StaffCreateResponse(
        user_id=created.user_id, membership_id=created.membership_id, email=created.email, role=created.role,
        temporary_password=created.temporary_password,
    )


# Step 3: end every session of a staff member of THIS provider (another provider's id is not found). 503 while sessions are off.
@router.post("/{membership_id}/sessions/revoke", response_model=StaffSessionsEndedResponse)
def revoke_staff_sessions(membership_id: EntityIdPath, actor: _S_SESSIONS_REVOKE, sessions: StaffSessionServiceDependency) -> StaffSessionsEndedResponse:
    return StaffSessionsEndedResponse(sessions_ended=sessions.admin_revoke(actor, membership_id))
