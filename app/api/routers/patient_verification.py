"""Patient verification by one-time code (F2). Service-only: the calling AI gateway or voice gateway holds a service credential
with the ``patients:verify`` scope; the patient proves identity by typing or speaking the code that was sent to the phone on file."""

from fastapi import APIRouter

from app.core.ids import EntityIdPath
from app.api.dependencies import PatientVerificationServiceDependency
from app.api.trust import ProtectedProvider, ProtectedService
from app.schemas.patient_verification import (
    ChallengeCreateRequest,
    ChallengeCreateResponse,
    ChallengeRevokeResponse,
    ChallengeVerifyRequest,
    ChallengeVerifyResponse,
)

_START = "/api/v1/patient-verification/challenges"
_VERIFY = "/api/v1/patient-verification/challenges/{challenge_id}/verify"
_REVOKE = "/api/v1/patient-verification/challenges/{challenge_id}/revoke"

_P_START = ProtectedProvider("POST", _START)
_S_START = ProtectedService("POST", _START)
_P_VERIFY = ProtectedProvider("POST", _VERIFY)
_S_VERIFY = ProtectedService("POST", _VERIFY)
_P_REVOKE = ProtectedProvider("POST", _REVOKE)
_S_REVOKE = ProtectedService("POST", _REVOKE)

router = APIRouter(prefix="/patient-verification", tags=["patient-verification"])


@router.post("/challenges", response_model=ChallengeCreateResponse, status_code=202)
def start_challenge(
    data: ChallengeCreateRequest,
    provider: _P_START,
    caller: _S_START,
    service: PatientVerificationServiceDependency,
) -> ChallengeCreateResponse:
    result = service.start(
        provider_id=provider.id,
        service_name=caller.service,
        phone=data.phone,
        channel=data.channel,
        intent=data.intent,
        language=data.language,
    )
    return ChallengeCreateResponse(
        challenge_id=str(result.challenge_id),
        expires_in_seconds=result.expires_in_seconds,
        resend_after_seconds=result.resend_after_seconds,
        delivery=result.delivery,
    )


@router.post("/challenges/{challenge_id}/verify", response_model=ChallengeVerifyResponse)
def verify_challenge(
    challenge_id: EntityIdPath,
    data: ChallengeVerifyRequest,
    provider: _P_VERIFY,
    caller: _S_VERIFY,
    service: PatientVerificationServiceDependency,
) -> ChallengeVerifyResponse:
    result = service.verify(
        provider_id=provider.id, service_name=caller.service, challenge_id=challenge_id, code=data.code
    )
    return ChallengeVerifyResponse(
        patient_credential=result.credential,
        expires_in_seconds=result.expires_in_seconds,
        operations=result.operations,
    )


@router.post("/challenges/{challenge_id}/revoke", response_model=ChallengeRevokeResponse)
def revoke_challenge(
    challenge_id: EntityIdPath,
    provider: _P_REVOKE,
    caller: _S_REVOKE,
    service: PatientVerificationServiceDependency,
) -> ChallengeRevokeResponse:
    return ChallengeRevokeResponse(
        revoked=service.revoke(provider_id=provider.id, service_name=caller.service, challenge_id=challenge_id)
    )