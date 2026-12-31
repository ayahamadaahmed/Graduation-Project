"""Platform Admin routes (P3-01 to P3-04). Every route except login needs a platform credential and is listed in the route registry
as class P. A platform credential has no tenant and no clinical access: nothing here reads a patient, an appointment, a laboratory
result or any clinical data."""
import functools
import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Path
from sqlalchemy.exc import SQLAlchemyError

from app.core.ids import MAX_ID
from app.api.dependencies import PlatformServiceDependency
from app.api.trust import ProtectedPlatform
from app.schemas.platform import (
    PlatformAuditListResponse,
    PlatformAuditRead,
    PlatformLoginRequest,
    PlatformLoginResponse,
    PlatformMeResponse,
    ProviderAdminCreateRequest,
    ProviderAdminCreateResponse,
    ProviderAdminRead,
    ProviderCreateRequest,
    ProviderListResponse,
    ProviderRead,
    ProviderUpdateRequest,
)

EntityIdPath = Annotated[int, Path(gt=0, le=MAX_ID)]

logger = logging.getLogger("uvicorn.error")

API = "/api/v1/platform"
_ME = ProtectedPlatform("GET", API + "/auth/me")
_CREATE = ProtectedPlatform("POST", API + "/providers")
_LIST = ProtectedPlatform("GET", API + "/providers")
_GET = ProtectedPlatform("GET", API + "/providers/{provider_id}")
_PATCH = ProtectedPlatform("PATCH", API + "/providers/{provider_id}")
_PUBLISH = ProtectedPlatform("POST", API + "/providers/{provider_id}/publish")
_SUSPEND = ProtectedPlatform("POST", API + "/providers/{provider_id}/suspend")
_ACTIVATE = ProtectedPlatform("POST", API + "/providers/{provider_id}/activate")
_DEACTIVATE = ProtectedPlatform("POST", API + "/providers/{provider_id}/deactivate")
_ADMIN_CREATE = ProtectedPlatform("POST", API + "/providers/{provider_id}/admins")
_ADMIN_LIST = ProtectedPlatform("GET", API + "/providers/{provider_id}/admins")
_ADMIN_ON = ProtectedPlatform("POST", API + "/providers/{provider_id}/admins/{membership_id}/activate")
_ADMIN_OFF = ProtectedPlatform("POST", API + "/providers/{provider_id}/admins/{membership_id}/deactivate")
_AUDIT = ProtectedPlatform("GET", API + "/audit")

router = APIRouter(prefix="/platform", tags=["platform"])


