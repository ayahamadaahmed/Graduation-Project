from fastapi import APIRouter
from app.core.ids import EntityIdPath
from app.api.dependencies import (
    CurrentProvider,
    PatientServiceDependency,
)
from app.schemas.patient import (
    PatientLookupRequest,
    PatientLookupResponse,
    PatientResolveRequest,
    PatientResolution,
    PatientProfileUpdateRequest,
    PatientProfileUpdateResponse,
)

from app.api.trust import ProtectedContext, ProtectedProvider, ProtectedStaff
from app.api.patient_binding import enforce_patient_binding

# P2-06: tenant and caller come from a verified credential; the route registry holds the policy.
_P_PATCH_API_V1_PATIENTS_PATIENT_ID_PROFILE = ProtectedProvider("PATCH", "/api/v1/patients/{patient_id}/profile")
_P_POST_API_V1_PATIENTS_LOOKUP = ProtectedProvider("POST", "/api/v1/patients/lookup")
_P_POST_API_V1_PATIENTS_RESOLVE = ProtectedProvider("POST", "/api/v1/patients/resolve")
_C_PATCH_API_V1_PATIENTS_PATIENT_ID_PROFILE = ProtectedContext("PATCH", "/api/v1/patients/{patient_id}/profile")
_C_POST_API_V1_PATIENTS_LOOKUP = ProtectedContext("POST", "/api/v1/patients/lookup")
_C_POST_API_V1_PATIENTS_RESOLVE = ProtectedContext("POST", "/api/v1/patients/resolve")


router = APIRouter(
    prefix="/patients",
    tags=["patients"],
)


@router.post(
    "/resolve",
    response_model=PatientResolution,
)
def resolve_patient(
    data: PatientResolveRequest,
    provider: _P_POST_API_V1_PATIENTS_RESOLVE,
    context: _C_POST_API_V1_PATIENTS_RESOLVE,
    service: PatientServiceDependency,
) -> PatientResolution:
    enforce_patient_binding(context, operation="book", national_id=data.national_id, phone=data.phone)
    return service.resolve_for_booking(
        provider_id=provider.id,
        provider_timezone=provider.timezone,
        national_id=data.national_id,
        patient_name=data.patient_name,
        phone=data.phone,
        preferred_language=(
            data.preferred_language
        ),
        channel=data.channel,
    )


@router.post(
    "/lookup",
    response_model=PatientLookupResponse,
)

def lookup_patient(
    data: PatientLookupRequest,
    provider: _P_POST_API_V1_PATIENTS_LOOKUP,
    context: _C_POST_API_V1_PATIENTS_LOOKUP,
    service: PatientServiceDependency,
) -> PatientLookupResponse:

    enforce_patient_binding(context, operation="view", national_id=data.national_id)
    patient = service.lookup(
        provider_id=provider.id,
        national_id=data.national_id,
        language=data.language,
    )

    return PatientLookupResponse(
        found=patient is not None,
        patient=patient,
    )


@router.patch(
    "/{patient_id}/profile",
    response_model=
        PatientProfileUpdateResponse,
)
def update_patient_profile(
    patient_id: EntityIdPath,

    data:
        PatientProfileUpdateRequest,

    provider:
        _P_PATCH_API_V1_PATIENTS_PATIENT_ID_PROFILE,

    context:
        _C_PATCH_API_V1_PATIENTS_PATIENT_ID_PROFILE,

    service:
        PatientServiceDependency,
) -> PatientProfileUpdateResponse:

    enforce_patient_binding(context, operation="update_profile", patient_id=patient_id)

    return service.update_profile(
        provider_id=
            provider.id,

        patient_id=
            patient_id,

        patient_name=
            data.patient_name,

        phone=
            data.phone,

        language=
            data.language,

        channel=
            data.channel,
    )