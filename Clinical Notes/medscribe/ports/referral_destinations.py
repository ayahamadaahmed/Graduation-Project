"""Which providers a referral may name as its destination.

The directory is the backend's. This interface asks one question: is this provider an authorized destination for a referral from this
doctor's tenant? The service fails CLOSED: only an explicit ``True`` is a yes. A destination that cannot be checked (the port raises, or
answers anything but ``True``) is ``DESTINATION_UNAVAILABLE`` and the referral keeps the destination it had; a ``False`` is
``DESTINATION_NOT_AUTHORIZED``.

What "authorized" means is the directory's rule. The SQL directory (in the SQL store package) says yes only for an ACTIVE provider of
the caller's OWN tenant. Sending a referral to another tenant's provider needs an approved data-sharing record that does not exist yet, so
such a destination is never authorized.
"""

from __future__ import annotations

from typing import Protocol

from medscribe.domain.review import ReviewerContext


class ReferralDestinationDirectory(Protocol):

    async def is_authorized(self, ctx: ReviewerContext, destination_ref: str) -> bool:
        ...
