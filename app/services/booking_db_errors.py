"""Turn a rule refused by the database (a trigger's THROW) into a clear HTTP answer.

The database keeps its own booking rules. When one of them refuses a change, the driver reports the THROW number inside the message,
for example ``... (51001) (SQLExecDirectW)``. Only the numbers listed here are translated; anything else is left as it is.
The message of the database is never sent to the caller.
"""
import functools
import re

from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError

RULES: dict[int, tuple[str, str]] = {
    50080: ("LAB_TEST_ALREADY_BOOKED_SAME_DAY", "The patient already has this test booked on the same day."),
    50100: ("LAB_ORDER_INCONSISTENT", "A lab order can only belong to a lab appointment."),
    51001: ("BOOKING_NOT_ALLOWED", "The doctor, branch, service or time is no longer available for this booking."),
    51002: ("SLOT_SCHEDULE_CONFLICT", "The slot does not match the doctor's working hours and exceptions."),
    51003: ("SLOT_SCHEDULE_CONFLICT", "The slot length does not match the doctor's working hours."),
    51004: ("SLOT_SCHEDULE_CONFLICT", "The slot does not start on the working-hours grid."),
    51005: ("SLOT_OVERLAP", "The doctor already has a slot at this time."),
    51040: ("PATIENT_NOT_FOUND_FOR_PROVIDER", "The patient does not have an active profile for this provider."),
    51041: ("MRN_LIMIT_REACHED", "The provider reached the medical record number limit for this year."),
    51720: ("WORKING_HOURS_OVERLAP", "The hours overlap with another active schedule of this doctor."),
    52820: ("LAB_SLOT_OVERLAP", "The lab slot overlaps another slot of this branch."),
    52821: ("LAB_SLOT_SCHEDULE_CONFLICT", "The lab slot needs an active provider and branch."),
    52822: ("LAB_SLOT_SCHEDULE_CONFLICT", "The lab slot does not match the branch's lab working hours."),
}

_NUMBER = re.compile(r"\((\d{5})\)")


def database_rule_error(exc: BaseException) -> HTTPException | None:
    for found in _NUMBER.findall(str(getattr(exc, "orig", None) or exc)):
        rule = RULES.get(int(found))
        if rule is not None:
            return HTTPException(status_code=409, detail={"code": rule[0], "message": rule[1]})
    return None


def maps_database_rules(method):
    """For a service method that already rolls back on failure: a refused database rule becomes a 409 with a stable code."""

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except DBAPIError as exc:
            mapped = database_rule_error(exc)
            if mapped is None:
                raise
            raise mapped from exc

    return wrapper
