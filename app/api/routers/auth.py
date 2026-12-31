from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
    Response,
    status,
)

from app.api.dependencies import (
    CatalogServiceDependency,
    CurrentProvider,
    CurrentStaff,
    StaffAccessServiceDependency,
)
from app.core.config import (
    get_settings,
)
from app.schemas.auth import (
    ChangePasswordRequest,
    ChangePasswordResponse,
    StaffCurrentResponse,
    StaffLoginRequest,
    StaffLoginResponse,
)
from app.security.tokens import (
    create_access_token,
)
from app.api.staff_session_cookies import clear_session_cookies, set_session_cookies
from app.security import login_throttle

from app.api.trust import (
    ProtectedProvider,
    ProtectedStaff,
    get_trust_policy,
    resolve_login_provider,
)

# P2-06: tenant and caller come from a verified credential; the route registry holds the policy.
_S_GET_API_V1_AUTH_ME = ProtectedStaff("GET", "/api/v1/auth/me")
_S_POST_API_V1_AUTH_CHANGE_PASSWORD = ProtectedStaff("POST", "/api/v1/auth/change-password")


router = APIRouter(
    prefix="/auth",
    tags=["auth"],
)


@router.post(
    "/login",
    response_model=StaffLoginResponse,
    status_code=status.HTTP_200_OK,
    response_model_exclude_none=True,  # Step 3: the session fields appear only while staff sessions are on
)
def login_staff(
    data: StaffLoginRequest,
    request: Request,
    response: Response,
    catalog: CatalogServiceDependency,
    service: StaffAccessServiceDependency,
    policy: Annotated[str, Depends(get_trust_policy)],
    x_tenant_id: Annotated[
        str | None,
        Header(alias="X-Tenant-ID", max_length=100),
    ] = None,
) -> StaffLoginResponse:

    settings = get_settings()
    # Step 3: per-address throttling (alongside the per-account lockout); off unless STAFF_LOGIN_THROTTLE_ENABLED=true
    login_throttle.enforce(request, login_throttle.BUCKET_LOGIN, settings)
    login_throttle.enforce_account(data.email, settings)
    sessions = getattr(service, "sessions", None) if settings.staff_sessions_enabled else None
    if settings.staff_sessions_enabled:
        if sessions is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"code": "AUTH_UNAVAILABLE", "message": "Authentication is temporarily unavailable."},
            )
        if data.client_type == "mobile" and not settings.staff_mobile_refresh_enabled:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "MOBILE_SESSIONS_DISABLED", "message": "Sign-in for the mobile app is not enabled on this server."},
            )

    # P2-06 (DEC-5): the tenant selector is the body field (enforce) or the body field or the header (legacy, verify).
    provider = resolve_login_provider(
        catalog=catalog,
        policy=policy,
        body_tenant_key=data.tenant_key,
        header_tenant=x_tenant_id,
    )

    if provider is None and policy == "legacy":
        # legacy keeps today's answers for an unknown or missing selector
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "PROVIDER_NOT_FOUND",
                "message": "No active provider matches X-Tenant-ID.",
            },
        )

    # An unknown selector costs the same as a wrong password and gives the same generic answer (no tenant enumeration).
    user, membership = (
        service.authenticate_staff(
            provider_id=provider.id if provider is not None else None,
            email=data.email,
            password=data.password,
        )
    )

    # Step 3: a server-side session that the access token names (claim "sid"); its refresh token goes to an HttpOnly cookie
    # (web) or to the response body (mobile)
    issued = None
    if sessions is not None:
        issued = sessions.issue(
            user_id=user.id, membership_id=membership.id, provider_id=provider.id, role=membership.role,
            transport="body" if data.client_type == "mobile" else "cookie",
        )

    token = create_access_token(
        user_id=user.id,
        membership_id=membership.id,
        provider_id=provider.id,
        settings=settings,
        session_id=issued.session_id if issued is not None else None,
    )

    body = StaffLoginResponse(
        access_token=token,
        token_type="bearer",
        expires_in=(
            settings
            .jwt_access_token_minutes
            * 60
        ),
        user_id=user.id,
        membership_id=membership.id,
        provider_id=provider.id,
        role=membership.role,
        password_change_required=service.must_change_password(user.id),
    )
    if issued is not None:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        now = sessions.now()
        body.session_expires_in = max(0, int((issued.session_expires_at - now).total_seconds()))
        if issued.transport == "cookie":
            set_session_cookies(response, refresh_token=issued.refresh_token, csrf_token=issued.csrf_token,
                                session_expires_at=issued.session_expires_at, settings=settings)
            body.csrf_token = issued.csrf_token
        else:
            body.refresh_token = issued.refresh_token
            body.refresh_expires_in = max(0, int((issued.refresh_expires_at - now).total_seconds()))
    return body


@router.post(
    "/change-password",
    response_model=ChangePasswordResponse,
    response_model_exclude_none=True,  # Step 3: reauthentication_required appears only while staff sessions are on
)
def change_password(
    data: ChangePasswordRequest,
    response: Response,
    staff: _S_POST_API_V1_AUTH_CHANGE_PASSWORD,
    service: StaffAccessServiceDependency,
) -> ChangePasswordResponse:

    service.change_password(
        user_id=staff.user_id,
        current_password=data.current_password,
        new_password=data.new_password,
        actor=staff,
    )

    settings = get_settings()
    if settings.staff_sessions_enabled:
        # Step 3: every session of the account ended with the change (the current one too): remove the browser cookies
        clear_session_cookies(response, settings)
        return ChangePasswordResponse(reauthentication_required=True)
    return ChangePasswordResponse()


@router.get(
    "/me",
    response_model=StaffCurrentResponse,
)
def get_current_staff_profile(
    staff: _S_GET_API_V1_AUTH_ME,
) -> StaffCurrentResponse:

    return StaffCurrentResponse(
        user_id=staff.user_id,
        membership_id=staff.membership_id,
        provider_id=staff.provider_id,
        role=staff.role,
        doctor_id=staff.doctor_id,
    )