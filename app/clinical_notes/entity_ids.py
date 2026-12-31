"""Ids of the clinical-notes modules, as MedMind_1213_Integration stores them.

* provider, doctor, patient, appointment, branch, encounter AND consultation ids are the positive SQL Server ``int`` keys (decision D1, ``app.core.ids``).
  A consultation id can be counted, so it is never a proof of anything: every route proves the caller again.

Nothing is coerced: ``True``, ``"07"``, ``" 7"``, ``7.0`` and an old UUID are not entity ids.
"""
from __future__ import annotations

from typing import Any

from app.core.ids import MAX_ID, parse_id


def is_entity_id(value: Any) -> bool:
    return type(value) is int and 0 < value <= MAX_ID


def entity_id(name: str, value: Any) -> int:
    """An id that must already be a number (it came from the database or from a verified context)."""
    if not is_entity_id(value):
        raise TypeError(f"{name} must be a positive integer id")
    return value


def entity_ref(value: Any) -> int:
    """An id, or its one canonical text form (the Clinical Notes records carry references as text). Anything else raises ValueError."""
    return value if is_entity_id(value) else parse_id(value)
