from typing import Literal

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    status,
)
from datetime import date, time as dt_time

from app.core.ids import EntityId, EntityIdPath
from app.schemas.public_catalog import (
    PublicDoctorAvailableSlotOut,
    PublicLabAvailableSlotOut,
)

from app.api.dependencies import (
    CatalogServiceDependency,
)
from app.schemas.public_catalog import (
    PublicBranchOut,
    PublicProviderOut,
    PublicServiceSearchOut,
    PublicDoctorSearchOut,
)


router = APIRouter(
    prefix="/public",
    tags=["public-catalog"],
)


def _discovery_filters(
    sector_type: str | None,
    location: str | None,
) -> dict[str, str]:
    """Validated optional filters (sector_type public/private, location 2-100 characters); a bad value is a 422."""

    from app.repositories.public_filters import optional_filters

    try:
        return optional_filters(
            sector_type,
            location,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc


@router.get(
    "/providers",
    response_model=(
        list[PublicProviderOut]
    ),
)
def list_public_providers(
    service: CatalogServiceDependency,
    org_type: Literal[
        "clinic",
        "hospital",
        "medical_center",
        "diagnostic_lab",
    ] = Query(...),
    sector_type: Literal["public", "private"] | None = Query(
        default=None,
    ),
    location: str | None = Query(
        default=None,
        max_length=100,
    ),
) -> list[PublicProviderOut]:

    filters = _discovery_filters(
        sector_type,
        location,
    )

    providers = (
        service.get_public_providers(
            org_type=org_type,
            **filters,
        )
    )

    return [
        PublicProviderOut
        .model_validate(provider)
        for provider in providers
    ]


@router.get(
    "/providers/{provider_id}/branches",
    response_model=(
        list[PublicBranchOut]
    ),
)
def list_public_provider_branches(
    provider_id: EntityIdPath,
    service: CatalogServiceDependency,
) -> list[PublicBranchOut]:

    branches = (
        service
        .get_public_provider_branches(
            provider_id
        )
    )

    if branches is None:
        raise HTTPException(
            status_code=(
                status.HTTP_404_NOT_FOUND
            ),
            detail={
                "code":
                    "PUBLIC_PROVIDER_NOT_FOUND",

                "message":
                    (
                        "The selected healthcare "
                        "provider is unavailable."
                    ),
            },
        )

    return [
        PublicBranchOut
        .model_validate(branch)
        for branch in branches
    ]


@router.get(
    "/services/search",
    response_model=list[PublicServiceSearchOut],
)
def search_public_services(
    service: CatalogServiceDependency,
    query: str | None = Query(default=None, max_length=100),
    limit: int = Query(20, ge=1, le=50),
    sector_type: Literal["public", "private"] | None = Query(
        default=None,
    ),
    location: str | None = Query(
        default=None,
        max_length=100,
    ),
    provider_id: EntityId | None = Query(
        default=None,
    ),
) -> list[PublicServiceSearchOut]:
    """
    Search verified public services across providers.

    Stage 3D: provider_id (optional, a EntityId; anything else is a 422 from
    FastAPI) keeps the search inside ONE provider, applied in SQL before
    ORDER BY and the limit. With provider_id the query may be left out (the
    provider's services are listed). A provider that does not exist, is
    inactive or is not verified returns an empty list, never another
    provider's services. Without provider_id a query is required, as before.
    """

    term = (query or "").strip()

    if (term or provider_id is None) and not 2 <= len(term) <= 100:
        raise HTTPException(
            status_code=422,
            detail=(
                "Search query must contain "
                "2 to 100 characters."
            ),
        )

    results = service.search_public_services(
        query=term or None,
        limit=limit,
        **_discovery_filters(
            sector_type,
            location,
        ),
        # Stage 3D: passed on only when set, so a search without it is the call it was before
        **(
            {"provider_id": provider_id}
            if provider_id is not None
            else {}
        ),
    )

    return [
        PublicServiceSearchOut.model_validate(item)
        for item in results
    ]


@router.get(
    "/doctors/search",
    response_model=list[PublicDoctorSearchOut],
)
def search_public_doctors(
    service: CatalogServiceDependency,
    specialty: str | None = Query(
        default=None,
        max_length=100,
    ),
    doctor_name: str | None = Query(
        default=None,
        max_length=100,
    ),
    service_query: str | None = Query(
        default=None,
        max_length=100,
    ),
    limit: int = Query(
        default=20,
        ge=1,
        le=50,
    ),
    sector_type: Literal["public", "private"] | None = Query(
        default=None,
    ),
    location: str | None = Query(
        default=None,
        max_length=100,
    ),
    provider_id: EntityId | None = Query(
        default=None,
    ),
) -> list[PublicDoctorSearchOut]:
    """
    Search verified doctors across participating
    hospitals and clinics.

    The endpoint returns catalog matches only.
    Real availability is checked separately.

    Stage 3A: provider_id (optional, a EntityId; anything else is a 422 from
    FastAPI) keeps the search inside ONE provider. It is applied in SQL
    before ORDER BY and the limit, so other providers' rows can never push
    the chosen provider out of the result. It is also a search filter on
    its own ("the doctors of this provider"). A provider that does not
    exist, is inactive, is not verified or is not a clinic, hospital or
    medical center returns an empty list, never another provider's rows.
    """

    filters = {
        "specialty": specialty,
        "doctor_name": doctor_name,
        "service_query": service_query,
    }

    normalized = {
        key: value.strip()
        for key, value in filters.items()
        if value is not None and value.strip()
    }

    if not normalized and provider_id is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "At least one search filter "
                "is required."
            ),
        )

    results = service.search_public_doctor_services(
        specialty=normalized.get("specialty"),
        doctor_name=normalized.get("doctor_name"),
        service_query=normalized.get("service_query"),
        limit=limit,
        **_discovery_filters(
            sector_type,
            location,
        ),
        # Stage 3A: passed on only when set, so a search without it is
        # exactly the call it was before.
        **(
            {"provider_id": provider_id}
            if provider_id is not None
            else {}
        ),
    )

    return [
        PublicDoctorSearchOut.model_validate(row)
        for row in results
    ]


