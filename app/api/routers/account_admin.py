"""Platform Admin own password and sessions, Provider Admin password reset by the Platform Admin, and patient invitations."""
from fastapi import APIRouter, Response

from app.api.account_dependencies import RegistrationDependency
from app.api.dependencies import DatabaseSession, PlatformServiceDependency, build_staff_session_service
from app.api.staff_session_cookies import clear_session_cookies
from app.api.trust import ProtectedPlatform, ProtectedProvider, ProtectedStaff
from app.core.ids import EntityIdPath
from app.schemas.account import (
    MessageResponse, PatientChangePasswordRequest, PatientInvitationRequest, PatientInvitationResponse, SignedOutResponse,
)
from app.schemas.platform import ProviderAdminCreateResponse

API = "/api/v1"
_CHANGE = ProtectedPlatform("POST", API + "/platform/auth/change-password")
_LOGOUT = ProtectedPlatform("POST", API + "/platform/auth/logout")
_LOGOUT_ALL = ProtectedPlatform("POST", API + "/platform/auth/logout-all")
_RESET_ADMIN = ProtectedPlatform("POST", API + "/platform/providers/{provider_id}/admins/{membership_id}/reset-password")
_P_INVITE = ProtectedProvider("POST", API + "/staff/patients/registrations")
_S_INVITE = ProtectedStaff("POST", API + "/staff/patients/registrations")

router = APIRouter(tags=["account administration"])


@router.post("/platform/auth/change-password", response_model=MessageResponse)
def platform_change_password(data: PatientChangePasswordRequest, actor: _CHANGE, response: Response,
                             service: PlatformServiceDependency) -> MessageResponse:
    service.change_own_password(actor, current_password=data.current_password, new_password=data.new_password)
    clear_session_cookies(response, service.settings)
    return MessageResponse(message="The password was changed. Sign in again.")


@router.post("/platform/auth/logout", response_model=SignedOutResponse)
def platform_logout(actor: _LOGOUT, response: Response, session: DatabaseSession) -> SignedOutResponse:
    sessions = build_staff_session_service(session)
    ended = sessions.logout_account(session_id=actor.session_id)
    clear_session_cookies(response, sessions.settings)
    return SignedOutResponse(sessions_ended=ended)


@router.post("/platform/auth/logout-all", response_model=SignedOutResponse)
def platform_logout_all(actor: _LOGOUT_ALL, response: Response, session: DatabaseSession) -> SignedOutResponse:
    sessions = build_staff_session_service(session)
    ended = sessions.revoke_user(actor.user_id, "logout_all")
    clear_session_cookies(response, sessions.settings)
    return SignedOutResponse(sessions_ended=ended)


@router.post("/platform/providers/{provider_id}/admins/{membership_id}/reset-password", response_model=ProviderAdminCreateResponse)
def reset_provider_admin_password(provider_id: EntityIdPath, membership_id: EntityIdPath, actor: _RESET_ADMIN,
                                  service: PlatformServiceDependency) -> ProviderAdminCreateResponse:
    created = service.reset_provider_admin_password(actor, provider_id, membership_id)
    return ProviderAdminCreateResponse(
        provider_id=created.provider_id, user_id=created.user_id, membership_id=created.membership_id, email=created.email,
        temporary_password=created.temporary_password)


@router.post("/staff/patients/registrations", response_model=PatientInvitationResponse, status_code=201)
def invite_patient(data: PatientInvitationRequest, provider: _P_INVITE, staff: _S_INVITE,
                   service: RegistrationDependency) -> PatientInvitationResponse:
    made = service.invite(staff=staff, provider=provider, national_id=data.national_id, full_name=data.full_name,
                          phone=data.phone, email=data.email, language=data.language)
    return PatientInvitationResponse(**made.__dict__)
