
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.models.patient import Patient
from app.models.patient_provider_profile import (
    PatientProviderProfile,
)


class PatientRepository:
    def __init__(
        self,
        session: Session,
    ) -> None:
        self.session = session

    def get_by_national_id_hash(
        self,
        national_id_hash: str,
    ) -> Patient | None:
        statement = select(Patient).where(
            Patient.national_id_hash
            == national_id_hash
        )

        return self.session.scalar(statement)

    def get_active_by_national_id_hash(
        self,
        national_id_hash: str,
    ) -> Patient | None:
        statement = select(Patient).where(
            Patient.national_id_hash
            == national_id_hash,
            Patient.is_active == 1,
        )

        return self.session.scalar(statement)

    def get_provider_profile(
        self,
        *,
        patient_id: int,
        provider_id: int,
    ) -> PatientProviderProfile | None:
        statement = select(
            PatientProviderProfile
        ).where(
            PatientProviderProfile.patient_id
            == patient_id,
            PatientProviderProfile.provider_id
            == provider_id,
        )

        return self.session.scalar(statement)

    def generate_patient_code(
        self,
        year: int,
    ) -> str:
        # The database owns the sequence. The first SELECT opens the transaction the procedure requires.
        statement = text(
            "SET NOCOUNT ON; "
            "DECLARE @started int; SELECT @started = COUNT(*) FROM (SELECT TOP (1) id FROM accounts.patients) AS t; "
            "DECLARE @code varchar(20); "
            "EXEC accounts.usp_generate_patient_code @Year = :year, @PatientCode = @code OUTPUT; "
            "SELECT @code;"
        )
        return self.session.execute(statement, {"year": year}).scalar_one()

    def assign_medical_record_number(self, profile) -> None:
        """The provider's record number of this patient (created by the database when missing)."""
        row = self.session.execute(
            text("EXEC booking_ai.usp_get_or_create_patient_mrn @provider_id = :provider_id, @patient_id = :patient_id"),
            {"provider_id": profile.provider_id, "patient_id": profile.patient_id},
        ).mappings().one()
        set_committed_value(profile, "medical_record_number", row["medical_record_number"])

    def create_patient(
        self,
        *,
        patient_code: str,
        national_id_hash: str,
        national_id_encrypted: bytes,
        national_id_last4: str,
        full_name_ar: str,
        full_name_en: str | None,
        phone: str,
        preferred_language: str,
    ) -> Patient:
        patient = Patient(
            patient_code=patient_code,
            national_id_hash=national_id_hash,
            national_id_encrypted=(
                national_id_encrypted
            ),
            national_id_last4=(
                national_id_last4
            ),
            full_name_ar=full_name_ar,
            full_name_en=full_name_en,
            date_of_birth=None,
            gender=None,
            phone=phone,
            email=None,
            preferred_language=(
                preferred_language
            ),
            location=None,
            digital_literacy_flag=(
                "phone_only"
            ),
            is_active=True,
        )

        self.session.add(patient)
        self.session.flush()

        return patient

    def create_provider_profile(
        self,
        *,
        patient_id: int,
        provider_id: int,
        preferred_channel: str,
    ) -> PatientProviderProfile:
        profile = PatientProviderProfile(
            patient_id=patient_id,
            provider_id=provider_id,
            medical_record_number=None,
            preferred_channel=(
                preferred_channel
            ),
            consent_status="pending",
            consent_timestamp=None,
            is_active=True,
        )

        self.session.add(profile)
        self.session.flush()
        self.assign_medical_record_number(profile)

        return profile


    def get_active_by_id(
    self,
    patient_id: int,
) -> Patient | None:

        statement = (
            select(
                Patient
            )
            .where(
                Patient.id
                == patient_id,

                Patient.is_active
                == 1,
            )
        )

        return self.session.scalar(
            statement
        )