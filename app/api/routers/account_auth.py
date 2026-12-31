"""Sign-in and password reset for every account type, and activation of a patient account. All anonymous and throttled."""
import logging

from fastapi import APIRouter, BackgroundTasks, Request, Response

from app.api.account_dependencies import PasswordDependency, RegistrationDependency, SignInDependency
from app.api.staff_session_cookies import set_session_cookies
from app.core.config import get_settings
from app.schemas.account import (
    CompleteRegistrationRequest, ForgotPasswordRequest, MessageResponse, ResetPasswordRequest, SignInRequest, SignInResponse,
)
from app.security import login_throttle

logger = logging.getLogger("uvicorn.error")
router = APIRouter(tags=["accounts"])

_FORGOT_ANSWER = "If an account uses this email, a message with the next step has been sent."


def _throttle(request: Request, email: str | None = None) -> None:
    settings = get_settings()
    login_throttle.enforce(request, login_throttle.BUCKET_LOGIN, settings)
    if email is not None:
        login_throttle.enforce_account(email, settings)


@router.post("/auth/sign-in", response_model=SignInResponse, response_model_exclude_none=True)
def sign_in(data: SignInRequest, request: Request, response: Response, service: SignInDependency) -> SignInResponse:
    _throttle(request, data.email)
    result = service.sign_in(email=data.email, password=data.password, provider_id=data.provider_id, client_type=data.client_type)
    response.headers["Cache-Control"] = "no-store"
    if result.status == "clinic_selection_required":
        return SignInResponse(status=result.status, account_type=result.account_type, clinics=result.clinics)
    body = SignInResponse(
        status=result.status, account_type=result.account_type, role=result.role, access_token=result.access_token,
        token_type="bearer", expires_in=result.expires_in, user_id=result.user_id, membership_id=result.membership_id,
        provider_id=result.provider_id, patient_id=result.patient_id, password_change_required=result.password_change_required)
    issued = result.issued
    if issued is not None:
        sessions = service.sessions
        now = sessions.now()
        body.session_expires_in = max(0, int((issued.session_expires_at - now).total_seconds()))
        if issued.transport == "cookie":
            set_session_cookies(response, refresh_token=issued.refresh_token, csrf_token=issued.csrf_token,
                                session_expires_at=issued.session_expires_at, settings=sessions.settings)
            body.csrf_token = issued.csrf_token
        else:
            body.refresh_token = issued.refresh_token
            body.refresh_expires_in = max(0, int((issued.refresh_expires_at - now).total_seconds()))
    return body


@router.post("/auth/password/forgot", response_model=MessageResponse)
def forgot_password(data: ForgotPasswordRequest, request: Request, tasks: BackgroundTasks, service: PasswordDependency) -> MessageResponse:
    _throttle(request, data.email)
    send = service.forgot(email=data.email, ip=request.client.host if request.client else None)
    if send is not None:
        def deliver() -> None:
            try:
                send()
            except Exception as exc:  # noqa: BLE001 - never reveal whether the address exists
                logger.error("account_mail event=reset_failed reason=%s", type(exc).__name__)
        tasks.add_task(deliver)
    return MessageResponse(message=_FORGOT_ANSWER)


@router.post("/auth/password/reset", response_model=MessageResponse)
def reset_password(data: ResetPasswordRequest, request: Request, service: PasswordDependency) -> MessageResponse:
    _throttle(request)
    service.reset(token=data.token, new_password=data.new_password)
    return MessageResponse(message="The password was changed. Sign in with the new password.")


@router.post("/patient/auth/complete-registration", response_model=MessageResponse)
def complete_registration(data: CompleteRegistrationRequest, request: Request, service: RegistrationDependency) -> MessageResponse:
    _throttle(request)
    service.complete(token=data.token, password=data.password)
    return MessageResponse(message="The account is active. Sign in with your email and password.")
