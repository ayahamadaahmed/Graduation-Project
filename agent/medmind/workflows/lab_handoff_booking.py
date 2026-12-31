"""
L-3: the laboratory steps of a booking handed over by the Global search (SessionState.booking_kind == "lab").

Everything before them is the provider booking flow, unchanged: national ID, phone, the one-time code, the national ID's own record
(p46) or the name, then this module's summary, the patient's yes, and this module's write. The write is the L-2 tool
confirm_patient_lab_booking (patient-bound: the phone credential of THIS booking), i.e. the L-1 route and the unchanged capacity-safe
LabBookingService. Nothing here relaxes a check: the backend re-checks the laboratory, its branch, each test, the time and its free
place, the p45 identity rule and idempotency.

What the patient reads:
  * the tests, the laboratory, its branch, the day and the time come from the Global session's verified choice (ids and catalog names);
  * a test's preparation comes ONLY from the laboratory's own catalog (list_services of this tenant: requires_preparation and its
    preparation text in the booking's language), and, after the booking, from the backend's confirmation;
  * "تم تأكيد الحجز" is said ONLY when the backend returned the booking's reference; a taken time, a refused test or any other failure
    says that nothing was booked.
No national ID, code, phone or internal id is ever put in a reply.
"""
from __future__ import annotations

import logging
import re
from typing import Any

from medmind.workflows.transaction import BOOK_LAB, Outcome, not_confirmed_reply, send_write
from medmind.workflows.types import WorkflowResult

logger = logging.getLogger(__name__)

# the backend's codes for a time that can no longer be booked (L-1 / LabBookingService)
_SLOT_GONE = re.compile(r"\b(LAB_CAPACITY_EXHAUSTED|LAB_SLOT_UNAVAILABLE|LAB_SLOT_NOT_FOUND|LAB_APPOINTMENT_CONFLICT)\b")
_TESTS_REFUSED = re.compile(r"\b(INVALID_LAB_SERVICES|DUPLICATE_LAB_TESTS)\b")


def _say(language: str, *, ar: str, en: str) -> str:
    return en if language == "en" else ar


def _day_and_clock(slot_date: Any, slot_time: Any, language: str) -> tuple[str, str]:
    from medmind.engine.discovery.replies.doctor import say_date, say_time

    clock = str(slot_time or "")[:5]
    return say_date(str(slot_date or "")[:10], language), say_time(clock, language)


def _tests(names: list[str], language: str) -> str:
    return ("، ".join(f"«{n}»" for n in names) if language != "en" else ", ".join(f"\"{n}\"" for n in names))


def _where(state: Any, language: str) -> str:
    from medmind.engine.discovery.replies.natural_text import place_and_branch

    return place_and_branch(state.lab_place_name, state.lab_branch_name, language)     # p110: the lab named once


LAB_WRITE_TOOL = "confirm_patient_lab_booking"


async def lab_tool_ready(tools: Any) -> bool:
    """p110 (fix 2): the lab write tool is listed by this tenant's MCP session and the session answers (MCPToolExecutor.preflight;
    a stand-in executor without it is taken as ready). Availability only: never instead of the write's own checks."""
    preflight = getattr(tools, "preflight", None)
    if preflight is None:
        return True
    try:
        return bool(await preflight(LAB_WRITE_TOOL, probe="list_services", probe_arguments={"service_type": "diagnostic", "limit": 1}))
    except Exception as exc:  # noqa: BLE001 - not ready
        logger.warning("lab_handoff_preflight_error error=%s", type(exc).__name__)
        return False


def lab_booking_unavailable(state: Any) -> WorkflowResult:
    """The fixed answer when the lab booking cannot be made from here right now: no code was sent, nothing was booked."""
    state.stage = "lab_booking_unavailable"
    state.awaiting_confirmation = False
    state.pending_action = None
    return WorkflowResult(
        reply=_say(state.language,
                   ar="معلش، حجز المعمل مش شغال من هنا دلوقتي، ومفيش حاجة اتحجزت. ممكن نجرب تاني بعد شوية؟",
                   en="Booking the laboratory is not available from here right now, so no code was sent and nothing was booked. "
                      "We can try again shortly."),
        response_type="lab_booking_unavailable",
    )


