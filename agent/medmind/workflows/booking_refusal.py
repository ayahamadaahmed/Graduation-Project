"""What follows when the Backend refuses the final booking request, by what it refused (a doctor's visit and a laboratory alike).

  the patient's identity    IDENTITY_VERIFICATION_REQUIRED: the national ID may not be used with this mobile. The Backend has used up the code by
                            then, so the credential is dropped here too, and the two details are asked again from the start: a new code, a new
                            summary, a new yes. Refused again: the place itself has to check them. The Backend gives no reason, and none is guessed.
  the proof of the mobile   the credential expired, was revoked, or is not for this mobile: a new code to the same mobile, then the summary again
  the time or the service   not here: slot_refusal.py, and the conversation offers the times that are free now
  a detail as written       asked again
  anything else             a problem of the service: tried again once with the patient's yes, then left to the place

Only a time that is gone is ever called gone. The choice (doctor, place, service, day, time, visit type) stays in every case here. Nothing is
sent again by itself, and nothing about a stored patient is read or said.
"""
from __future__ import annotations

import logging
from typing import Any

from medmind.workflows.patient_verification_gate import STAGE as CODE_STAGE
from medmind.workflows.patient_verification_gate import PatientVerificationGate
from medmind.workflows.transaction import Outcome, WriteResult
from medmind.workflows.types import WorkflowResult

logger = logging.getLogger("uvicorn.error")

IDENTITY = "IDENTITY_VERIFICATION_REQUIRED"
CREDENTIAL = frozenset({"INVALID_PATIENT_CREDENTIAL", "PATIENT_CREDENTIAL_REQUIRED", "PATIENT_CREDENTIAL_TENANT_MISMATCH", "PATIENT_CREDENTIAL_SERVICE_MISMATCH",
                        "PATIENT_BINDING_MISMATCH", "PATIENT_OPERATION_DENIED"})
# nothing left the application: these have their own words (transaction.not_done_reply)
_LOCAL = frozenset({"SAFETY_STOP", "JOURNAL_UNAVAILABLE", "JOURNAL_REQUIRED", "JOURNAL_NOT_DURABLE", "NOT_SENT", "LAB_ALREADY_BOOKED"})
_ASK = {"INVALID_NATIONAL_ID": ("awaiting_national_id", "الرقم القومي مش مظبوط. ممكن الرقم تاني؟", "That national ID isn't valid. Could you send it again?"),
        "INVALID_PATIENT_NAME": ("awaiting_patient_name", "الاسم مش مظبوط. ممكن اسم المريض بالكامل؟", "That name isn't valid. What is the patient's full name?")}
REFUSED_STAGE = "booking_refused"                       # the step is over, nothing was booked, and the choice is kept
MAX_RENEWALS = 2


def _say(state: Any, stage: str, response_type: str, ar: str, en: str) -> WorkflowResult:
    state.stage, state.awaiting_confirmation, state.pending_action = stage, False, None
    return WorkflowResult(reply=en if state.language == "en" else ar, response_type=response_type)


def _forget_patient(state: Any) -> None:
    PatientVerificationGate.forget(state)
    state.national_id = state.patient_id = state.patient_name = state.phone = state.verified_profile_language = None
    state.phone_confirmed = False
    state.pending_patient_profile_updates.clear()


async def after_refusal(tools: Any, state: Any, write: WriteResult) -> WorkflowResult | None:
    """The reply and the next step, or None: the caller's own words stand (an unknown outcome, or nothing was sent)."""
    code, unknown = write.code or "", write.outcome is Outcome.UNKNOWN
    if code == IDENTITY and not unknown:
        _forget_patient(state)
        state.identity_refusals += 1
        logger.info("booking_refused reason=identity count=%d", state.identity_refusals)
        if state.identity_refusals > 1:
            return _say(state, REFUSED_STAGE, "booking_identity_refused", "مقدرتش أأكد بيانات المريض من هنا، فالحجز ما اتعملش.",
                        "I couldn't confirm the patient's details from here, so the booking was not made.")
        return _say(state, "awaiting_national_id", "booking_identity_again",
                    "مقدرتش أأكد بيانات المريض. لو اتسجل قبل كده، لازم نستخدم نفس الموبايل المسجل بيه. ممكن الرقم القومي تاني؟",
                    "I couldn't confirm the patient's details. For someone registered before, the same mobile number has to be used. "
                    "What is the national ID, please?")
    if code in CREDENTIAL or code == IDENTITY:                               # with an unknown outcome: only a new proof can tell what happened
        return await _new_code(tools, state, code, unknown)
    if unknown or write.outcome is not Outcome.REJECTED or code in _LOCAL:
        return None
    if code in _ASK:
        stage, ar, en = _ASK[code]
        return _say(state, stage, "booking_detail_refused", ar, en)
    state.service_refusals += 1
    logger.warning("booking_refused reason=service code=%s status=%s count=%d", code or "-", write.http_status, state.service_refusals)
    if state.service_refusals > 1:
        return _say(state, REFUSED_STAGE, "booking_service_refused", "معلش، الحجز مش بيكمل من هنا دلوقتي، فالميعاد ما اتحجزش.",
                    "Sorry, the booking can't be completed from here right now, so the time was not booked.")
    result = _say(state, "awaiting_confirmation", "booking_create_error", "معلش، حصل عطل عندنا والحجز ما اتعملش. نجرب تاني؟",
                  "Sorry, something went wrong on our side and the booking was not made. Shall we try again?")
    state.awaiting_confirmation, state.pending_action = True, "create_booking"          # a yes sends the same booking, with a new key
    return result


async def _new_code(tools: Any, state: Any, code: str, unknown: bool) -> WorkflowResult:
    phone, gate = state.phone, PatientVerificationGate(tools)
    gate.forget(state)
    state.credential_renewals += 1
    logger.info("booking_refused reason=credential code=%s count=%d outcome=%s", code, state.credential_renewals, "unknown" if unknown else "not_made")
    if state.credential_renewals > MAX_RENEWALS and not unknown:
        return _say(state, REFUSED_STAGE, "booking_credential_refused", "معلش، تأكيد الموبايل مش بيكمل من هنا دلوقتي، فالميعاد ما اتحجزش.",
                    "Sorry, the mobile number can't be verified from here right now, so the time was not booked.")
    asked = await gate.ensure_verified(state, phone=phone, intent="book", return_stage="awaiting_confirmation")
    if state.stage != CODE_STAGE:                                            # no code could be sent: the gate says why
        return asked
    state.awaiting_confirmation, state.pending_action = False, None
    if unknown:
        return WorkflowResult(reply="Before I check that request, the mobile number has to be verified again. I sent a new code; what is it?" if state.language == "en" else
                              "عشان أراجع الطلب ده، محتاجين نأكد الموبايل تاني. بعتنا كود جديد، ممكن الكود؟", response_type="ask_verification_code")
    return WorkflowResult(reply="The mobile verification has expired, so I sent a new code. What is it?" if state.language == "en" else
                          "تأكيد الموبايل انتهى وقته، فبعتنا كود جديد. ممكن الكود؟", response_type="ask_verification_code")
