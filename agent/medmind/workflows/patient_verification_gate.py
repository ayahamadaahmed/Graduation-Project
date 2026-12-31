"""Phone verification step (F2, redesigned 2026-11-03) for the agent workflows: the same step for AI Chat and AI Call Center.

DECISION: a one-time code proves control of a PHONE NUMBER, nothing more. It never proves who owns a national ID.

  * NEW BOOKING (``intent="book"``): searching providers, doctors, services and availability needs no code. The code is requested only when
    the patient has said yes to the final summary, and it is sent to the phone being registered for the booking. A right code lets this ONE
    phone confirm the booking. The national ID typed earlier is a claim; nothing about it is verified or looked up.
  * EXISTING BOOKINGS (``intent="manage"``): the patient gives the phone number tied to the appointment. The backend sends a code ONLY if an
    upcoming appointment of this provider really has that phone (the answer is the same either way), and the credential then opens only the
    appointments tied to that phone. Nobody can pick an unrelated phone to reach somebody else's appointment, and a national ID alone never
    opens anything.
  * Medical records and clinical information are out of reach of this credential entirely (they need a separate, stronger authorization).

This module is the ONLY place that talks to the verification tools and keeps the resulting short-lived credential. The credential lives in
the session state (``patient_credential``, excluded from every dump and repr), is passed ONLY by code to the phone-based tools through the
executor (never chosen by the model, never shown to the patient, never logged), expires on its own clock, belongs to ONE phone, and is
dropped when the phone changes."""
from __future__ import annotations

import re
import time
from typing import Any, Callable

from medmind.core.tool_errors import classify_tool_error_text
from medmind.entity_resolution import to_ascii_digits
from medmind.workflows.types import WorkflowResult

STAGE = "awaiting_verification_code"
EXPIRY_MARGIN_SECONDS = 20          # a credential this close to its end is treated as expired (never fails in the middle of a call)
NEEDED_OPERATION = {"book": "book", "manage": "view"}
# a code asked for a cancellation allows a cancellation only, and one for a change a change only (the Backend signs it into the credential)
OWN_OPERATION = {"cancel_appointment": "cancel", "reschedule_appointment": "reschedule"}

_EGYPT_MOBILE = re.compile(r"^01[0125]\d{8}$")
_CODE = re.compile(r"^\d{4,8}$")
_ERROR_CODE = re.compile(r"\b(VERIFICATION_[A-Z_]+|INVALID_[A-Z_]+|PATIENT_[A-Z_]+)\b")


def normalize_phone_text(text: str | None) -> str | None:
    """An Egyptian mobile number as 01XXXXXXXXX from however it was typed or spoken (digits, Arabic-Indic digits, +20, spaces), else None."""
    digits = re.sub(r"\D", "", to_ascii_digits(text))
    if digits.startswith("0020"):
        digits = "0" + digits[4:]
    elif digits.startswith("20") and len(digits) == 12:
        digits = "0" + digits[2:]
    return digits if _EGYPT_MOBILE.fullmatch(digits) else None


def _msg(language: str, *, ar: str, en: str) -> str:
    return en if language == "en" else ar


def _error_code(exc: BaseException) -> str:
    match = _ERROR_CODE.search(str(exc))
    return match.group(1) if match else "UNKNOWN"


def _returned_error_code(result: Any) -> str | None:
    """p48: the backend's error code when the MCP tool reported its failure as a RESULT (one text block "Error ...: CODE: ... (HTTP n)",
    as the real executor returns it) instead of raising; None for a normal result. Only the code is read, never the text kept."""
    if isinstance(result, list) and len(result) == 1 and isinstance(result[0], dict):
        result = result[0].get("text")
    if not isinstance(result, str) or classify_tool_error_text(result) is None:
        return None
    match = _ERROR_CODE.search(result)
    return match.group(1) if match else "UNKNOWN"


def _too_soon(answer: Any) -> bool:
    """The minute between two codes, not the limit of an hour (the Backend's own words tell them apart)."""
    return "wait before requesting" in str(answer).casefold()


def delivery_note(state: Any) -> str:
    """Said with a code of the test console: it was not sent to anybody's WhatsApp."""
    if getattr(state, "code_delivery", None) != "test_console":
        return ""
    return _msg(state.language, ar="(وضع اختبار: الكود بيظهر في شاشة السيرفر، ومش بيتبعت على واتساب.)", en="(Test mode: the code is shown in the server window; it is not sent by WhatsApp.)")