async def load_lab_catalog(tools: Any, state: Any) -> WorkflowResult | None:
    """
    The chosen tests in THIS laboratory's own catalog (the tenant's list_services, diagnostic): each must be there and active (else the
    booking stops here, nothing written); the preparation text of each test that needs it is kept for the summary. When the catalog
    cannot be read, no preparation is claimed (the backend still checks every test, and its confirmation carries the preparation).
    """
    state.lab_preparation = []
    try:
        rows = await tools.call("list_services", _fresh=True, service_type="diagnostic", limit=100)          # before a booking: read now
    except Exception as exc:  # noqa: BLE001 - nothing is claimed; the backend checks the tests
        logger.info("lab_handoff_catalog_unavailable error=%s", type(exc).__name__)
        return None
    if isinstance(rows, dict):
        rows = rows.get("services") or rows.get("items")
    if not isinstance(rows, list):
        logger.info("lab_handoff_catalog_unreadable")
        return None
    by_id = {str(r.get("id")): r for r in rows if isinstance(r, dict) and r.get("id")}
    missing = [n for sid, n in zip(state.lab_service_ids, state.lab_test_names)
               if not (by_id.get(sid) and by_id[sid].get("is_active", True) and by_id[sid].get("service_type", "diagnostic") == "diagnostic")]
    if missing:
        logger.warning("lab_handoff_refused reason=test_not_in_lab_catalog count=%d", len(missing))
        state.stage = "lab_test_unavailable"
        state.awaiting_confirmation = False
        state.pending_action = None
        return WorkflowResult(
            reply=_say(state.language,
                       ar=f"للأسف {_tests(missing, 'ar')} مش متاح في المعمل ده دلوقتي، فالحجز ما اتعملش.",
                       en=f"Sorry, {_tests(missing, 'en')} is not available at this laboratory right now, so nothing was booked."),
            response_type="lab_test_unavailable",
        )
    language = "en" if state.language == "en" else "ar"
    for sid, name in zip(state.lab_service_ids, state.lab_test_names):
        row = by_id[sid]
        text = row.get(f"preparation_instructions_{language}") or row.get(
            "preparation_instructions_ar" if language == "en" else "preparation_instructions_en")
        if row.get("requires_preparation") and isinstance(text, str) and text.strip():
            state.lab_preparation.append({"test": name, "text": " ".join(text.split())[:500]})
    return None


def prepare_lab_confirmation(state: Any) -> WorkflowResult:
    """The summary of the laboratory booking before the patient's yes (the server's words, catalog names only)."""
    required = {"slot_id": state.slot_id, "slot_date": state.slot_date, "slot_time": state.slot_time,
                "tests": state.lab_service_ids, "national_id": state.national_id, "patient_id": state.patient_id}
    missing = [key for key, value in required.items() if not value]
    if missing:
        return WorkflowResult(
            reply=_say(state.language, ar="فيه بيانات ناقصة قبل تأكيد الحجز.", en="Some information is missing before confirmation."),
            response_type="booking_data_incomplete", data={"missing": missing},
        )
    state.stage = "awaiting_confirmation"
    state.awaiting_confirmation = True
    state.pending_action = "create_booking"
    language = "en" if state.language == "en" else "ar"
    day, clock = _day_and_clock(state.slot_date, state.slot_time, language)
    preparation = [f"- {_tests([p['test']], language)}: {p['text']}" for p in state.lab_preparation]
    if language == "en":
        lines = ["A quick check before we confirm:", f"{_tests(state.lab_test_names, 'en')} at {_where(state, 'en')}", f"{day} at {clock}", f"for {state.patient_name}"]
        if preparation:
            lines += ["Before the test (from the laboratory's instructions):", *preparation]
        lines += ["Shall we confirm the booking?"]
    else:
        lines = ["مراجعة سريعة قبل التأكيد:", f"{_tests(state.lab_test_names, 'ar')} في {_where(state, 'ar')}", f"{day} الساعة {clock}", f"باسم {state.patient_name}"]
        if preparation:
            lines += ["قبل التحليل (من تعليمات المعمل):", *preparation]
        lines += ["نأكد الحجز؟"]
    return WorkflowResult(reply="\n".join(lines), response_type="booking_confirmation",
                          data={"tests": list(state.lab_test_names), "slot_date": state.slot_date, "slot_time": state.slot_time})