def _unavailable_on_database_error(func):
    """A missing platform table or an unreachable database is a 503, never a raw 500 and never an allow."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except SQLAlchemyError as exc:
            logger.error("platform_unavailable reason=database error=%s", type(exc).__name__)
            raise HTTPException(
                status_code=503,
                detail={"code": "PLATFORM_UNAVAILABLE", "message": "The platform service is temporarily unavailable."},
            ) from exc

    return wrapper


def _provider_read(view) -> ProviderRead:
    p = view.provider
    return ProviderRead(
        id=p.id, tenant_key=p.tenant_key, slug=p.slug, name=p.name, name_ar=p.name_ar, org_type=p.org_type,
        sector_type=p.sector_type, verification_status=p.verification_status, default_language=p.default_language,
        timezone=p.timezone, currency_code=p.currency_code, phone=p.phone, email=p.email, address=p.address,
        is_active=bool(p.is_active), created_at=p.created_at, updated_at=p.updated_at,
        active_branches=view.active_branches, active_provider_admins=view.active_provider_admins,
    )


def _admin_read(membership, user) -> ProviderAdminRead:
    return ProviderAdminRead(
        membership_id=membership.id, user_id=user.id, email=user.email, is_active=bool(membership.is_active),
        account_active=bool(user.is_active), created_at=membership.created_at,
    )


@router.post("/auth/login", response_model=PlatformLoginResponse)
@_unavailable_on_database_error
def platform_login(data: PlatformLoginRequest, service: PlatformServiceDependency) -> PlatformLoginResponse:
    result = service.login(email=data.email, password=data.password)
    return PlatformLoginResponse(access_token=result.token, expires_in=result.expires_in_seconds)


@router.get("/auth/me", response_model=PlatformMeResponse)
def platform_me(actor: _ME) -> PlatformMeResponse:
    return PlatformMeResponse(platform_admin_id=actor.platform_admin_id, user_id=actor.user_id)


@router.post("/providers", response_model=ProviderRead, status_code=201)
@_unavailable_on_database_error
def create_provider(data: ProviderCreateRequest, actor: _CREATE, service: PlatformServiceDependency) -> ProviderRead:
    return _provider_read(service.create_provider(actor, data.model_dump()))


@router.get("/providers", response_model=ProviderListResponse)
@_unavailable_on_database_error
def list_providers(
    actor: _LIST,
    service: PlatformServiceDependency,
    sector_type: str | None = Query(None, pattern="^(public|private)$"),
    org_type: str | None = Query(None, pattern="^(hospital|clinic|diagnostic_lab|medical_center|pharmacy)$"),
    is_active: bool | None = None,
    verification_status: str | None = Query(None, max_length=20),
    search: str | None = Query(None, max_length=100),
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProviderListResponse:
    views, total = service.list_providers(
        sector_type=sector_type, org_type=org_type, is_active=is_active, verification_status=verification_status,
        search=search, limit=limit, offset=offset,
    )
    return ProviderListResponse(items=[_provider_read(v) for v in views], total=total, limit=limit, offset=offset)


@router.get("/providers/{provider_id}", response_model=ProviderRead)
@_unavailable_on_database_error
def get_provider(provider_id: EntityIdPath, actor: _GET, service: PlatformServiceDependency) -> ProviderRead:
    return _provider_read(service.get_provider(provider_id))


@router.patch("/providers/{provider_id}", response_model=ProviderRead)
@_unavailable_on_database_error
def update_provider(provider_id: EntityIdPath, data: ProviderUpdateRequest, actor: _PATCH, service: PlatformServiceDependency) -> ProviderRead:
    return _provider_read(service.update_provider(actor, provider_id, data.changes()))


@router.post("/providers/{provider_id}/publish", response_model=ProviderRead)
@_unavailable_on_database_error
def publish_provider(provider_id: EntityIdPath, actor: _PUBLISH, service: PlatformServiceDependency) -> ProviderRead:
    return _provider_read(service.publish_provider(actor, provider_id))


@router.post("/providers/{provider_id}/suspend", response_model=ProviderRead)
@_unavailable_on_database_error
def suspend_provider(provider_id: EntityIdPath, actor: _SUSPEND, service: PlatformServiceDependency) -> ProviderRead:
    return _provider_read(service.suspend_provider(actor, provider_id))


@router.post("/providers/{provider_id}/activate", response_model=ProviderRead)
@_unavailable_on_database_error
def activate_provider(provider_id: EntityIdPath, actor: _ACTIVATE, service: PlatformServiceDependency) -> ProviderRead:
    return _provider_read(service.set_provider_active(actor, provider_id, True))


@router.post("/providers/{provider_id}/deactivate", response_model=ProviderRead)
@_unavailable_on_database_error
def deactivate_provider(provider_id: EntityIdPath, actor: _DEACTIVATE, service: PlatformServiceDependency) -> ProviderRead:
    return _provider_read(service.set_provider_active(actor, provider_id, False))


@router.post("/providers/{provider_id}/admins", response_model=ProviderAdminCreateResponse, status_code=201)
@_unavailable_on_database_error
def create_provider_admin(
    provider_id: EntityIdPath, data: ProviderAdminCreateRequest, actor: _ADMIN_CREATE, service: PlatformServiceDependency
) -> ProviderAdminCreateResponse:
    created = service.create_provider_admin(actor, provider_id, data.email, data.full_name_en, data.full_name_ar)
    return ProviderAdminCreateResponse(
        provider_id=created.provider_id, user_id=created.user_id, membership_id=created.membership_id,
        email=created.email, temporary_password=created.temporary_password,
    )


@router.get("/providers/{provider_id}/admins", response_model=list[ProviderAdminRead])
@_unavailable_on_database_error
def list_provider_admins(provider_id: EntityIdPath, actor: _ADMIN_LIST, service: PlatformServiceDependency) -> list[ProviderAdminRead]:
    return [_admin_read(m, u) for m, u in service.list_provider_admins(provider_id)]


@router.post("/providers/{provider_id}/admins/{membership_id}/activate", response_model=ProviderAdminRead)
@_unavailable_on_database_error
def activate_provider_admin(
    provider_id: EntityIdPath, membership_id: EntityIdPath, actor: _ADMIN_ON, service: PlatformServiceDependency
) -> ProviderAdminRead:
    return _admin_read(*service.set_provider_admin_active(actor, provider_id, membership_id, True))


@router.post("/providers/{provider_id}/admins/{membership_id}/deactivate", response_model=ProviderAdminRead)
@_unavailable_on_database_error
def deactivate_provider_admin(
    provider_id: EntityIdPath, membership_id: EntityIdPath, actor: _ADMIN_OFF, service: PlatformServiceDependency
) -> ProviderAdminRead:
    return _admin_read(*service.set_provider_admin_active(actor, provider_id, membership_id, False))


@router.get("/audit", response_model=PlatformAuditListResponse)
@_unavailable_on_database_error
def list_platform_audit(
    actor: _AUDIT,
    service: PlatformServiceDependency,
    provider_id: Annotated[int | None, Query(gt=0, le=MAX_ID)] = None,
    action: str | None = Query(None, max_length=100),
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PlatformAuditListResponse:
    rows, total = service.list_audit(provider_id=provider_id, action=action, since=since, until=until, limit=limit, offset=offset)
    return PlatformAuditListResponse(
        items=[
            PlatformAuditRead(
                id=r.id, created_at=r.created_at, actor_user_id=r.actor_user_id, provider_id=r.provider_id, action=r.action,
                resource_type=r.resource_type, resource_id=r.resource_id, outcome=r.outcome, details=r.details,
            )
            for r in rows
        ],
        total=total, limit=limit, offset=offset,
    )