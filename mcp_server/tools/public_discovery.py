from __future__ import annotations

from typing import Literal
from datetime import date as dt_date, time as dt_time
from mcp_server.ids import EntityId, parse_entity_id
from mcp_server.backend_client import backend_client
from mcp_server.discovery_filters import public_filters


PublicProviderType = Literal[
    "clinic",
    "hospital",
    "medical_center",
    "diagnostic_lab",
]


async def list_global_providers(
    *,
    org_type: PublicProviderType,
    limit: int = 20,
    sector_type: str | None = None,
    location: str | None = None,
) -> list[dict]:
    """
    Fetch public healthcare providers for global discovery.

    Uses the Backend as the source of truth.
    Does not access patient or booking information.
    """

    if not 1 <= limit <= 50:
        raise ValueError(
            "limit must be between 1 and 50."
        )

    providers = await backend_client.list_public_providers(
        org_type=org_type,
        **public_filters(sector_type, location),
    )

    # Return only public fields.
    allowed_fields = {
        "id",
        "name",
        "name_ar",
        "slug",
        "org_type",
        "default_language",
        "sector_type",
    }

    return [
        {
            key: value
            for key, value in provider.items()
            if key in allowed_fields
        }
        for provider in providers[:limit]
    ]

async def list_global_provider_branches(
    *,
    provider_id: EntityId | str,
) -> list[dict]:
    """
    Stage 3E: the active branches of one verified public provider (read-only public catalog data: ids, names, governorate).
    A branch of any other provider is a broken contract: nothing is returned, the call fails.
    """
    expected = parse_entity_id(provider_id, "provider_id")
    branches = await backend_client.list_public_provider_branches(provider_id=expected)
    if any(str(branch.get("provider_id")) != str(expected) for branch in branches):
        raise RuntimeError(
            "Provider branch list returned another provider's branches."
        )
    return [
        {
            "branch_id": branch.get("id"),
            "provider_id": branch.get("provider_id"),
            "name_ar": branch.get("name_ar"),
            "name_en": branch.get("name_en"),
            "governorate": branch.get("governorate"),
        }
        for branch in branches
    ]


async def search_global_lab_slots(
    *,
    provider_id: EntityId | str,
    branch_id: EntityId | str,
    slot_date: dt_date,
    limit: int = 20,
) -> list[dict]:
    """
    Stage 3F-lab: public read-only laboratory availability for ONE branch of ONE verified laboratory on one day (ids and times
    only). A time of another provider, branch or day is a broken contract: nothing is returned, the call fails. Reserves nothing.
    """
    if not 1 <= limit <= 50:
        raise ValueError("Invalid slot search limit.")
    expected_provider = parse_entity_id(provider_id, "provider_id")
    expected_branch = parse_entity_id(branch_id, "branch_id")
    results = await backend_client.search_public_lab_slots(provider_id=expected_provider, branch_id=expected_branch,
                                                           slot_date=slot_date, limit=limit)
    for record in results:
        if (str(record.get("provider_id")), str(record.get("branch_id")),
                str(record.get("slot_date", ""))[:10]) != (str(expected_provider), str(expected_branch), slot_date.isoformat()):
            raise RuntimeError("Laboratory availability returned a time of another provider, branch or day.")
    allowed_fields = {"id", "provider_id", "branch_id", "slot_date", "start_time", "end_time"}
    return [{key: value for key, value in record.items() if key in allowed_fields} for record in results]


async def search_global_services(
    *,
    query: str | None = None,
    limit: int = 20,
    sector_type: str | None = None,
    location: str | None = None,
    provider_id: EntityId | str | None = None,
) -> list[dict]:
    """
    Search verified public services across providers.

    Stage 3D: with provider_id the search stays inside that provider (the
    backend applies it in SQL, before the limit; the query may then be left
    out). A record of any other provider is a broken contract: nothing is
    returned, the call fails.
    """

    results = await backend_client.search_public_services(
        query=query,
        limit=limit,
        **public_filters(sector_type, location),
        **(
            {"provider_id": provider_id}
            if provider_id is not None
            else {}
        ),
    )

    if provider_id is not None:
        expected = str(parse_entity_id(provider_id, "provider_id"))
        if any(
            str(record.get("provider_id")) != expected
            for record in results
        ):
            raise RuntimeError(
                "Provider-scoped service search returned "
                "another provider's records."
            )

    return results


async def search_global_doctors(
    *,
    specialty: str | None = None,
    doctor_name: str | None = None,
    service_query: str | None = None,
    limit: int = 20,
    sector_type: str | None = None,
    location: str | None = None,
    provider_id: EntityId | str | None = None,
) -> list[dict]:
    """
    Search verified doctors across public providers.

    Returns real doctor-service-branch catalog records.
    Does not confirm appointment availability.

    Stage 3A: with provider_id the search stays inside that provider (the
    backend applies it in SQL, before the limit). A record of any other
    provider is a broken contract: nothing is returned, the call fails.
    """

    results = await backend_client.search_public_doctors(
        specialty=specialty,
        doctor_name=doctor_name,
        service_query=service_query,
        limit=limit,
        **public_filters(sector_type, location),
        **(
            {"provider_id": provider_id}
            if provider_id is not None
            else {}
        ),
    )

    if provider_id is not None:
        expected = str(parse_entity_id(provider_id, "provider_id"))
        if any(
            str(record.get("provider_id")) != expected
            for record in results
        ):
            raise RuntimeError(
                "Provider-scoped doctor search returned "
                "another provider's records."
            )

    allowed_fields = {
        "provider_id",
        "provider_name",
        "provider_name_ar",
        "sector_type",
        "branch_governorate",
        "doctor_id",
        "doctor_name_ar",
        "doctor_name_en",
        "specialty_id",
        "specialty_name_ar",
        "specialty_name_en",
        "branch_id",
        "branch_name_en",
        "branch_name_ar",
        "service_id",
        "service_name_ar",
        "service_name_en",
        "service_type",
        "duration_minutes",
    }

    return [
        {
            key: value
            for key, value in record.items()
            if key in allowed_fields
        }
        for record in results
    ]    

async def search_global_doctor_slots(
    *,
    provider_id: EntityId,
    doctor_id: EntityId,
    branch_id: EntityId,
    service_id: EntityId,
    slot_date: dt_date,
    start_from: dt_time | None = None,
    start_until: dt_time | None = None,
    limit: int = 20,
    consultation_mode: str | None = None,
) -> list[dict]:
    """
    Public read-only availability search.

    Returns database-backed slot snapshots, each with its visit mode.
    Does not create or reserve appointments.
    GA-1: consultation_mode in_person / online keeps only that visit mode.
    """

    if not 1 <= limit <= 50:
        raise ValueError("Invalid slot search limit.")

    if consultation_mode not in (None, "in_person", "online"):
        raise ValueError("Invalid consultation mode.")

    results = await backend_client.search_public_doctor_slots(
        provider_id=provider_id,
        doctor_id=doctor_id,
        branch_id=branch_id,
        service_id=service_id,
        slot_date=slot_date,
        start_from=start_from,
        start_until=start_until,
        limit=limit,
        **({"consultation_mode": consultation_mode} if consultation_mode is not None else {}),
    )

    allowed_fields = {
        "id",
        "provider_id",
        "doctor_id",
        "branch_id",
        "slot_date",
        "start_time",
        "end_time",
        "consultation_mode",
    }

    return [
        {
            key: value
            for key, value in record.items()
            if key in allowed_fields
        }
        for record in results
    ]
