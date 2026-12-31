"""RB-4 (DATABASE CLOSURE, approved 20 Nov 2026): a booking reserves ONE slot, so the service must fit that slot.

One rule, used by every place that books or offers a doctor slot (booking, rescheduling, the public slot list):

  * the service's duration for this doctor (the doctor's override, else the service's own) must not be longer than the slot;
  * only a consultation can be held in an ONLINE slot (procedures, diagnostics and surgery need the patient in person).

A slot with no visit mode (only historical slots, before the mode was stored) counts as in person. Nothing here reads or writes
the database: the callers pass the values they already locked or read.
"""
from __future__ import annotations

from datetime import datetime, time
from datetime import date as _date

LONGER_THAN_SLOT = "SERVICE_LONGER_THAN_SLOT"
NOT_ONLINE = "SERVICE_NOT_OFFERED_ONLINE"

MESSAGES = {
    LONGER_THAN_SLOT: "This service takes longer than the selected time slot.",
    NOT_ONLINE: "This service cannot be booked as an online visit.",
}


def slot_minutes(start: time, end: time) -> int:
    """Length of a same-day slot in whole minutes."""
    return int((datetime.combine(_date.min, end) - datetime.combine(_date.min, start)).total_seconds() // 60)


def ineligibility(*, service_type: str | None, service_minutes: int | None, slot_start: time, slot_end: time,
                  slot_mode: str | None) -> str | None:
    """None when the service may be booked in this slot, otherwise the refusal code."""
    if service_minutes is not None and int(service_minutes) > slot_minutes(slot_start, slot_end):
        return LONGER_THAN_SLOT
    if (slot_mode or "in_person") == "online" and (service_type or "") != "consultation":
        return NOT_ONLINE
    return None
