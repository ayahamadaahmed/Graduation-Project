from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.repositories.lab_slot_schedule_repository import (
    LabSlotScheduleRepository,
)
from app.services.lab_slot_generator import (
    generate_lab_slot_candidates,
)


class LabScheduleConflict(ValueError):
    pass


@dataclass(frozen=True)
class LabSlotGenerationResult:
    candidates: int
    created: int
    existing: int


class LabSlotGenerationService:
    def __init__(
        self,
        repository: LabSlotScheduleRepository,
    ):
        self.repository = repository
        self.session = repository.session

    def generate_for_date(
        self,
        *,
        provider_id: int,
        branch_id: int,
        slot_date: date,
    ) -> LabSlotGenerationResult:

        try:
            # Serializes generators targeting the same branch.
            branch = self.repository.lock_branch(
                provider_id=provider_id,
                branch_id=branch_id,
            )

            if branch is None:
                raise ValueError(
                    "Active diagnostic lab branch not found."
                )

            # Initially generate future dates only.
            today = datetime.now(
                ZoneInfo(branch["timezone"])
            ).date()

            if slot_date <= today:
                raise ValueError(
                    "Generation requires a future date."
                )

            hours = self.repository.get_working_hours(
                provider_id=provider_id,
                branch_id=branch_id,
                day_of_week=slot_date.weekday(),
            )

            exception = self.repository.get_exception(
                provider_id=provider_id,
                branch_id=branch_id,
                slot_date=slot_date,
            )

            candidates = generate_lab_slot_candidates(
                slot_date=slot_date,
                working_hours=hours,
                exception=exception,
            )

            existing = self.repository.get_existing_slots(
                provider_id=provider_id,
                branch_id=branch_id,
                slot_date=slot_date,
            )

            expected = {
                candidate.start_time: candidate
                for candidate in candidates
            }

            existing_by_start = {
                slot["start_time"]: slot
                for slot in existing
            }

            # No silent schedule changes.
            # Booked, available and blocked slots
            # must all remain untouched.
            for start, slot in existing_by_start.items():
                candidate = expected.get(start)

                if candidate is None:
                    raise LabScheduleConflict(
                        "Existing slot is outside the new schedule."
                    )

                if slot["end_time"] != candidate.end_time:
                    raise LabScheduleConflict(
                        "Existing slot duration conflicts with schedule."
                    )

                if slot["capacity"] != candidate.capacity:
                    raise LabScheduleConflict(
                        "Existing slot capacity conflicts with schedule."
                    )

            created = 0

            for candidate in candidates:
                if candidate.start_time in existing_by_start:
                    continue

                self.repository.insert_slot(
                    provider_id=provider_id,
                    branch_id=branch_id,
                    slot_date=slot_date,
                    start_time=candidate.start_time,
                    end_time=candidate.end_time,
                    capacity=candidate.capacity,
                )

                created += 1

            result = LabSlotGenerationResult(
                candidates=len(candidates),
                created=created,
                existing=len(existing),
            )

            self.session.commit()
            return result

        except Exception:
            self.session.rollback()
            raise

@dataclass(frozen=True)
class LabRangeResult:
    branches: int
    created: int
    existing: int
    skipped_dates: tuple[str, ...]       # "branch 3 on 2026-12-20: <why>": existing times there do not match the schedule


def lab_branch_ids(session, provider_id: int) -> list[int]:
    from sqlalchemy import select

    from app.models.branch import Branch

    return list(session.execute(select(Branch.id).where(Branch.provider_id == provider_id, Branch.is_active == True)  # noqa: E712
                                .order_by(Branch.id)).scalars().all())


def generate_lab_range(
    session,
    *,
    provider_id: int,
    provider_timezone: str,
    date_from: date,
    date_to: date,
    branch_id: int | None = None,
) -> LabRangeResult:
    """
    Laboratory times for every active branch and every FUTURE day of the range, from the lab's weekly hours and exceptions.
    Running it again adds nothing. Existing times are never changed: a day whose times no longer match the schedule is skipped
    and reported. Each branch and day is its own transaction.
    """
    today = datetime.now(ZoneInfo(provider_timezone or "Africa/Cairo")).date()
    service = LabSlotGenerationService(LabSlotScheduleRepository(session))
    branches = lab_branch_ids(session, provider_id)
    if branch_id is not None:
        branches = [b for b in branches if b == branch_id]
    created = existing = 0
    skipped: list[str] = []
    for branch in branches:
        day = max(date_from, today + timedelta(days=1))
        while day <= date_to:
            try:
                result = service.generate_for_date(provider_id=provider_id, branch_id=branch, slot_date=day)
                created += result.created
                existing += result.existing
            except LabScheduleConflict as exc:
                skipped.append(f"branch {branch} on {day}: {exc}")
            except ValueError as exc:      # the branch or the provider is not an active laboratory, or the day has begun there
                skipped.append(f"branch {branch} on {day}: {exc}")
            day += timedelta(days=1)
    return LabRangeResult(branches=len(branches), created=created, existing=existing, skipped_dates=tuple(skipped))