async def create_lab_booking(tools: Any, state: Any, *, journal: Any) -> WorkflowResult:
    """
    The patient said yes and the phone is verified: ONE call of confirm_patient_lab_booking (the lab time and its tests, with this
    booking's phone credential and the idempotency key of this operation, see workflows/transaction.py). Confirmed only with the reference.
    """
    write = await send_write(
        tools,
        state,
        kind=BOOK_LAB,
        tool=LAB_WRITE_TOOL,
        credential=state.patient_credential,
        journal=journal,
        arguments={
            "national_id": state.national_id,
            "patient_name": state.patient_name,
            "phone": state.phone,
            "preferred_language": state.verified_profile_language or ("en" if state.language == "en" else "ar"),
            "lab_slot_id": state.slot_id,
            "service_ids": list(state.lab_service_ids),
            "channel": state.channel,
        },
        expected={"slot_date": state.slot_date, "slot_time": state.slot_time},
    )
    language = "en" if state.language == "en" else "ar"
    if write.outcome is not Outcome.CONFIRMED:
        from medmind.workflows.slot_refusal import earlier_request_outcome, slot_gone

        gone = slot_gone(write, BOOK_LAB) or (write.outcome is Outcome.REJECTED and bool(_SLOT_GONE.search(write.text)))
        if gone and write.attempt > 1:
            # 07C-3: a replay of an open request refused because the time is taken may have been taken BY that request
            earlier = await earlier_request_outcome(tools, state, write, kind=BOOK_LAB, slot_id=state.slot_id)
            if earlier is not None:
                return earlier
        if gone:
            logger.info("lab_handoff_slot_gone")
            state.stage = "lab_slot_unavailable"
            state.awaiting_confirmation = False
            state.pending_action = None
            return WorkflowResult(
                reply=_say(language, ar="معلش، الميعاد ده اتحجز حالًا، فالحجز ما اتعملش.",
                           en="Sorry, that time was taken before we could confirm it, and nothing was booked for you."),
                response_type="lab_slot_unavailable",
            )
        if write.outcome is Outcome.REJECTED and _TESTS_REFUSED.search(write.text):
            state.stage = "lab_test_unavailable"
            state.awaiting_confirmation = False
            state.pending_action = None
            return WorkflowResult(
                reply=_say(language, ar="للأسف المعمل ما قبلش التحاليل دي، فالحجز ما اتعملش.",
                           en="The laboratory did not accept these tests for booking, so nothing was booked."),
                response_type="lab_test_unavailable",
            )
        if write.code == "LAB_ALREADY_BOOKED":
            state.awaiting_confirmation = False
            state.pending_action = None
            state.stage = "booking_completed"
        from medmind.workflows.booking_refusal import after_refusal

        refused = await after_refusal(tools, state, write)
        if refused is not None:
            return refused
        return not_confirmed_reply(
            state, write, BOOK_LAB,
            response_type="booking_create_error" if write.outcome is Outcome.REJECTED else "booking_create_unknown")
    result = write.data
    reference = result["appointment_reference"]
    reference = reference.strip()
    state.appointment_reference = reference
    state.awaiting_confirmation = False
    state.pending_action = None
    state.stage = "booking_completed"
    # what the BACKEND confirmed (its names, day and time, its preparation text), not what was asked
    tests = [t for t in result.get("tests") or [] if isinstance(t, dict) and t.get("name")]
    names = [str(t["name"]) for t in tests] or list(state.lab_test_names)
    from medmind.engine.discovery.replies.natural_text import place_and_branch

    where = place_and_branch(result.get("lab_name"), result.get("branch_name"), language)      # p110: the lab named once
    day, clock = _day_and_clock(result.get("scheduled_date") or state.slot_date, result.get("start_time") or state.slot_time, language)
    preparation = [f"- {_tests([str(t['name'])], language)}: {' '.join(str(t['preparation_instructions']).split())[:500]}"
                   for t in tests if t.get("requires_preparation") and t.get("preparation_instructions")]
    if language == "en":
        lines = [f"Your booking is confirmed: {_tests(names, 'en')}" + (f" at {where}" if where else "") + f", {day} at {clock}.",
                 f"Booking reference: {reference}"]
        if preparation:
            lines += ["Before the test (from the laboratory's instructions):", *preparation]
    else:
        lines = [f"تم الحجز. {_tests(names, 'ar')}" + (f" في {where}" if where else "") + f"، {day} الساعة {clock}.", f"رقم الحجز: {reference}"]
        if preparation:
            lines += ["قبل التحليل (من تعليمات المعمل):", *preparation]
    logger.info("lab_handoff_booked tests=%d preparation=%d", len(names), len(preparation))
    return WorkflowResult(reply="\n".join(lines), response_type="booking_created", data={"appointment_reference": reference})
