
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from typing import Literal
from uuid import UUID

from medmind.entity_ids import EntityId
from medmind.engine.discovery.session.context import (
    GlobalDiscoveryContext,
)


class BookingHandoffNotReady(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class GlobalBookingCandidate:
    """
    Immutable booking candidate from session state.

    This is NOT an authorized booking request.
    """
    session_id: str
    revision: int
    option_id: UUID

    provider_id: EntityId
    branch_id: EntityId
    doctor_id: EntityId

    slot_id: EntityId
    slot_date: date
    slot_time: time

    offered_service_ids: tuple[EntityId, ...]

    visit_purpose: Literal[
        "regular_consultation",
        "specific_service",
    ]


def prepare_global_booking_candidate(
    *,
    context: GlobalDiscoveryContext,
) -> GlobalBookingCandidate:
    """
    Prepare a booking candidate from a previously
    selected option in the current session.

    Does NOT:
    - verify patient identity
    - authorize provider access
    - verify the final service
    - reserve a slot
    - create an appointment
    """

    criteria = context.criteria

    if criteria.booking_type != "doctor":
        raise BookingHandoffNotReady(
            "Only doctor bookings are supported."
        )

    if criteria.consultation_mode not in ("in_person", "online"):
        raise BookingHandoffNotReady(
            "The visit mode is required."
        )

    if context.selected_option_id is None:
        raise BookingHandoffNotReady(
            "No booking option selected."
        )

    if context.visit_purpose is None:
        raise BookingHandoffNotReady(
            "Visit purpose is required."
        )

    matches = [
        option
        for option in context.offered_options
        if option.option_id == context.selected_option_id
    ]

    if len(matches) != 1:
        raise BookingHandoffNotReady(
            "Selected option is not valid."
        )

    option = matches[0]

    if (
        option.booking_type != "doctor"
        or option.doctor_id is None
        or option.consultation_mode != criteria.consultation_mode
    ):
        raise BookingHandoffNotReady(
            "Invalid doctor booking option."
        )

    if (
        criteria.target_date is None
        or option.slot_date != criteria.target_date
    ):
        raise BookingHandoffNotReady(
            "Selected slot date is stale."
        )

    if (
        criteria.not_before is not None
        and option.slot_time < criteria.not_before
    ):
        raise BookingHandoffNotReady(
            "Selected slot violates the time limit."
        )

    constraint = criteria.time_constraint

    if constraint is not None:
        if constraint.ambiguous or not any(
            window.matches(option.slot_time)
            for window in constraint.alternatives
        ):
            raise BookingHandoffNotReady(
                "Selected slot does not match the request."
            )

    return GlobalBookingCandidate(
        session_id=context.session_id,
        revision=context.revision,
        option_id=option.option_id,
        provider_id=option.provider_id,
        branch_id=option.branch_id,
        doctor_id=option.doctor_id,
        slot_id=option.slot_id,
        slot_date=option.slot_date,
        slot_time=option.slot_time,
        offered_service_ids=option.service_ids,
        visit_purpose=context.visit_purpose,
    )