def code_step_keeps_turn(state: Any) -> bool:
    """p48: True while a verification code is awaited. The service then keeps the session language and lets this step answer an unclear
    message itself ("type the code you received, digits only") instead of a general clarification."""
    return getattr(state, "stage", None) == STAGE and bool(getattr(state, "verification_challenge_id", None))


class PatientVerificationGate:
    def __init__(self, tools: Any, *, clock: Callable[[], float] = time.time) -> None:
        self.tools = tools
        self.clock = clock

    # ---------------------------------------------------------------- state helpers
    def is_verified(self, state: Any, *, phone: str | None = None, intent: str | None = None) -> bool:
        """A live credential, for THIS phone (when given) and allowing what this intent needs (when given)."""
        if not state.patient_credential or state.patient_credential_expires_at is None:
            return False
        if state.patient_credential_expires_at - self.clock() <= EXPIRY_MARGIN_SECONDS:
            return False
        if phone is not None and state.verified_phone != phone:
            return False
        if intent is not None and NEEDED_OPERATION[intent] not in state.patient_credential_operations:
            return False
        if intent == "manage" and OWN_OPERATION.get(getattr(state, "operation_type", None), "view") not in state.patient_credential_operations:
            return False
        return True

    @staticmethod
    def forget(state: Any) -> None:
        state.patient_credential = None
        state.patient_credential_expires_at = None
        state.patient_credential_operations = []
        state.verified_phone = None
        state.verification_challenge_id = None

    # ---------------------------------------------------------------- start
    async def ensure_verified(self, state: Any, *, phone: str, intent: str, return_stage: str) -> WorkflowResult | None:
        """None when this phone is already verified for this intent; otherwise a reply asking for the code (a challenge was started)."""
        if self.is_verified(state, phone=phone, intent=intent):
            return None
        self.forget(state)
        state.verification_intent = intent
        state.verification_return_stage = return_stage
        return await self._start(state, phone=phone)

    async def reverify(self, state: Any) -> WorkflowResult:
        """The backend refused the credential (expired, revoked): drop it and start again for the same phone and intent."""
        phone, intent = state.verification_phone or state.phone, state.verification_intent or "book"
        self.forget(state)
        state.verification_intent = intent
        return await self._start(state, phone=phone)

    async def _start(self, state: Any, *, phone: str | None) -> WorkflowResult:
        language = state.language
        state.verification_challenge_id = None                      # whatever happens now, the code sent before is over (it was for another mobile or step)
        intent = state.verification_intent or "book"
        if intent == "manage":
            intent = OWN_OPERATION.get(state.operation_type, intent)
        try:
            started = await self.tools.call(
                "start_patient_verification",
                phone=phone,
                intent=intent,
                channel="whatsapp",
                language="en" if language == "en" else "ar",
            )
        except Exception as exc:  # noqa: BLE001 - every failure becomes a calm, honest reply
            return self._start_failed(state, _error_code(exc), soon=_too_soon(exc), phone=phone)
        returned = _returned_error_code(started)
        if returned is not None:                                    # p48: a refusal returned as a result (e.g. the rate limit)
            return self._start_failed(state, returned, soon=_too_soon(started), phone=phone)
        challenge_id = started.get("challenge_id") if isinstance(started, dict) else None
        if not challenge_id:
            return self._start_failed(state, "UNKNOWN")
        state.verification_challenge_id = str(challenge_id)
        state.code_delivery = str(started.get("delivery") or "message")
        state.verification_phone = phone
        state.stage = STAGE
        if state.verification_intent == "manage":
            reply = _msg(language,
                         ar="لو الرقم ده مرتبط بحجز عندنا، بعتنا عليه كود تأكيد. ممكن الكود؟",
                         en="If this number is tied to an appointment with us, we sent a verification code to it. What is the code?")
        else:
            reply = _msg(language,
                         ar="بعتنا كود تأكيد على الموبايل ده. ممكن الكود؟",
                         en="We sent a verification code to that mobile. What is the code?")
        return WorkflowResult(reply=reply, response_type="ask_verification_code")

    def _start_failed(self, state: Any, code: str, *, soon: bool = False, phone: str | None = None) -> WorkflowResult:
        language = state.language
        if code == "VERIFICATION_RATE_LIMITED" and soon:
            state.verification_phone = phone                        # a yes asks for the code again (engine.operations.booking)
            reply = _msg(language, ar="لازم يعدي دقيقة قبل ما نبعت كود جديد. نجرب بعد دقيقة؟", en="A new code can be sent after a minute. Shall we try again then?")
        elif code == "VERIFICATION_RATE_LIMITED":
            reply = _msg(language, ar="طلبات التأكيد كتير. ممكن نجرب تاني بعد شوية.", en="Too many verification requests. Please wait a little and try again.")
        elif code == "INVALID_PHONE":
            state.stage = state.verification_return_stage or state.stage
            reply = _msg(language, ar="رقم الموبايل مش مظبوط. ممكن الرقم تاني؟", en="That mobile number does not look right. Please send it again.")
        else:
            reply = _msg(language, ar="مقدرتش أبعت كود التأكيد دلوقتي. ممكن نجرب كمان شوية.", en="I could not send a verification code right now. Please try again shortly.")
        return WorkflowResult(reply=reply, response_type="verification_unavailable")

    # ---------------------------------------------------------------- the patient's next message
    async def handle_code_turn(self, state: Any, user_message: str) -> WorkflowResult | None:
        """None = verified, the caller continues with the interrupted step. Otherwise the reply to send."""
        language = state.language
        digits = re.sub(r"\D", "", to_ascii_digits(user_message))
        other_phone = normalize_phone_text(user_message)           # a mobile number (never a code: codes are 4 to 8 digits)
        if other_phone is not None:
            state.phone = other_phone                              # the patient corrected the number: a new code goes to THAT number
            return await self._start(state, phone=other_phone)
        if not _CODE.fullmatch(digits) or not state.verification_challenge_id:
            return WorkflowResult(
                reply=_msg(language, ar="مستني كود التأكيد اللي وصل (أرقام بس).", en="Please type the verification code you received (digits only)."),
                response_type="ask_verification_code")
        try:
            verified = await self.tools.call("confirm_patient_verification", challenge_id=state.verification_challenge_id, code=digits)
        except Exception as exc:  # noqa: BLE001
            return self._confirm_failed(state, _error_code(exc))
        returned = _returned_error_code(verified)
        if returned is not None:                                    # p48: a wrong / expired code returned as a result
            return self._confirm_failed(state, returned)
        credential = verified.get("patient_credential") if isinstance(verified, dict) else None
        if not credential:
            return self._confirm_failed(state, "UNKNOWN")
        seconds = int(verified.get("expires_in_seconds") or 0)
        state.patient_credential = str(credential)
        state.patient_credential_expires_at = self.clock() + max(seconds, 0)
        state.patient_credential_operations = [str(op) for op in (verified.get("operations") or [])]
        state.verified_phone = state.verification_phone
        state.verification_challenge_id = None
        return None

    def _confirm_failed(self, state: Any, code: str) -> WorkflowResult:
        language = state.language
        if code in {"VERIFICATION_FAILED", "INVALID_CODE_FORMAT"}:
            reply = _msg(language, ar="الكود مش مظبوط. ممكن الكود تاني؟", en="That code is not correct. Please check it and type it again.")
        elif code in {"VERIFICATION_EXPIRED", "VERIFICATION_LOCKED"}:
            # a new code is needed: go back to the step that asked for it, which will ask again
            self.forget(state)
            state.stage = state.verification_return_stage or state.stage
            reply = (_msg(language, ar="الكود انتهت صلاحيته. هبعتلك كود جديد لما نكمل.", en="The code has expired. I will send a new one when we continue.")
                     if code == "VERIFICATION_EXPIRED" else
                     _msg(language, ar="كتبت كود غلط أكتر من مرة. هبعتلك كود جديد لما نكمل.", en="Too many wrong codes. I will send a new one when we continue."))
            if state.verification_return_stage == "awaiting_phone":
                # p48 (a Global handoff booking): no new code is sent until the patient asks for one by giving the number again
                reply = (_msg(language, ar="الكود انتهت صلاحيته. ولكود جديد، ممكن رقم الموبايل تاني.",
                              en="The code has expired. If you want a new code, please send the mobile number again.")
                         if code == "VERIFICATION_EXPIRED" else
                         _msg(language, ar="الكود اتكتب غلط أكتر من مرة. ولكود جديد، ممكن رقم الموبايل تاني.",
                              en="Too many wrong codes. If you want a new code, please send the mobile number again."))
        else:
            reply = _msg(language, ar="مقدرتش أتأكد من الكود دلوقتي. ممكن نجرب تاني بعد شوية.", en="I could not check the code right now. Please try again shortly.")
        return WorkflowResult(reply=reply, response_type="verification_failed")