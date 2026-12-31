"""A signed-in patient: own profile, password and sessions. No route takes a patient id."""
from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select

from app.api.account_dependencies import CurrentPatientAccount, PasswordDependency
from app.api.dependencies import DatabaseSession, build_staff_session_service
from app.api.staff_session_cookies import clear_session_cookies
from app.models.patient_provider_profile import PatientProviderProfile
from app.models.provider import Provider
from app.schemas.account import (
    MessageResponse, PatientChangePasswordRequest, PatientClinic, PatientMeResponse, SignedOutResponse,
)
from app.security.role_access import role_permissions

router = APIRouter(prefix="/patient", tags=["patient account"])


@router.get("/me", response_model=PatientMeResponse)
def patient_me(account: CurrentPatientAccount, session: DatabaseSession) -> PatientMeResponse:
    patient, _ = account
    if "patients.read" not in role_permissions(session, "patient"):
        raise HTTPException(status_code=403, detail={"code": "PERMISSION_DENIED", "message": "This account may not read this."})
    rows = session.execute(
        select(PatientProviderProfile.medical_record_number, Provider.id, Provider.name)
        .join(Provider, Provider.id == PatientProviderProfile.provider_id)
        .where(PatientProviderProfile.patient_id == patient.id, PatientProviderProfile.is_active == True)  # noqa: E712
        .order_by(Provider.id))
    return PatientMeResponse(
        patient_id=patient.id, patient_code=patient.patient_code, full_name_ar=patient.full_name_ar,
        full_name_en=patient.full_name_en, email=patient.email, phone=patient.phone,
        preferred_language=patient.preferred_language,
        clinics=[PatientClinic(provider_id=r[1], name=r[2], medical_record_number=r[0]) for r in rows])


@router.post("/auth/change-password", response_model=MessageResponse)
def patient_change_password(data: PatientChangePasswordRequest, account: CurrentPatientAccount, response: Response,
                            service: PasswordDependency) -> MessageResponse:
    patient, _ = account
    service.change_patient_password(patient=patient, current_password=data.current_password, new_password=data.new_password)
    if service.sessions is not None and service.sessions.enabled:
        clear_session_cookies(response, service.sessions.settings)
    return MessageResponse(message="The password was changed. Sign in again.")


@router.post("/auth/logout", response_model=SignedOutResponse)
def patient_logout(account: CurrentPatientAccount, response: Response, session: DatabaseSession) -> SignedOutResponse:
    _, claims = account
    sessions = build_staff_session_service(session)
    ended = sessions.logout_account(session_id=claims.session_id)
    clear_session_cookies(response, sessions.settings)
    return SignedOutResponse(sessions_ended=ended)


@router.post("/auth/logout-all", response_model=SignedOutResponse)
def patient_logout_all(account: CurrentPatientAccount, response: Response, session: DatabaseSession) -> SignedOutResponse:
    patient, _ = account
    sessions = build_staff_session_service(session)
    ended = sessions.revoke_patient(patient.id, "logout_all")
    clear_session_cookies(response, sessions.settings)
    return SignedOutResponse(sessions_ended=ended)
