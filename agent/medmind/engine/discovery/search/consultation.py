
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping
from medmind.entity_ids import EntityId, entity_id

from medmind.engine.discovery.handoff.booking import (
    BookingHandoffNotReady,
    GlobalBookingCandidate,
)
from datetime import datetime

from medmind.engine.discovery.session.context import (
    GlobalDiscoveryContext,
)

from medmind.engine.discovery.handoff.booking import (
    prepare_global_booking_candidate,
)


class ConsultationServiceNotFound(
    BookingHandoffNotReady
):
    pass


class AmbiguousConsultationService(
    BookingHandoffNotReady
):
    pass


@dataclass(frozen=True, slots=True)
class ResolvedConsultationService:
    service_id: EntityId
    duration_minutes: int


def resolve_consultation_service(
    *,
    candidate: GlobalBookingCandidate,
    catalog_rows: Iterable[Mapping[str, Any]],
) -> ResolvedConsultationService:
    """
    Match an offered consultation service to
    the selected doctor, branch and provider.

    catalog_rows must come from trusted backend
    public doctor-service discovery.

    This does NOT authorize booking or verify
    live slot duration or branch eligibility.
    """

    if candidate.visit_purpose != "regular_consultation":
        raise BookingHandoffNotReady(
            "Regular consultation was not selected."
        )

    matches: dict[str, int] = {}

    for row in catalog_rows:
        try:
            provider_id = entity_id(row["provider_id"])
            doctor_id = entity_id(row["doctor_id"])
            branch_id = entity_id(row["branch_id"])
            service_id = entity_id(row["service_id"])

            service_type = row["service_type"]
            duration = row["duration_minutes"]

        except (KeyError, ValueError, TypeError):
            continue

        if (
            provider_id != candidate.provider_id
            or doctor_id != candidate.doctor_id
            or branch_id != candidate.branch_id
        ):
            continue

        if service_id not in candidate.offered_service_ids:
            continue

        if (
            not isinstance(service_type, str)
            or service_type.strip().lower()
            != "consultation"
        ):
            continue

        if (
            not isinstance(duration, int)
            or isinstance(duration, bool)
            or duration <= 0
        ):
            continue

        if (
            service_id in matches
            and matches[service_id] != duration
        ):
            raise BookingHandoffNotReady(
                "Inconsistent service metadata."
            )

        matches[service_id] = duration

    if not matches:
        raise ConsultationServiceNotFound(
            "No matching consultation service."
        )

    if len(matches) > 1:
        raise AmbiguousConsultationService(
            "Multiple consultation services available."
        )

    service_id, duration = next(
        iter(matches.items())
    )

    return ResolvedConsultationService(
        service_id=service_id,
        duration_minutes=duration,
    )


def resolve_selected_consultation(
    *,
    context: GlobalDiscoveryContext,
) -> ResolvedConsultationService:
    """
    Resolve consultation from the selected
    session option and its saved metadata.

    This is provisional eligibility only.
    Backend must revalidate before booking.
    """

    candidate = prepare_global_booking_candidate(
        context=context,
    )

    option = next(
        (
            item
            for item in context.offered_options
            if item.option_id == candidate.option_id
        ),
        None,
    )

    if option is None:
        raise BookingHandoffNotReady(
            "Selected option is missing."
        )

    if len(option.service_ids) != 1:
        raise AmbiguousConsultationService(
            "Service selection requires clarification."
        )

    if (
        option.service_type is None
        or option.service_duration_minutes is None
        or option.slot_end_time is None
    ):
        raise BookingHandoffNotReady(
            "Service or slot metadata is missing."
        )

    result = resolve_consultation_service(
        candidate=candidate,
        catalog_rows=[{
            "provider_id": option.provider_id,
            "doctor_id": option.doctor_id,
            "branch_id": option.branch_id,
            "service_id": option.service_ids[0],
            "service_type": option.service_type,
            "duration_minutes":
                option.service_duration_minutes,
        }],
    )

    slot_start = datetime.combine(
        option.slot_date,
        option.slot_time,
    )

    slot_end = datetime.combine(
        option.slot_date,
        option.slot_end_time,
    )

    slot_duration = (
        slot_end - slot_start
    ).total_seconds() / 60

    if (
        slot_duration <= 0
        or result.duration_minutes > slot_duration
    ):
        raise BookingHandoffNotReady(
            "Selected slot is too short for the service."
        )

    return result
