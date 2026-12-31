"""The patient's medical record number for a booking. The number belongs to the PROVIDER, whichever branch is visited.
The names keep "branch" because the booking answers call the field ``branch_medical_record_number`` and clients read it."""
from dataclasses import dataclass

from app.repositories.patient_branch_profile_repository import (
    PatientBranchProfileRepository,
)


@dataclass(frozen=True, slots=True)
class BranchProfileResult:
    profile_id: int
    medical_record_number: str
    created: bool


class PatientBranchProfileService:
    def __init__(
        self,
        repository: PatientBranchProfileRepository,
    ) -> None:
        self.repository = repository

    def resolve(
        self,
        *,
        provider_id: int,
        branch_id: int,
        patient_id: int,
        year: int,
    ) -> BranchProfileResult:
        record = self.repository.provider_record(provider_id=provider_id, patient_id=patient_id)
        return BranchProfileResult(
            profile_id=int(record["provider_profile_id"]),
            medical_record_number=str(record["medical_record_number"]),
            created=False,
        )
