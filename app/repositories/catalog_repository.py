from datetime import date, datetime, time as dt_time
import time
import logging

from sqlalchemy.orm import Session

from app.models import (
    Branch,
    Doctor,
    DoctorAvailabilitySlot,
    DoctorBranch,
    Provider,
    Service,
    Specialty,
    
)
from sqlalchemy import Integer, Select, literal, or_, select
from app.models.doctor import DoctorService
from app.services.booking_eligibility import ineligibility
from app.repositories.public_filters import (
    apply_provider_filters,
    branch_location_clause,
    contains_clause,
    name_like_clause,
    normalize_location,
    normalize_sector,
    search_text,
    shown_to_patients,
)


logger = logging.getLogger(
    "uvicorn.error"
)

PUBLIC_DOCTOR_ROWS = 50          # the most rows one public doctor search gives

class CatalogRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_provider_by_tenant_key(
        self,
        tenant_key: str,
    ) -> Provider | None:

        total_started_at = (
            time.perf_counter()
        )
        
        checkout_started_at = (
            time.perf_counter()
        )

        self.session.connection()

        checkout_ms = (
            (
                time.perf_counter()
                - checkout_started_at
            )
            * 1000
        )

        # ========================================================
        # 2. Build query
        # ========================================================

        statement = (
            select(
                Provider
            )
            .where(
                Provider.tenant_key
                == tenant_key,

                Provider.is_active
                == 1,
            )
        )

        # ========================================================
        # 3. Execute query
        # ========================================================

        query_started_at = (
            time.perf_counter()
        )

        provider = (
            self.session.scalar(
                statement
            )
        )

        query_ms = (
            (
                time.perf_counter()
                - query_started_at
            )
            * 1000
        )

        total_ms = (
            (
                time.perf_counter()
                - total_started_at
            )
            * 1000
        )

        logger.info(
            "provider_repository_timing "
            "checkout_ms=%.2f "
            "query_ms=%.2f "
            "total_ms=%.2f "
            "found=%s",
            checkout_ms,
            query_ms,
            total_ms,
            provider is not None,
        )

        return provider

    def get_provider_by_id(
        self,
        provider_id: int,
    ) -> Provider | None:
        """Active provider by primary key (P2-06: the tenant comes from a verified credential, not from a header)."""

        statement = (
            select(Provider)
            .where(
                Provider.id == provider_id,
                Provider.is_active == 1,
            )
        )

        return self.session.scalar(statement)

    def list_public_providers(
        self,
        *,
        org_type: str,
        sector_type: str | None = None,
        location: str | None = None,
    ) -> list[Provider]:

        statement = (
            select(Provider)
            .where(
                Provider.org_type
                == org_type,

                Provider.verification_status
                == "verified",
                *shown_to_patients(),

                Provider.is_active
                == 1,
            )
        )

        # optional filters: public / private sector, and a provider with an active branch in the location
        statement = apply_provider_filters(
            statement,
            sector_type=sector_type,
            location=location,
        )

        statement = statement.order_by(
            Provider.name
        )

        return list(
            self.session
            .scalars(statement)
            .all()
        )

    def get_public_provider_by_id(
        self,
        provider_id: int,
    ) -> Provider | None:

        statement = (
            select(Provider)
            .where(
                Provider.id
                == provider_id,

                Provider.org_type.in_(
                    (
                        "clinic",
                        "hospital",
                        "medical_center",
                        "diagnostic_lab",
                    )
                ),

                Provider.verification_status
                == "verified",
                *shown_to_patients(),

                Provider.is_active
                == 1,
            )
        )

        return self.session.scalar(
            statement
        )
    def list_branches(self, provider_id: int) -> list[Branch]:
        statement = (
            select(Branch)
            .where(
                Branch.provider_id == provider_id,
                Branch.is_active== 1,
            )
            .order_by(Branch.name_en)
        )
        return list(self.session.scalars(statement).all())

    def list_specialties(
        self,
        provider_id: int,
    ) -> list[Specialty]:

        total_started_at = (
            time.perf_counter()
        )

        # ========================================================
        # 1. Connection checkout
        # ========================================================

        checkout_started_at = (
            time.perf_counter()
        )

        self.session.connection()

        checkout_ms = (
            (
                time.perf_counter()
                - checkout_started_at
            )
            * 1000
        )

        # ========================================================
        # 2. Build query
        # ========================================================

        build_started_at = (
            time.perf_counter()
        )

        statement = (
            select(Specialty)
            .where(
                Specialty.provider_id
                == provider_id,

                Specialty.is_active
                == 1,
            )
            .order_by(
                Specialty.name_en
            )
        )

        build_ms = (
            (
                time.perf_counter()
                - build_started_at
            )
            * 1000
        )

        # ========================================================
        # 3. Execute query
        # ========================================================

        execute_started_at = (
            time.perf_counter()
        )

        scalar_result = (
            self.session.scalars(
                statement
            )
        )

        execute_ms = (
            (
                time.perf_counter()
                - execute_started_at
            )
            * 1000
        )

        # ========================================================
        # 4. Fetch / ORM materialization
        # ========================================================

        fetch_started_at = (
            time.perf_counter()
        )

        rows = list(
            scalar_result.all()
        )

        fetch_ms = (
            (
                time.perf_counter()
                - fetch_started_at
            )
            * 1000
        )

        total_ms = (
            (
                time.perf_counter()
                - total_started_at
            )
            * 1000
        )

        logger.info(
            "catalog_repository_specialties_timing "
            "checkout_ms=%.2f "
            "build_ms=%.2f "
            "execute_ms=%.2f "
            "fetch_ms=%.2f "
            "total_ms=%.2f "
            "row_count=%d",
            checkout_ms,
            build_ms,
            execute_ms,
            fetch_ms,
            total_ms,
            len(rows),
        )

        return rows

    def list_services(
    self,
    provider_id: int,
    service_type: str | None = None,
    doctor_id: int | None = None,
    specialty_id: int | None = None,
) -> list[Service]:

        statement = select(
            Service
        ).where(
            Service.provider_id == provider_id,
            Service.is_active == 1,
        )

        # ========================================================
        # FILTER BY SERVICE TYPE
        # ========================================================

        if service_type is not None:

            statement = statement.where(
                Service.service_type == service_type
            )

        # ========================================================
        # FILTER BY DOCTOR
        # ========================================================

        if (
            doctor_id is not None
            or specialty_id is not None
        ):

            statement = (
                statement
                .join(
                    DoctorService,
                    DoctorService.service_id
                    == Service.id,
                )
                .where(
                    DoctorService.provider_id
                    == provider_id,
                    DoctorService.is_active
                    == 1,
                )
            )

        if doctor_id is not None:

            statement = statement.where(
                DoctorService.doctor_id
                == doctor_id
            )

        if specialty_id is not None:

            statement = (
                statement
                .join(
                    Doctor,
                    Doctor.id
                    == DoctorService.doctor_id,
                )
                .where(
                    Doctor.provider_id
                    == provider_id,
                    Doctor.specialty_id
                    == specialty_id,
                    Doctor.is_active
                    == 1,
                )
            )

        # ========================================================
        # RESULT
        # ========================================================

        statement = (
            statement
            .distinct()
            .order_by(
                Service.name_en
            )
        )

        return list(
            self.session.scalars(
                statement
            ).all()
        )
    def list_doctors(
        self,
        provider_id: int,
        specialty_id: int | None = None,
        branch_id: int | None = None,
        service_id: int | None = None,
    ) -> list[dict]:

        statement = (
            select(
                *Doctor.__table__.columns,

                Specialty.name_ar.label(
                    "specialty_name_ar"
                ),

                Specialty.name_en.label(
                    "specialty_name_en"
                ),
            )
            .join(
                Specialty,
                (
                    Specialty.id
                    == Doctor.specialty_id
                )
                & (
                    Specialty.provider_id
                    == Doctor.provider_id
                ),
            )
            .where(
                Doctor.provider_id == provider_id,
                Doctor.is_active == 1,
            )
        )

        if specialty_id:
            statement = statement.where(
                Doctor.specialty_id
                == specialty_id
            )

        if branch_id:
            statement = statement.join(
                DoctorBranch,
                DoctorBranch.doctor_id
                == Doctor.id,
            ).where(
                DoctorBranch.provider_id
                == provider_id,
                DoctorBranch.branch_id
                == branch_id,
                DoctorBranch.is_active == 1,
            )

        if service_id:
            statement = statement.join(
                DoctorService,
                DoctorService.doctor_id
                == Doctor.id,
            ).where(
                DoctorService.provider_id
                == provider_id,
                DoctorService.service_id
                == service_id,
                DoctorService.is_active == 1,
            )

        statement = (
            statement
            .distinct()
            .order_by(
                Doctor.full_name_en
            )
        )

        rows = (
            self.session
            .execute(statement)
            .mappings()
            .all()
        )

        return [
            dict(row)
            for row in rows
        ]
    def list_available_slots(
        self,
        provider_id: int,
        slot_date: date,
        doctor_id: int | None = None,
        branch_id: int | None = None,
        limit: int = 100,
    ) -> list[DoctorAvailabilitySlot]:

        statement = (
            select(DoctorAvailabilitySlot)
            .join(
                Doctor,
                Doctor.id == DoctorAvailabilitySlot.doctor_id,
            )
            .join(
                Branch,
                Branch.id == DoctorAvailabilitySlot.branch_id,
            )
            .where(
                # Slot must belong to the current tenant/provider.
                DoctorAvailabilitySlot.provider_id == provider_id,

                # Never expose slots that belong to catalog records
                # from another provider.
                Doctor.provider_id == provider_id,
                Branch.provider_id == provider_id,

                # Historical doctors/branches may remain in the DB,
                # but their slots must not be publicly bookable.
                Doctor.is_active == 1,
                Branch.is_active == 1,

                DoctorAvailabilitySlot.slot_date == slot_date,
                DoctorAvailabilitySlot.status == "available",
            )
        )

        if doctor_id:
            statement = statement.where(
                DoctorAvailabilitySlot.doctor_id == doctor_id,
            )

        if branch_id:
            statement = statement.where(
                DoctorAvailabilitySlot.branch_id == branch_id,
            )

        statement = statement.order_by(
            DoctorAvailabilitySlot.start_time,
            DoctorAvailabilitySlot.doctor_id,
        ).limit(limit)

        return list(
            self.session.scalars(statement).all()
        )

    def search_public_services(
        self,
        query: str | None = None,
        limit: int = 20,
        sector_type: str | None = None,
        location: str | None = None,
        provider_id: int | str | None = None,
    ) -> list[dict]:
        """
        Search verified public services across providers.

        Stage 3D: provider_id keeps every row inside that one provider. The
        condition is part of the WHERE clause, so it is applied before
        ORDER BY and the limit (other providers' services can never fill the
        limit first). Every eligibility rule still applies: an inactive,
        unverified or unknown provider returns nothing. With provider_id the
        query may be left out: the provider's own services are listed.
        """

        provider_scope: int | None = None

        if provider_id is not None:
            try:
                provider_scope = int(str(provider_id).strip())
                if provider_scope <= 0:
                    raise ValueError("not an id")
            except (TypeError, ValueError, AttributeError) as exc:
                raise ValueError(
                    "provider_id must be a positive whole number."
                ) from exc

        term = (query or "").strip()

        if term and not 2 <= len(term) <= 100:
            raise ValueError("Invalid search query.")

        if not term and provider_scope is None:
            raise ValueError("Invalid search query.")

        if not 1 <= limit <= 50:
            raise ValueError("Invalid result limit.")

        statement = (
            select(
                Provider.id.label("provider_id"),
                Provider.name.label("provider_name"),
                Provider.org_type.label("org_type"),
                Service.id.label("service_id"),
                Service.name_ar.label("service_name_ar"),
                Service.name_en.label("service_name_en"),
                Service.service_type.label("service_type"),
            )
            .join(
                Provider,
                Provider.id == Service.provider_id,
            )
            .where(
                Provider.org_type.in_([
                    "clinic",
                    "hospital",
                    "medical_center",
                    "diagnostic_lab",
                ]),
                Provider.is_active == 1,
                Provider.verification_status == "verified",
                *shown_to_patients(),
                Service.is_active == 1,
            )
        )

        if term:
            statement = statement.where(
                contains_clause(term, Service.name_ar, Service.name_en, Service.code),
            )

        # Stage 3D: in the WHERE clause, before ORDER BY and TOP
        if provider_scope is not None:
            statement = statement.where(
                Provider.id == provider_scope,
            )

        statement = apply_provider_filters(
            statement,
            sector_type=sector_type,
            location=location,
        )

        statement = (
            statement
            .order_by(
                Provider.name,
                Service.name_en,
            )
            .limit(limit)
        )

        return [
            dict(row)
            for row in (
                self.session.execute(statement)
                .mappings()
                .all()
            )
        ]

    def search_public_doctor_services(
        self,
        *,
        specialty: str | None = None,
        doctor_name: str | None = None,
        service_query: str | None = None,
        limit: int = 50,
        sector_type: str | None = None,
        location: str | None = None,
        provider_id: int | str | None = None,
    ) -> list[dict]:
        """
        Search verified public doctors across providers.

        Returns doctor-service-branch combinations,
        not confirmed appointment availability.

        Stage 3A: provider_id keeps every row inside that one provider. The
        condition is part of the WHERE clause, so it is applied before
        DISTINCT, ORDER BY and the limit (other providers' rows can never
        fill the limit first). All eligibility conditions still apply: an
        inactive, unverified or non-doctor provider returns nothing.
        """

        filters = {
            "specialty": specialty,
            "doctor_name": doctor_name,
            "service_query": service_query,
        }

        filters = {
            key: value.strip()
            for key, value in filters.items()
            if value is not None and value.strip()
        }

        provider_scope: int | None = None

        if provider_id is not None:
            try:
                provider_scope = int(str(provider_id).strip())
                if provider_scope <= 0:
                    raise ValueError("not an id")
            except (TypeError, ValueError, AttributeError) as exc:
                raise ValueError(
                    "provider_id must be a positive whole number."
                ) from exc

        if not filters and provider_scope is None:
            raise ValueError(
                "At least one doctor search filter is required."
            )

        if any(len(value) > 100 for value in filters.values()):
            raise ValueError(
                "Search filters must not exceed 100 characters."
            )

        if not 1 <= limit <= 50:
            raise ValueError("Invalid result limit.")

        statement = (
            select(
                Provider.id.label("provider_id"),
                Provider.name.label("provider_name"),
                Provider.name_ar.label("provider_name_ar"),
                Provider.sector_type.label("sector_type"),

                Doctor.id.label("doctor_id"),
                Doctor.full_name_ar.label("doctor_name_ar"),
                Doctor.full_name_en.label("doctor_name_en"),

                Specialty.id.label("specialty_id"),
                Specialty.name_ar.label("specialty_name_ar"),
                Specialty.name_en.label("specialty_name_en"),

                Branch.id.label("branch_id"),
                Branch.name_en.label("branch_name_en"),
                Branch.name_ar.label("branch_name_ar"),
                Branch.governorate.label("branch_governorate"),

                Service.id.label("service_id"),
                Service.name_ar.label("service_name_ar"),
                Service.name_en.label("service_name_en"),

                Service.service_type.label("service_type"),
                Service.duration_minutes.label("duration_minutes"),
            )
            .select_from(Doctor)

            .join(
                Provider,
                Provider.id == Doctor.provider_id,
            )

            .join(
                Specialty,
                (
                    (Specialty.id == Doctor.specialty_id)
                    & (Specialty.provider_id == Doctor.provider_id)
                ),
            )

            .join(
                DoctorBranch,
                (
                    (DoctorBranch.doctor_id == Doctor.id)
                    & (DoctorBranch.provider_id == Doctor.provider_id)
                ),
            )

            .join(
                Branch,
                (
                    (Branch.id == DoctorBranch.branch_id)
                    & (Branch.provider_id == Doctor.provider_id)
                ),
            )

            .join(
                DoctorService,
                (
                    (DoctorService.doctor_id == Doctor.id)
                    & (DoctorService.provider_id == Doctor.provider_id)
                ),
            )

            .join(
                Service,
                (
                    (Service.id == DoctorService.service_id)
                    & (Service.provider_id == Doctor.provider_id)
                ),
            )

            .where(
                Provider.org_type.in_(("clinic", "hospital", "medical_center")),
                Provider.is_active == 1,
                Provider.verification_status == "verified",
                *shown_to_patients(),

                Doctor.is_active == 1,
                Doctor.verification_status == "verified",
                Doctor.accepting_new_patients == 1,

                Specialty.is_active == 1,
                DoctorBranch.is_active == 1,
                Branch.is_active == 1,
                DoctorService.is_active == 1,
                Service.is_active == 1,
            )
        )

        # ONE statement for every search. A condition that is not asked for is switched off by a parameter (0 = "not asked for") instead of being left out:
        # each combination of conditions used to be a statement of its own (60 of them, 7 prepared at start), and SQL Server prepares a join of seven tables
        # for each one the first time it sees it, or again after its memory was taken: seconds, while a patient waits.
        # Names match with the spelling variants of a location ("الباطنه" for "الباطنة"); every wildcard is escaped, so nothing widens beyond the name.
        # The branch the doctor works in must itself be in the location. One provider only: inside SQL, before DISTINCT, ORDER BY and TOP.
        sector = normalize_sector(sector_type)
        place = normalize_location(location)

        def when(asked: bool, condition):
            return or_(literal(1 if asked else 0, Integer) == 0, condition)

        statement = (
            statement
            .where(
                when("specialty" in filters, name_like_clause(filters.get("specialty", ""), Specialty.name_ar, Specialty.name_en)),
                when("doctor_name" in filters, name_like_clause(filters.get("doctor_name", ""), Doctor.full_name_ar, Doctor.full_name_en)),
                when("service_query" in filters, contains_clause(filters.get("service_query", ""), Service.name_ar, Service.name_en, Service.code)),
                when(sector is not None, Provider.sector_type == search_text(sector or "")),
                when(place is not None, branch_location_clause(place or "")),
                when(provider_scope is not None, Provider.id == literal(provider_scope or 0, Integer)),
            )
            .distinct()
            .order_by(
                Provider.name,
                Doctor.full_name_en,
                Branch.name_en,
                Service.name_en,
            )
            .limit(PUBLIC_DOCTOR_ROWS)               # the number of rows is part of the statement too: always the same, cut below
        )

        rows = (
            self.session.execute(statement)
            .mappings()
            .all()
        )

        return [dict(row) for row in rows[:limit]]


    def list_public_doctor_available_slots(
        self,
        *,
        provider_id: int,
        doctor_id: int,
        branch_id: int,
        service_id: int,
        slot_date: date,
        now_local: datetime,
        start_from: dt_time | None = None,
        start_until: dt_time | None = None,
        limit: int = 20,
        consultation_mode: str | None = None,
    ) -> list[DoctorAvailabilitySlot]:
        """
        Public read-only doctor availability.

        GA-1: consultation_mode 'in_person' keeps only in-person slots (a slot with no mode IS in person, as in RB-4) and
        'online' only online slots; None keeps every mode (each slot's mode is in the public answer).

        All records must belong to the same
        verified, active healthcare provider.

        now_local must use the provider's timezone.
        """

        if not 1 <= limit <= 50:
            raise ValueError("Invalid result limit.")

        if consultation_mode not in (None, "in_person", "online"):
            raise ValueError("Invalid consultation mode.")

        if (
            now_local.tzinfo is None
            or now_local.utcoffset() is None
        ):
            raise ValueError(
                "now_local must be timezone-aware."
            )

        if slot_date < now_local.date():
            raise ValueError(
                "Cannot search past availability."
            )

        if (
            start_from is not None
            and start_until is not None
            and start_from >= start_until
        ):
            raise ValueError(
                "Invalid time window."
            )

        # Confirm that the doctor is assigned
        # to this specific branch.
        doctor_branch_exists = (
            select(DoctorBranch.id)
            .where(
                DoctorBranch.provider_id
                == DoctorAvailabilitySlot.provider_id,

                DoctorBranch.doctor_id
                == DoctorAvailabilitySlot.doctor_id,

                DoctorBranch.branch_id
                == DoctorAvailabilitySlot.branch_id,

                DoctorBranch.is_active == 1,
            )
            .exists()
        )

        # Confirm that the doctor offers
        # the selected service.
        doctor_service_exists = (
            select(DoctorService.id)
            .where(
                DoctorService.provider_id
                == DoctorAvailabilitySlot.provider_id,

                DoctorService.doctor_id
                == DoctorAvailabilitySlot.doctor_id,

                DoctorService.service_id == service_id,

                DoctorService.is_active == 1,
            )
            .exists()
        )

        statement = (
            select(DoctorAvailabilitySlot)

            .join(
                Provider,
                Provider.id
                == DoctorAvailabilitySlot.provider_id,
            )

            .join(
                Doctor,
                (
                    Doctor.id
                    == DoctorAvailabilitySlot.doctor_id
                )
                & (
                    Doctor.provider_id
                    == DoctorAvailabilitySlot.provider_id
                ),
            )

            .join(
                Branch,
                (
                    Branch.id
                    == DoctorAvailabilitySlot.branch_id
                )
                & (
                    Branch.provider_id
                    == DoctorAvailabilitySlot.provider_id
                ),
            )

            .join(
                Specialty,
                (
                    Specialty.id == Doctor.specialty_id
                )
                & (
                    Specialty.provider_id
                    == Doctor.provider_id
                ),
            )

            .join(
                Service,
                (
                    Service.id == service_id
                )
                & (
                    Service.provider_id
                    == DoctorAvailabilitySlot.provider_id
                ),
            )

            .where(
                DoctorAvailabilitySlot.provider_id
                == provider_id,

                DoctorAvailabilitySlot.doctor_id
                == doctor_id,

                DoctorAvailabilitySlot.branch_id
                == branch_id,

                DoctorAvailabilitySlot.slot_date
                == slot_date,

                DoctorAvailabilitySlot.status
                == "available",

                Provider.org_type.in_(
                    ("clinic", "hospital", "medical_center")
                ),

                Provider.is_active == 1,
                Provider.verification_status
                == "verified",
                *shown_to_patients(),

                Doctor.is_active == 1,
                Doctor.verification_status
                == "verified",
                Doctor.accepting_new_patients == 1,

                Branch.is_active == 1,
                Specialty.is_active == 1,
                Service.is_active == 1,

                doctor_branch_exists,
                doctor_service_exists,
            )
        )

        if start_from is not None:
            statement = statement.where(
                DoctorAvailabilitySlot.start_time
                >= start_from
            )

        if start_until is not None:
            statement = statement.where(
                DoctorAvailabilitySlot.start_time
                < start_until
            )

        # GA-1: the visit mode the patient asked for (a slot with no mode is in person, the same rule as RB-4)
        if consultation_mode == "in_person":
            statement = statement.where(
                or_(
                    DoctorAvailabilitySlot.consultation_mode.is_(None),
                    DoctorAvailabilitySlot.consultation_mode == "in_person",
                )
            )
        elif consultation_mode == "online":
            statement = statement.where(DoctorAvailabilitySlot.consultation_mode == "online")

        # Never show a slot whose start time
        # has already passed today.
        if slot_date == now_local.date():
            statement = statement.where(
                DoctorAvailabilitySlot.start_time
                > now_local.time().replace(
                    tzinfo=None
                )
            )

        # RB-4: offer only slots the booking would accept for this service: it must fit the slot, and only a consultation can
        # be online (the same rule as booking, app.services.booking_eligibility). The slots of one doctor at one branch on one
        # day are few, so they are read first and the rule (then the limit) is applied here.
        statement = (
            statement
            .order_by(
                DoctorAvailabilitySlot.start_time,
                DoctorAvailabilitySlot.id,
            )
        )
        slots = list(self.session.scalars(statement).all())
        if not slots:
            return []
        terms = self.session.execute(
            select(Service.duration_minutes, Service.service_type)
            .select_from(DoctorService)
            .join(Service, (Service.id == DoctorService.service_id) & (Service.provider_id == DoctorService.provider_id))
            .where(DoctorService.provider_id == provider_id, DoctorService.doctor_id == doctor_id,
                   DoctorService.service_id == service_id, DoctorService.is_active == 1)
        ).first()
        if terms is None:
            return []          # the query above already requires an active doctor-service link: nothing to offer
        minutes = terms.duration_minutes
        return [
            slot for slot in slots
            if ineligibility(service_type=terms.service_type, service_minutes=minutes, slot_start=slot.start_time,
                             slot_end=slot.end_time, slot_mode=slot.consultation_mode) is None
        ][:limit]
