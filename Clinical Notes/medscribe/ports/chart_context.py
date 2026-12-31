"""Interface to the patient's chart (allergies and medications), read when a note is generated and again at approval.

The chart belongs to the backend. The review service needs only this: "what are this patient's active allergies and
medications, as the calling doctor may see them". A port keeps the service independent of where the chart lives (a
synthetic SQL Server today, the MedMind database later).

Rules for every implementation:

* the answer is for the CALLER: it must be limited to what that doctor may read. The service never passes a doctor or
  tenant that did not come from the verified request;
* an empty answer means "no active entries". It does NOT prove the doctor treats the patient (the store that saves the
  note decides that);
* if the chart cannot be read completely, raise ``WorkflowError(CHART_UNAVAILABLE)``. Never return a partial or empty
  snapshot to hide a failure: an unread chart must not look like a clear one;
* an implementation whose store has an audit trail records every successful read in it (who, which patient, why, when, how many
  entries, from which provider) in the same transaction as the read, and raises ``CHART_UNAVAILABLE`` when it cannot: a read that
  leaves no trace must not reach the note;
* messages and logs carry no chart text (it is PHI).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Protocol, Sequence

from medscribe.domain.review import ReviewerContext


def normalise_entry(text: str) -> str:
    """The form used to compare chart entries: trimmed, inner spaces collapsed, case folded."""

    return " ".join(text.split()).casefold()


def unique_entries(entries: Sequence[str]) -> tuple[str, ...]:
    """The entries trimmed, blanks removed, duplicates (ignoring case and spacing) dropped, first occurrence kept."""

    seen: set[str] = set()
    kept: list[str] = []

    for entry in entries:
        cleaned = " ".join(entry.split())
        key = normalise_entry(cleaned)

        if key and key not in seen:
            seen.add(key)
            kept.append(cleaned)

    return tuple(kept)


def fingerprint_of(allergies: Sequence[str], medications: Sequence[str]) -> str:
    """SHA-256 of the entries, independent of their order, case and spacing."""

    canonical = json.dumps(
        {
            "allergies": sorted({normalise_entry(a) for a in allergies if normalise_entry(a)}),
            "medications": sorted({normalise_entry(m) for m in medications if normalise_entry(m)}),
        },
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


@dataclass(frozen=True)
class ChartSnapshot:
    """What the chart held at ``fetched_at``. PHI: the entries are kept out of ``repr``."""

    allergies: tuple[str, ...] = field(repr=False)
    medications: tuple[str, ...] = field(repr=False)
    fetched_at: datetime
    fingerprint: str

    @classmethod
    def build(cls, allergies: Sequence[str], medications: Sequence[str], fetched_at: datetime) -> "ChartSnapshot":
        kept_allergies = unique_entries(allergies)
        kept_medications = unique_entries(medications)

        return cls(kept_allergies, kept_medications, fetched_at, fingerprint_of(kept_allergies, kept_medications))


@dataclass(frozen=True)
class ChartStamp:
    """The record kept with a note of the chart read that its context came from (no chart text)."""

    fetched_at: datetime
    fingerprint: str


class ChartPurpose(str, Enum):
    """Why the chart is being read. Recorded in the audit trail; the values are the ones its table accepts."""

    NOTE_GENERATION = "note_generation"
    NOTE_REGENERATION = "note_regeneration"
    NOTE_APPROVAL = "note_approval"


class ChartContextPort(Protocol):

    async def fetch(
        self, ctx: ReviewerContext, patient_ref: str, *, purpose: ChartPurpose, note_id: str | None = None
    ) -> ChartSnapshot:
        """``note_id`` is the note the read is for, or None when there is none yet (generation)."""
        ...
