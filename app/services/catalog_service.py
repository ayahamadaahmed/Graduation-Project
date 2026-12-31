from datetime import date, datetime, time as dt_time
from zoneinfo import ZoneInfo

from app.models import (
    Branch,
    Doctor,
    DoctorAvailabilitySlot,
    Provider,
    Service,
    Specialty,
)
from app.repositories.catalog_repository import CatalogRepository
from app.repositories.public_filters import optional_filters


class CatalogService:
    def __init__(self, repository: CatalogRepository) -> None:
        self.repository = repository

    def get_provider(self, tenant_key: str) -> Provider | None:
        return self.repository.get_provider_by_tenant_key(tenant_key)

    def get_provider_by_id(self, provider_id: int) -> Provider | None:
        return self.repository.get_provider_by_id(provider_id)

    def get_branches(self, provider_id: int) -> list[Branch]:
        return self.repository.list_branches(provider_id)

    def get_specialties(
        self,
        provider_id: int,
    ) -> list[Specialty]:
        return self.repository.list_specialties(provider_id)

    def get_services(
        self,
        provider_id: int,
        service_type: str | None = None,
        doctor_id: int | None = None,
        specialty_id: int | None = None,
    ) -> list[Service]:

        return self.repository.list_services(
            provider_id=provider_id,
            service_type=service_type,
            doctor_id=doctor_id,
            specialty_id=specialty_id,
        )

    def get_doctors(
        self,
        provider_id: int,
        specialty_id: int | None,
        branch_id: int | None,
        service_id: int | None,
    ) -> list[dict]:
        return self.repository.list_doctors(
            provider_id=provider_id,
            specialty_id=specialty_id,
            branch_id=branch_id,
            service_id=service_id,
        )

    def get_available_slots(
        self,
        provider_id: int,
        slot_date: date,
        doctor_id: int | None,
        branch_id: int | None,
        limit: int,
    ) -> list[DoctorAvailabilitySlot]:
        return self.repository.list_available_slots(
            provider_id=provider_id,
            slot_date=slot_date,
            doctor_id=doctor_id,
            branch_id=branch_id,
            limit=limit,
        )
    def get_public_providers(
        self,
        *,
        org_type: str,
        sector_type: str | None = None,
        location: str | None = None,
    ) -> list[Provider]:

        normalized_type = (
            org_type
            .strip()
            .lower()
        )

        if normalized_type not in {
            "clinic",
            "hospital",
            "medical_center",
            "diagnostic_lab",
        }:
            raise ValueError(
                "org_type must be clinic, hospital, "
                "medical_center or diagnostic_lab"
            )

        return (
            self.repository
            .list_public_providers(
                org_type=normalized_type,
                **optional_filters(
                    sector_type,
                    location,
                ),
            )
        )

    def get_public_provider(
        self,
        provider_id: int,
    ) -> Provider | None:

        return (
            self.repository
            .get_public_provider_by_id(
                provider_id
            )
        )

    def get_public_provider_branches(
        self,
        provider_id: int,
    ) -> list[Branch] | None:

        provider = (
            self.get_public_provider(
                provider_id
            )
        )

        if provider is None:
            return None

        return (
            self.repository
            .list_branches(
                provider_id
            )
        )

    def search_public_services(
        self,
        *,
        query: str | None = None,
        limit: int = 20,
        sector_type: str | None = None,
        location: str | None = None,
        provider_id: int | None = None,
    ) -> list[dict]:
        """Stage 3D: provider_id keeps the search inside one provider (applied by the repository in SQL, before the limit)."""
        return self.repository.search_public_services(
            query=query,
            limit=limit,
            **optional_filters(
                sector_type,
                location,
            ),
            **(
                {"provider_id": provider_id}
                if provider_id is not None
                else {}
            ),
        )


    def search_public_doctor_services(
        self,
        *,
        specialty: str | None = None,
        doctor_name: str | None = None,
        service_query: str | None = None,
        limit: int = 50,
        sector_type: str | None = None,
        location: str | None = None,
        provider_id: int | None = None,
    ) -> list[dict]:
        """
        Search doctors across verified public providers.

        Repository enforces provider, doctor,
        specialty, branch and service eligibility.

        Stage 3A: provider_id keeps the search inside one provider
        (applied by the repository in SQL, before the limit).
        """

        return self.repository.search_public_doctor_services(
            specialty=specialty,
            doctor_name=doctor_name,
            service_query=service_query,
            limit=limit,
            **optional_filters(
                sector_type,
                location,
            ),
            **(
                {"provider_id": provider_id}
                if provider_id is not None
                else {}
            ),
        )

    def get_public_lab_available_slots(
        self,
        *,
        provider_id: int,
        branch_id: int,
        slot_date: date,
        limit: int = 20,
    ) -> list[dict] | None:
        """
        Public read-only laboratory availability (Stage 3F-lab): the times with a free place at ONE active branch of ONE verified,
        active diagnostic laboratory on one day, from the existing lab availability query (LabAvailabilityRepository, the same one
        the laboratory's own staff route uses). Past days are refused; today only later times. None when the provider is not a
        public laboratory. Nothing is reserved.
        """
        from app.repositories.lab_availability_repository import LabAvailabilityRepository

        if not 1 <= limit <= 50:
            raise ValueError("Invalid result limit.")
        provider = self.get_public_provider(provider_id)
        if provider is None or provider.org_type != "diagnostic_lab":
            return None
        now_local = datetime.now(ZoneInfo(provider.timezone))
        if slot_date < now_local.date():
            raise ValueError("Cannot search past availability.")
        rows = LabAvailabilityRepository(self.repository.session).list_available_slots(
            provider_id=provider_id,
            slot_date=slot_date,
            now_time=now_local.time().replace(tzinfo=None),
            is_today=slot_date == now_local.date(),
            branch_id=branch_id,
        )
        return [
            {"id": row["id"], "provider_id": provider_id, "branch_id": row["branch_id"], "slot_date": row["slot_date"],
             "start_time": row["start_time"], "end_time": row["end_time"]}
            for row in rows[:limit]
            if str(row["branch_id"]).lower() == str(branch_id).lower()
        ]

    def get_public_doctor_available_slots(
        self,
        *,
        provider_id: int,
        doctor_id: int,
        branch_id: int,
        service_id: int,
        slot_date: date,
        start_from: dt_time | None = None,
        start_until: dt_time | None = None,
        limit: int = 20,
        consultation_mode: str | None = None,
    ) -> list[DoctorAvailabilitySlot] | None:
        """
        Public read-only availability.

        Returns None when the provider is not
        publicly available or is not a clinic/hospital.
        """

        provider = self.get_public_provider(
            provider_id
        )

        if (
            provider is None
            or provider.org_type
            not in {"clinic", "hospital", "medical_center"}
        ):
            return None

        # Use the provider's local timezone.
        now_local = datetime.now(
            ZoneInfo(provider.timezone)
        )

        return (
            self.repository
            .list_public_doctor_available_slots(
                provider_id=provider_id,
                doctor_id=doctor_id,
                branch_id=branch_id,
                service_id=service_id,
                slot_date=slot_date,
                now_local=now_local,
                start_from=start_from,
                start_until=start_until,
                limit=limit,
                consultation_mode=consultation_mode,
            )
        )
