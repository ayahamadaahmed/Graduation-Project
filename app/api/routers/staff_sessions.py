"""Staff session routes (feature adoption Step 3): refresh, logout, logout everywhere, list own sessions. (The Provider Admin revoke
is in staff_admin.py with the other staff-management routes.)

Every route answers 503 STAFF_SESSIONS_DISABLED while STAFF_SESSIONS_ENABLED is false. The login itself stays in auth.py.
"""
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app.api.dependencies import StaffSessionServiceDependency
from app.api.staff_session_cookies import clear_session_cookies, read_csrf_header, read_refresh_cookie, set_session_cookies
from app.api.trust import ProtectedStaff
from app.schemas.staff_session import (
    StaffLogoutResponse,
    StaffRefreshRequest,
    StaffRefreshResponse,
    StaffSessionListResponse,
    StaffSessionRead,
    StaffSessionsEndedResponse,
)
from app.security import login_throttle
from app.security.allowed_origins import allowed_origins
from app.security.patient_account import create_patient_account_token
from app.security.platform_auth import create_platform_token
from app.security.tokens import create_access_token
from app.services.staff_session_service import TRANSPORT_BODY, TRANSPORT_COOKIE

API = "/api/v1"
_S_LOGOUT = ProtectedStaff("POST", API + "/auth/logout")
_S_LOGOUT_ALL = ProtectedStaff("POST", API + "/auth/logout-all")
_S_LIST = ProtectedStaff("GET", API + "/auth/sessions")

router = APIRouter(tags=["staff sessions"])

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _seconds(moment, now) -> int:
    return max(0, int((moment - now).total_seconds())) if moment is not None else 0


@router.post("/auth/refresh", response_model=StaffRefreshResponse, response_model_exclude_none=True)
def refresh_staff_session(
    request: Request,
    response: Response,
    sessions: StaffSessionServiceDependency,
    data: StaffRefreshRequest | None = None,
):
    sessions.require_enabled()
    settings = sessions.settings
    login_throttle.enforce(request, login_throttle.BUCKET_REFRESH, settings)

    body_token = data.refresh_token if data is not None else None
    cookie_token = read_refresh_cookie(request, settings)
    if body_token and cookie_token:
        raise HTTPException(status_code=400, detail={"code": "REFRESH_AMBIGUOUS", "message": "Send the refresh token one way only."})
    if body_token:
        if not settings.staff_mobile_refresh_enabled:
            raise HTTPException(status_code=401, detail={"code": "INVALID_REFRESH_TOKEN", "message": "The session has ended. Please sign in again."})
        transport, token = TRANSPORT_BODY, body_token
    elif cookie_token:
        transport, token = TRANSPORT_COOKIE, cookie_token
        if settings.staff_refresh_cookie_samesite == "none":
            # a SameSite=None cookie rides on requests from ANY site: only the named frontend origins may use it (checked before
            # anything changes; the CSRF header is checked as well)
            origin = (request.headers.get("origin") or "").strip().lower()
            if not origin or origin not in allowed_origins(settings):
                raise HTTPException(status_code=403, detail={"code": "ORIGIN_NOT_ALLOWED", "message": "The request could not be verified."})
    else:
        raise HTTPException(status_code=401, detail={"code": "INVALID_REFRESH_TOKEN", "message": "The session has ended. Please sign in again."})

    try:
        result = sessions.refresh(refresh_token=token, transport=transport, csrf_token=read_csrf_header(request))
    except HTTPException as exc:
        if exc.status_code == 401 and transport == TRANSPORT_COOKIE:
            # the browser's session is over: remove its cookies with the refusal
            failed = JSONResponse(status_code=401, content={"detail": exc.detail}, headers=_NO_STORE)
            clear_session_cookies(failed, settings)
            return failed
        raise

    lifetime = settings.jwt_access_token_minutes
    if result.account_type == "patient":
        lifetime = settings.patient_account_token_minutes
        access_token = create_patient_account_token(patient_id=result.patient_id, settings=settings, session_id=result.session_id)
    elif result.account_type == "platform_admin":
        lifetime = settings.platform_token_minutes
        access_token = create_platform_token(platform_admin_id=result.platform_admin_id, user_id=result.user_id,
                                             settings=settings, session_id=result.session_id)
    else:
        access_token = create_access_token(
            user_id=result.user_id, membership_id=result.membership_id, provider_id=result.provider_id, settings=settings,
            session_id=result.session_id,
        )
    response.headers.update(_NO_STORE)
    now = sessions.now()
    body = StaffRefreshResponse(
        access_token=access_token, expires_in=lifetime * 60,
        session_expires_in=_seconds(result.session_expires_at, now),
    )
    if transport == TRANSPORT_COOKIE:
        set_session_cookies(response, refresh_token=result.refresh_token, csrf_token=None,
                            session_expires_at=result.session_expires_at, settings=settings)
    else:
        body.refresh_token = result.refresh_token
        body.refresh_expires_in = _seconds(result.refresh_expires_at, now)
    return body


@router.post("/auth/logout", response_model=StaffLogoutResponse)
def logout_staff(response: Response, staff: _S_LOGOUT, sessions: StaffSessionServiceDependency) -> StaffLogoutResponse:
    sessions.logout(staff)
    clear_session_cookies(response, sessions.settings)
    return StaffLogoutResponse()


@router.post("/auth/logout-all", response_model=StaffSessionsEndedResponse)
def logout_staff_everywhere(response: Response, staff: _S_LOGOUT_ALL, sessions: StaffSessionServiceDependency) -> StaffSessionsEndedResponse:
    count = sessions.logout_all(staff)
    clear_session_cookies(response, sessions.settings)
    return StaffSessionsEndedResponse(sessions_ended=count)


@router.get("/auth/sessions", response_model=StaffSessionListResponse)
def list_own_sessions(staff: _S_LIST, sessions: StaffSessionServiceDependency) -> StaffSessionListResponse:
    rows = sessions.list_own(staff)
    return StaffSessionListResponse(
        items=[
            StaffSessionRead(
                session_id=row.id, client_type="web" if row.transport == TRANSPORT_COOKIE else "mobile",
                created_at=row.created_at, last_activity_at=row.last_activity_at, expires_at=row.expires_at,
                current=row.id == staff.session_id,
            )
            for row in rows
        ]
    )
