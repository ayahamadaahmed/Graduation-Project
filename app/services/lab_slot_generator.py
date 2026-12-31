from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any


@dataclass(frozen=True)
class LabSlotCandidate:
    start_time: time
    end_time: time
    capacity: int


def generate_lab_slot_candidates(
    *,
    slot_date: date,
    working_hours: list[dict[str, Any]],
    exception: dict[str, Any] | None = None,
) -> list[LabSlotCandidate]:
    """
    Calculate lab slots for one branch and date.

    Pure calculation:
    - No database writes
    - No commits
    - No modification of existing bookings
    """

    if exception is not None:
        if not exception.get("is_active", True):
            exception = None
        elif (
            exception.get("exception_date") is not None
            and exception["exception_date"] != slot_date
        ):
            raise ValueError(
                "Exception date does not match slot date."
            )

    capacity_override = None
    custom_hours = False

    if exception is None:
        windows = working_hours

    elif exception["exception_type"] == "closed":
        return []

    elif exception["exception_type"] == "custom_hours":
        windows = [exception]
        custom_hours = True

    elif exception["exception_type"] == "capacity_override":
        windows = working_hours
        capacity_override = exception["capacity_per_slot"]

    else:
        raise ValueError("Unknown lab exception type.")

    candidates: list[LabSlotCandidate] = []

    for window in windows:

        if not window.get("is_active", True):
            continue

        if not custom_hours:
            if window["day_of_week"] != slot_date.weekday():
                continue

        start = datetime.combine(
            slot_date,
            window["start_time"],
        )

        end = datetime.combine(
            slot_date,
            window["end_time"],
        )

        duration = int(
            window["slot_duration_minutes"]
        )

        capacity = int(
            capacity_override
            if capacity_override is not None
            else window["capacity_per_slot"]
        )

        if start >= end:
            raise ValueError("Invalid working hours.")

        if not 1 <= duration <= 240:
            raise ValueError("Invalid slot duration.")

        if not 1 <= capacity <= 1000:
            raise ValueError("Invalid slot capacity.")

        current = start
        step = timedelta(minutes=duration)

        while current + step <= end:
            next_time = current + step

            candidates.append(
                LabSlotCandidate(
                    start_time=current.time(),
                    end_time=next_time.time(),
                    capacity=capacity,
                )
            )

            current = next_time

    candidates.sort(
        key=lambda slot: slot.start_time
    )

    # Reject overlapping schedules instead
    # of silently producing conflicting slots.
    for previous, current in zip(
        candidates,
        candidates[1:],
    ):
        if current.start_time < previous.end_time:
            raise ValueError(
                "Overlapping lab working hours."
            )

    return candidates