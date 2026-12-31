from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
)

from app.api.dependencies import DatabaseSession
from app.repositories.staff_ehr_repository import StaffEHRRepository
from app.api.dependencies import (
    CurrentProvider,
    PatientServiceDependency,
    StaffAuditServiceDependency,
)
from app.schemas.patient import (
    PatientLookupRequest,
)
from app.schemas.staff_patient import (
    StaffPatientLookupResponse,
    StaffPatientLookupResult,
)
from app.security.rbac import (
    require_staff_roles,
)
from app.security.staff_context import (
    StaffContext,
)

from app.api.trust import ProtectedProvider, ProtectedStaff

# P2-06: tenant and caller come from a verified credential; the route registry holds the policy.
_P_POST_API_V1_STAFF_PATIENTS_LOOKUP = ProtectedProvider("POST", "/api/v1/staff/patients/lookup")
_S_POST_API_V1_STAFF_PATIENTS_LOOKUP = ProtectedStaff("POST", "/api/v1/staff/patients/lookup")


router = APIRouter(
    prefix="/staff/patients",
    tags=["staff patients"],
)


StaffPatientReader = Annotated[
    StaffContext,
    Depends(
        require_staff_roles(
            "doctor",
            "receptionist",
            "lab_staff",
        )
    ),
]

@router.post(
    "/lookup",
    response_model=(
        StaffPatientLookupResponse
    ),
)
def lookup_patient_for_staff(
    data: PatientLookupRequest,
    provider: _P_POST_API_V1_STAFF_PATIENTS_LOOKUP,
    staff: _S_POST_API_V1_STAFF_PATIENTS_LOOKUP,
    service: PatientServiceDependency,
    audit: StaffAuditServiceDependency,
    session: DatabaseSession,
) -> StaffPatientLookupResponse:

    patient = service.lookup(
        provider_id=provider.id,
        national_id=data.national_id,
        language=data.language,
    )

    if patient is not None and staff.role == "doctor" and not (
        staff.doctor_id is not None and StaffEHRRepository(session).doctor_has_care_relationship(
            provider_id=provider.id, patient_id=patient.patient_id, doctor_id=staff.doctor_id)
    ):
        patient = None   # a patient the doctor does not treat looks exactly like an unknown one

    if patient is None:

        audit.record(
            provider_id=provider.id,
            user_id=staff.user_id,
            membership_id=(
                staff.membership_id
            ),
            action="patient.lookup",
            resource_type="patient",
            outcome="not_found",
        )

        return StaffPatientLookupResponse(
            found=False,
            patient=None,
        )

    audit.record(
        provider_id=provider.id,
        user_id=staff.user_id,
        membership_id=(
            staff.membership_id
        ),
        patient_id=(
            patient.patient_id
        ),
        action="patient.lookup",
        resource_type="patient",
        outcome="success",
    )

    return StaffPatientLookupResponse(
        found=True,
        patient=(
            StaffPatientLookupResult(
                patient_id=(
                    patient.patient_id
                ),
                patient_code=(
                    patient.patient_code
                ),
                display_name=(
                    patient.display_name
                ),
                masked_national_id=(
                    patient.masked_national_id
                ),
                phone=patient.phone,
            )
        ),
    )