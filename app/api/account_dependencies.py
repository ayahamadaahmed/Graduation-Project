"""Services of the account routes, and the verified patient account of a patient route."""
import logging
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import DatabaseSession, build_staff_session_service, get_patient_service, staff_bearer_scheme
from app.core.config import get_settings
from app.integrations.account_mail import AccountMailer
from app.repositories.account_repository import AccountRepository, PatientSecurityRepository
from app.repositories.platform_repository import AccountSecurityRepository
from app.security.patient_account import PatientAccount, decode_patient_account_token
from app.security.tokens import SecurityConfigurationError, TokenError
from app.services.password_service import PasswordService
from app.services.patient_registration_service import PatientRegistrationService
from app.services.sign_in_service import SignInService

logger = logging.getLogger("uvicorn.error")


def get_sign_in_service(session: DatabaseSession) -> SignInService:
    return SignInService(
        repository=AccountRepository(session), security=AccountSecurityRepository(session),
        patient_security=PatientSecurityRepository(session), settings=get_settings(),
        sessions=build_staff_session_service(session))


def get_password_service(session: DatabaseSession) -> PasswordService:
    settings = get_settings()
    return PasswordService(
        repository=AccountRepository(session), security=AccountSecurityRepository(session),
        patient_security=PatientSecurityRepository(session), settings=settings, mailer=AccountMailer(settings),
        sessions=build_staff_session_service(session))


def get_registration_service(session: DatabaseSession) -> PatientRegistrationService:
    return PatientRegistrationService(
        patients=get_patient_service(session), passwords=get_password_service(session), settings=get_settings())


SignInDependency = Annotated[object, Depends(get_sign_in_service)]
PasswordDependency = Annotated[object, Depends(get_password_service)]
RegistrationDependency = Annotated[object, Depends(get_registration_service)]


def _refuse(code: int, error: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": error, "message": message},
                         headers={"WWW-Authenticate": "Bearer"} if code == 401 else None)


def current_patient(
    session: DatabaseSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(staff_bearer_scheme)],
):
    """(patient row, token claims) of a signed-in patient. The record and the session are re-read on every request."""
    if credentials is None:
        raise _refuse(401, "AUTH_REQUIRED", "A valid credential is required.")
    try:
        claims: PatientAccount = decode_patient_account_token(credentials.credentials)
    except TokenError as exc:
        from app.api.trust import peek_principal
        if peek_principal(credentials.credentials) not in (None, "patient_account"):
            raise _refuse(403, "CREDENTIAL_NOT_ACCEPTED", "This credential type is not accepted here.") from exc
        raise _refuse(401, "INVALID_ACCESS_TOKEN", "The access token is invalid or expired.") from exc
    except SecurityConfigurationError as exc:
        logger.error("auth_unavailable reason=patient_secret_misconfigured")
        raise _refuse(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.") from exc
    try:
        patient = AccountRepository(session).patient_by_id(claims.patient_id)
        if patient is None or not patient.is_active or patient.email_verified_at is None:
            raise _refuse(401, "INVALID_ACCESS_TOKEN", "The access token is invalid or expired.")
        build_staff_session_service(session).check_account(
            session_id=claims.session_id, account_type="patient", patient_account_id=patient.id)
    except SQLAlchemyError as exc:
        logger.error("auth_unavailable reason=database")
        raise _refuse(503, "AUTH_UNAVAILABLE", "Authentication is temporarily unavailable.") from exc
    return patient, claims


CurrentPatientAccount = Annotated[tuple, Depends(current_patient)]
