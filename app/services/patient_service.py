import hmac
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

from app.core.patient_identity import (
    PatientIdentityProtector,
)
from app.repositories.patient_repository import (
    PatientRepository,
)
from app.schemas.patient import (
    PatientLookupResult,
    PatientRead,
    PatientResolution,
)
from app.schemas.patient import (
    PatientProfileUpdateResponse,
)

_DIGIT_TRANSLATION = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
    "01234567890123456789",
)

_EGYPTIAN_MOBILE_PATTERN = re.compile(
    r"01[0125]\d{8}\Z"
)


class PatientService:
    def __init__(
        self,
        repository: PatientRepository,
        identity_protector: (
            PatientIdentityProtector
        ),
    ) -> None:
        self.repository = repository
        self.identity_protector = (
            identity_protector
        )

    def resolve_for_booking(
        self,
        *,
        provider_id: int,
        provider_timezone: str,
        national_id: str,
        patient_name: str,
        phone: str,
        preferred_language: str,
        channel: str,
        verified_phone_only: bool = False,
    ) -> PatientResolution:
        """Find or create the patient record of a booking (the staff flow, unchanged when ``verified_phone_only`` is False).

        ``verified_phone_only`` (p45, the AI services' phone-credential bookings): the caller proved control of ``phone`` only. An EXISTING
        record of that national ID is used only if it is active and its stored phone IS that phone; otherwise the booking stops with the one
        refusal ``identity_refusal()`` (never "new patient", never a word on whether or why a record exists), before anything is written.
        """
        name = self._normalize_name(
            patient_name
        )

        normalized_phone = (
            self._normalize_phone(phone)
        )

        try:
            protected_id = (
                self.identity_protector
                .protect(national_id)
            )

        except ValueError as exc:
            raise HTTPException(
                status_code=(
                    status
                    .HTTP_422_UNPROCESSABLE_ENTITY
                ),
                detail={
                    "code": "INVALID_NATIONAL_ID",
                    "message": str(exc),
                },
            ) from exc

        patient = (
            self.repository
            .get_by_national_id_hash(
                protected_id.hash_value
            )
        )

        if verified_phone_only and patient is not None:
            self._require_phone_owner(patient, normalized_phone)

        patient_created = False
        profile_created = False

        try:
            if patient is None:
                year = datetime.now(
                    ZoneInfo(provider_timezone)
                ).year

                patient_code = (
                    self.repository
                    .generate_patient_code(year)
                )

                full_name_en = (
                    name
                    if preferred_language == "en"
                    else None
                )

                patient = (
                    self.repository.create_patient(
                        patient_code=patient_code,
                        national_id_hash=(
                            protected_id.hash_value
                        ),
                        national_id_encrypted=(
                            protected_id
                            .encrypted_value
                        ),
                        national_id_last4=(
                            protected_id.last4
                        ),
                        full_name_ar=name,
                        full_name_en=full_name_en,
                        phone=normalized_phone,
                        preferred_language=(
                            preferred_language
                        ),
                    )
                )

                patient_created = True

            elif not patient.is_active:
                raise HTTPException(
                    status_code=(
                        status.HTTP_409_CONFLICT
                    ),
                    detail={
                        "code": "PATIENT_INACTIVE",
                        "message": (
                            "The patient account "
                            "is inactive."
                        ),
                    },
                )

            profile = (
                self.repository
                .get_provider_profile(
                    patient_id=patient.id,
                    provider_id=provider_id,
                )
            )

            if profile is None:
                profile = (
                    self.repository
                    .create_provider_profile(
                        patient_id=patient.id,
                        provider_id=provider_id,
                        preferred_channel=channel,
                    )
                )

                profile_created = True

            self.repository.session.commit()

            self.repository.session.refresh(
                patient
            )

            self.repository.session.refresh(
                profile
            )

        except IntegrityError:
            self.repository.session.rollback()

            # Another request may have created
            # the same patient concurrently.
            patient = (
                self.repository
                .get_by_national_id_hash(
                    protected_id.hash_value
                )
            )

            if patient is not None and verified_phone_only:
                self._require_phone_owner(patient, normalized_phone)

            if patient is None:
                raise HTTPException(
                    status_code=(
                        status.HTTP_409_CONFLICT
                    ),
                    detail={
                        "code": (
                            "PATIENT_CREATE_CONFLICT"
                        ),
                        "message": (
                            "Patient creation "
                            "conflicted with another "
                            "request."
                        ),
                    },
                )

            profile = (
                self.repository
                .get_provider_profile(
                    patient_id=patient.id,
                    provider_id=provider_id,
                )
            )

            if profile is None:
                try:
                    profile = (
                        self.repository
                        .create_provider_profile(
                            patient_id=patient.id,
                            provider_id=provider_id,
                            preferred_channel=(
                                channel
                            ),
                        )
                    )

                    self.repository.session.commit()

                    self.repository.session.refresh(
                        profile
                    )

                    profile_created = True

                except IntegrityError:
                    self.repository.session.rollback()

                    profile = (
                        self.repository
                        .get_provider_profile(
                            patient_id=patient.id,
                            provider_id=provider_id,
                        )
                    )

                    if profile is None:
                        raise HTTPException(
                            status_code=(
                                status
                                .HTTP_409_CONFLICT
                            ),
                            detail={
                                "code": (
                                    "PROFILE_CREATE_"
                                    "CONFLICT"
                                ),
                                "message": (
                                    "Provider profile "
                                    "could not be created."
                                ),
                            },
                        )

            patient_created = False

        return PatientResolution(
            patient=PatientRead.model_validate(
                patient
            ),
            provider_profile_id=profile.id,
            patient_created=patient_created,
            provider_profile_created=(
                profile_created
            ),
        )

    # ------------------------------------------------------------------------------------------------ p45: phone-credential identity
    @staticmethod
    def identity_refusal() -> HTTPException:
        """The ONE answer when a phone-verified caller may not use the record of the national ID they typed (another phone, inactive, or any
        doubt). The same status, code and words for every reason; it names no reason and no record."""
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "IDENTITY_VERIFICATION_REQUIRED",
                "message": "This booking cannot be completed here. Please contact the provider to verify the patient's identity.",
            },
        )

    def _phone_owns(self, patient, normalized_phone: str) -> bool:
        """True only for an active record whose OWN stored phone is the verified phone (compared normalized, in constant time)."""
        if patient is None or not patient.is_active or not patient.phone:
            return False
        try:
            stored = self._normalize_phone(patient.phone)
        except HTTPException:
            return False
        return hmac.compare_digest(stored.encode(), normalized_phone.encode())

    def _require_phone_owner(self, patient, normalized_phone: str) -> None:
        if not self._phone_owns(patient, normalized_phone):
            raise self.identity_refusal()

    def verified_profile(
        self,
        *,
        provider_id: int,
        national_id: str,
        phone: str,
    ) -> tuple[str, str] | None:
        """(display name, preferred language) of the patient a phone-verified caller may reuse, else None.

        Only when ONE record has this national ID, it is active, its own stored phone is the verified ``phone``, and it has an active profile
        at THIS provider (tenant-scoped). None for every other case, so the caller cannot tell them apart. A national ID alone is never enough.
        """
        normalized_phone = self._normalize_phone(phone)
        try:
            national_id_hash = self.identity_protector.hash_national_id(national_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "INVALID_NATIONAL_ID", "message": "The national ID must contain 14 digits."},
            ) from exc
        patient = self.repository.get_by_national_id_hash(national_id_hash)
        if not self._phone_owns(patient, normalized_phone):
            return None
        profile = self.repository.get_provider_profile(patient_id=patient.id, provider_id=provider_id)
        if profile is None or not profile.is_active:
            return None
        language = patient.preferred_language if patient.preferred_language in ("ar", "en") else "ar"
        if language == "en":
            name = patient.full_name_en or patient.full_name_ar
        else:
            name = patient.full_name_ar or patient.full_name_en
        if not name:
            return None
        return name, language

    def lookup(
        self,
        *,
        provider_id: int,
        national_id: str,
        language: str,
    ) -> PatientLookupResult | None:
        try:
            national_id_hash = (
                self.identity_protector
                .hash_national_id(national_id)
            )

        except ValueError as exc:
            raise HTTPException(
                status_code=(
                    status
                    .HTTP_422_UNPROCESSABLE_ENTITY
                ),
                detail={
                    "code": "INVALID_NATIONAL_ID",
                    "message": str(exc),
                },
            ) from exc

        patient = (
            self.repository
            .get_active_by_national_id_hash(
                national_id_hash
            )
        )

        if patient is None:
            return None

        provider_profile = (
            self.repository
            .get_provider_profile(
                patient_id=patient.id,
                provider_id=provider_id,
            )
        )

        if (
            provider_profile is None
            or not provider_profile.is_active
        ):
            return None

        display_name = (
            patient.full_name_en
            if (
                language == "en"
                and patient.full_name_en
            )
            else patient.full_name_ar
        )

        return PatientLookupResult(
            patient_id=patient.id,
            patient_code=patient.patient_code,
            display_name=display_name,
            masked_national_id=(
                patient.masked_national_id
            ),
            phone=patient.phone,
        )

    @staticmethod
    def _normalize_name(
        value: str,
    ) -> str:
        normalized = " ".join(
            value.strip().split()
        )

        if len(normalized) < 2:
            raise HTTPException(
                status_code=(
                    status
                    .HTTP_422_UNPROCESSABLE_ENTITY
                ),
                detail={
                    "code": "INVALID_PATIENT_NAME",
                    "message": (
                        "Patient name is too short."
                    ),
                },
            )

        return normalized

    @staticmethod
    def _normalize_phone(
        value: str,
    ) -> str:

        translated = (
            value.strip()
            .translate(
                _DIGIT_TRANSLATION
            )
        )

        normalized = re.sub(
            r"[\s()\-]",
            "",
            translated,
        )

        # International Egyptian format:
        # +201012345678 -> 01012345678
        if normalized.startswith(
            "+20"
        ):
            normalized = (
                "0"
                + normalized[3:]
            )

        # 201012345678 -> 01012345678
        elif normalized.startswith(
            "20"
        ):
            normalized = (
                "0"
                + normalized[2:]
            )

        if not (
            _EGYPTIAN_MOBILE_PATTERN
            .fullmatch(
                normalized
            )
        ):
            raise HTTPException(
                status_code=(
                    status
                    .HTTP_422_UNPROCESSABLE_ENTITY
                ),
                detail={
                    "code":
                        "INVALID_PHONE",

                    "message": (
                        "Egyptian mobile number must contain "
                        "11 digits and start with 010, 011, "
                        "012, or 015."
                    ),
                },
            )

        return normalized


    def update_profile(
    self,
    *,
    provider_id: int,
    patient_id: int,
    patient_name: str | None,
    phone: str | None,
    language: str,
    channel: str,
) -> PatientProfileUpdateResponse:

        session = (
            self.repository.session
        )

        # ========================================================
        # 1. Resolve active patient
        # ========================================================

        patient = (
            self.repository
            .get_active_by_id(
                patient_id
            )
        )

        if patient is None:

            raise HTTPException(
                status_code=
                    status.HTTP_404_NOT_FOUND,

                detail={
                    "code":
                        "PATIENT_NOT_FOUND",

                    "message":
                        (
                            "No active patient "
                            "was found."
                        ),
                },
            )

        # ========================================================
        # 2. Tenant / provider authorization
        #
        # A provider must not update a patient
        # that has no profile under that provider.
        # ========================================================

        provider_profile = (
            self.repository
            .get_provider_profile(
                patient_id=
                    patient.id,

                provider_id=
                    provider_id,
            )
        )

        if provider_profile is None:

            raise HTTPException(
                status_code=
                    status.HTTP_404_NOT_FOUND,

                detail={
                    "code":
                        "PATIENT_NOT_FOUND_FOR_PROVIDER",

                    "message":
                        (
                            "The patient is not registered "
                            "with this healthcare provider."
                        ),
                },
            )

        # ========================================================
        # 3. Normalize requested updates
        # ========================================================

        updated_fields: list[str] = []

        normalized_name: str | None = None
        normalized_phone: str | None = None

        if patient_name is not None:

            normalized_name = (
                self._normalize_name(
                    patient_name
                )
            )

        if phone is not None:

            normalized_phone = (
                self._normalize_phone(
                    phone
                )
            )

        # ========================================================
        # 4. Apply changes
        # ========================================================

        try:

            if normalized_name is not None:

                if language == "en":

                    if (
                        patient.full_name_en
                        != normalized_name
                    ):

                        patient.full_name_en = (
                            normalized_name
                        )

                        updated_fields.append(
                            "patient_name"
                        )

                else:

                    if (
                        patient.full_name_ar
                        != normalized_name
                    ):

                        patient.full_name_ar = (
                            normalized_name
                        )

                        updated_fields.append(
                            "patient_name"
                        )

            if normalized_phone is not None:

                if (
                    patient.phone
                    != normalized_phone
                ):

                    patient.phone = (
                        normalized_phone
                    )

                    updated_fields.append(
                        "phone"
                    )

            session.flush()
            session.commit()

            session.refresh(
                patient
            )

        except Exception:

            session.rollback()
            raise

        # ========================================================
        # 5. Trusted response
        # ========================================================

        if language == "en":

            display_name = (
                patient.full_name_en
                or
                patient.full_name_ar
            )

        else:

            display_name = (
                patient.full_name_ar
                or
                patient.full_name_en
            )

        return PatientProfileUpdateResponse(
            patient_id=
                patient.id,

            display_name=
                display_name,

            phone=
                patient.phone,

            updated_fields=
                updated_fields,
        )