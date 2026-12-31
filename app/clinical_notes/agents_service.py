"""The five supporting agents for ONE approved note. Every rule is the Clinical Notes folder's own service; this module supplies the ports from the Backend:
the stores (``agent_records``), the note, the patient's consent, the clinic's own destinations and the coding reference.

  * nothing starts by itself: the doctor asks for a draft, of an APPROVED note of their own;
  * nothing leaves MedMind: no message, booking, prescription or referral is sent. Approving a referral or instructions records the doctor's decision only.
    The services' "sent / accepted / declined" steps are not offered here;
  * CONSENT: a draft needs the patient's recorded consent of this consultation to be STILL in force. A later withdrawal stops new drafts and approvals; the
    outreach purposes are always refused (no such consent is recorded anywhere)."""
from __future__ import annotations

from typing import Any, Callable

from sqlalchemy.orm import Session

from app.clinical_notes import agent_records as rec
from app.clinical_notes.consultation_store import ConsultationSessionRepository, latest_for_role
from app.clinical_notes.db_context import acting_as
from app.clinical_notes.note_store import NoteScope, SqlNoteRepository
from app.clinical_notes.notes_service import doctor_of

ALLOWED_PURPOSES = frozenset({"follow_up_planning", "referral_sharing", "care_planning", "patient_instructions", "coding_support"})
# the Backend permission of the doctor -> what the agents' services check
AGENT_PERMISSIONS = {
    "clinical_notes.view": ("care_plans:view", "follow_ups:view", "referrals:view", "patient_instructions:view", "coding:view"),
    "clinical_notes.generate": ("care_plans:draft", "follow_ups:propose", "referrals:draft", "patient_instructions:draft", "coding:draft"),
    "clinical_notes.approve": ("care_plans:decide", "follow_ups:decide", "referrals:decide", "patient_instructions:decide", "coding:decide"),
}


class ConsultationConsent:
    """``ConsentPort`` from the consultation's own consent history: the patient's LATEST decision must be a grant."""

    def __init__(self, session_factory: Callable[[], Session], bound: Any) -> None:
        self._sessions, self._bound = session_factory, bound

    async def is_granted(self, ctx: Any, patient_ref: str, purpose: Any) -> bool:
        if getattr(purpose, "value", purpose) not in ALLOWED_PURPOSES or patient_ref != str(self._bound.session.patient_id):
            return False
        with self._sessions() as db:
            row = latest_for_role(ConsultationSessionRepository(db).consents(self._bound.session.id), "patient")
        return row is not None and row.action == "granted"


class OwnClinicOnly:
    """``ReferralDestinationDirectory``: this clinic itself. Another provider needs a data-sharing record, which nothing here assumes."""

    def __init__(self, provider_id: int) -> None:
        self._provider = str(provider_id)

    async def is_authorized(self, ctx: Any, destination_ref: str) -> bool:
        return destination_ref == self._provider


def agent_context(resolved: Any, scope_of_staff: Any, request_id: str) -> Any:
    from medscribe.domain.review import ReviewerContext

    perms = frozenset(p for code, given in AGENT_PERMISSIONS.items() if scope_of_staff.can(code) for p in given)
    return ReviewerContext(tenant_id=resolved.tenant_id, doctor_ref=resolved.doctor_ref, permissions=perms, request_id=request_id)


def build_service(kind: str, session_factory: Callable[[], Session], bound: Any, *, llm: Any = None) -> Any:
    session_factory = acting_as(session_factory, doctor_of(bound))
    scope = NoteScope.from_resolved(bound.resolved, consultation_session_id=bound.session.id)
    notes, consent = SqlNoteRepository(session_factory, scope), ConsultationConsent(session_factory, bound)
    store = lambda k: rec.AgentRecordStore(session_factory, scope, k)  # noqa: E731
    if kind == "care-plan":
        from medscribe.core.care_plan_service import CarePlanService
        return CarePlanService(store(rec.CARE_PLAN), notes, consent)
    if kind == "follow-up":
        from medscribe.core.follow_up_proposer import FollowUpProposer
        from medscribe.core.follow_up_service import FollowUpService
        return FollowUpService(store(rec.FOLLOW_UP), notes, FollowUpProposer(llm), consent)
    if kind == "referral":
        from medscribe.core.referral_service import ReferralService
        return ReferralService(store(rec.REFERRAL), notes, OwnClinicOnly(scope.provider_id), consent)
    if kind == "patient-instructions":
        from medscribe.core.patient_instructions_service import PatientInstructionsService
        return PatientInstructionsService(store(rec.INSTRUCTIONS), store(rec.CARE_PLAN), consent)         # the doctor's own sentences; no AI rewording
    if kind == "coding-suggestions":
        from app.clinical_notes.coding_reference import coding_reference
        from medscribe.core.coding_service import CodingService
        return CodingService(store(rec.CODING), notes, coding_reference(), consent)
    raise KeyError(kind)
