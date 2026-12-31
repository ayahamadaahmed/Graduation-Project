"""Storage interface for referrals.

The real implementation is the SQL store over the ``rf`` tables. The service only needs these operations, so it works with any store that
offers them. Like the note and follow-up stores:

* referrals are looked up by ``(tenant_id, referral_id)``, so one tenant never reads another tenant's referral;
* ``replace`` is a compare-and-set on the referral's revision (its number of events): a stale revision raises
  ``WorkflowError(VERSION_CONFLICT)`` and changes nothing;
* history is only appended: a replacement is the stored referral plus exactly one new event, with the fields that cannot change (patient, note,
  doctor, encounter, source, evidence, creation time) untouched, and with the content (specialty, reason, urgency, destination) untouched once
  the referral has left ``draft``. ``check_replacement`` states that rule once, for every store.
"""

from __future__ import annotations

from typing import Protocol, Sequence

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.referral import CONTENT_FIELDS, Referral, ReferralStatus

MAX_LIST = 200

_IMMUTABLE = ("referral_id", "tenant_id", "patient_ref", "note_id", "doctor_ref", "encounter_ref", "source", "evidence", "created_at")


def check_replacement(stored: Referral, new: Referral, *, expected_revision: int) -> None:
    """Raise ``INVALID_INPUT`` unless ``new`` is ``stored`` plus exactly one more event (the caller has already checked that ``stored`` is at
    ``expected_revision``), and unless the content is unchanged whenever ``stored`` is no longer a draft."""

    if (
        new.revision != expected_revision + 1
        or new.events[:expected_revision] != stored.events
        or any(getattr(new, name) != getattr(stored, name) for name in _IMMUTABLE)
        or new.updated_at < stored.updated_at
        or (stored.status is not ReferralStatus.DRAFT and any(getattr(new, name) != getattr(stored, name) for name in CONTENT_FIELDS))
    ):
        raise WorkflowError(ErrorCode.INVALID_INPUT, "The new state does not extend the stored referral.")


class ReferralRepository(Protocol):

    async def get(self, tenant_id: str, referral_id: str) -> Referral | None:
        ...

    async def add_all(self, referrals: Sequence[Referral]) -> None:
        """Store new referrals (each with exactly one event) in ONE transaction: all or none. An id that already exists raises
        ``INVALID_INPUT`` or ``VERSION_CONFLICT`` and changes nothing."""
        ...

    async def replace(self, referral: Referral, *, expected_revision: int) -> None:
        ...

    async def list_for_note(self, tenant_id: str, note_id: str) -> list[Referral]:
        """Every referral of the note, oldest first (by creation time, then id)."""
        ...

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: ReferralStatus | None = None, limit: int = 100
    ) -> list[Referral]:
        """The doctor's referrals, newest first, at most ``limit`` (1..MAX_LIST), optionally only one status."""
        ...