@router.get(
    "/doctors/slots",
    response_model=list[PublicDoctorAvailableSlotOut],
)
def search_public_doctor_slots(
    service: CatalogServiceDependency,
    provider_id: EntityId,
    doctor_id: EntityId,
    branch_id: EntityId,
    service_id: EntityId,
    slot_date: date,
    start_from: dt_time | None = Query(None),
    start_until: dt_time | None = Query(None),
    limit: int = Query(20, ge=1, le=50),
    # GA-1: in_person / online keeps only that visit mode (a slot with no mode is in person); omitted = every mode
    consultation_mode: Literal["in_person", "online"] | None = Query(None),
) -> list[PublicDoctorAvailableSlotOut]:

    try:
        slots = (
            service.get_public_doctor_available_slots(
                provider_id=provider_id,
                doctor_id=doctor_id,
                branch_id=branch_id,
                service_id=service_id,
                slot_date=slot_date,
                start_from=start_from,
                start_until=start_until,
                limit=limit,
                consultation_mode=consultation_mode,
            )
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    if slots is None:
        raise HTTPException(
            status_code=404,
            detail="Public provider not found.",
        )

    return [
        PublicDoctorAvailableSlotOut.model_validate(
            slot
        )
        for slot in slots
    ]


@router.get(
    "/labs/slots",
    response_model=list[PublicLabAvailableSlotOut],
)
def search_public_lab_slots(
    service: CatalogServiceDependency,
    provider_id: EntityId,
    branch_id: EntityId,
    slot_date: date,
    limit: int = Query(20, ge=1, le=50),
) -> list[PublicLabAvailableSlotOut]:
    """
    Stage 3F-lab: the times with a free place at ONE branch of a verified public laboratory on one day (read-only, anonymous, no
    tenant header). Ids and times only; nothing is reserved. 404 when the provider is not a public laboratory.
    """
    try:
        slots = service.get_public_lab_available_slots(
            provider_id=provider_id,
            branch_id=branch_id,
            slot_date=slot_date,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if slots is None:
        raise HTTPException(status_code=404, detail="Public laboratory not found.")
    return [PublicLabAvailableSlotOut.model_validate(slot) for slot in slots]
