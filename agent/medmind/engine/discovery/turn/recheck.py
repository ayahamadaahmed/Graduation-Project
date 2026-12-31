"""Is the time the patient just picked still free? Read again at the pick and at the yes that starts the booking; the Backend checks it a last
time inside the booking's own transaction, which is the check that decides."""
from __future__ import annotations

import logging
from typing import Any

from medmind.engine.discovery.search.availability import _NOT_FAILURES

logger = logging.getLogger(__name__)


async def still_free(service: Any, context: Any, entry: Any) -> bool | None:
    """True or False from a read made now; None when it could not be read (then nothing is said about the time)."""
    listed = context.displayed_slots
    try:
        if listed.doctor_id is None:
            rows = await service.lab_slots(provider_id=str(listed.provider_id), branch_id=str(listed.branch_id), slot_date=entry.slot_date)
        else:
            criteria = context.criteria.model_copy(update={"target_date": entry.slot_date, "consultation_mode": entry.consultation_mode})
            rows = await service.free_times(criteria=criteria, offering={name: str(getattr(listed, name)) for name in ("provider_id", "doctor_id", "branch_id", "service_id")})
    except _NOT_FAILURES:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("global_slot_recheck_failed error_type=%s", type(exc).__name__)
        return None
    free = any(str(row["slot_id"]) == str(entry.slot_id) for row in rows)
    logger.info("global_slot_rechecked free=%s", free)
    return free
