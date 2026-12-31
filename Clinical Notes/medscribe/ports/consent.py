"""Patient consent, as the follow-up agent needs it.

The consent record itself belongs to the backend. This interface only asks one question: has this patient agreed to
this use of their record? The service fails CLOSED: a "no" is ``CONSENT_REQUIRED``, and an answer that cannot be
obtained (the port raises, or returns anything but ``True``) is ``CONSENT_UNAVAILABLE``. A missing answer is never read
as a yes.

No real consent source is wired yet (see the follow-up notes); ``InMemoryConsentRegistry`` is for tests and the demo.
"""

from __future__ import annotations

from enum import Enum
from typing import Protocol

from medscribe.domain.review import ReviewerContext


class ConsentPurpose(str, Enum):
    FOLLOW_UP_PLANNING = "follow_up_planning"
    OUTREACH_BOOKING = "outreach_booking"  # a booking request made for the patient
    OUTREACH_NOTIFICATION = "outreach_notification"  # a message to the patient
    OUTREACH_VOICE_CALL = "outreach_voice_call"  # a phone call to the patient
    CONSULTATION_RECORDING = "consultation_recording"  # recording the consultation, turning it into a transcript and a note draft
    REFERRAL_SHARING = "referral_sharing"  # preparing a referral that carries the patient's clinical context to another clinician
    CARE_PLANNING = "care_planning"  # preparing a care plan from the approved note, to be reviewed and approved by the doctor
    PATIENT_INSTRUCTIONS = "patient_instructions"  # preparing the patient's written instructions from the approved care plan, to be approved by the doctor
    CODING_SUPPORT = "coding_support"  # suggesting reference codes for the diagnoses of the approved note, to be selected and confirmed by the doctor


class ConsentPort(Protocol):

    async def is_granted(self, ctx: ReviewerContext, patient_ref: str, purpose: ConsentPurpose) -> bool:
        ...
