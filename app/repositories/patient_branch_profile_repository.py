"""The patient's record at a provider. Medical record numbers are issued PER PROVIDER by the database procedure
booking_ai.usp_get_or_create_patient_mrn (approved decision D5); there are no branch records or branch counters."""
from sqlalchemy import text
from sqlalchemy.orm import Session


class PatientBranchProfileRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def provider_record(self, *, provider_id: int, patient_id: int) -> dict:
        """The active profile and its number (created by the database when missing). Does not commit."""
        row = self.session.execute(
            text("EXEC booking_ai.usp_get_or_create_patient_mrn @provider_id = :provider_id, @patient_id = :patient_id"),
            {"provider_id": provider_id, "patient_id": patient_id},
        ).mappings().one()
        return dict(row)
