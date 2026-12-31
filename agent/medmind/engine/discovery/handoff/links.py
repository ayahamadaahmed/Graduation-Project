"""
Stage 3G: the Global search hands the patient's verified choice to the provider's existing booking agent.

A HandoffTicket is built by the server ONLY from this Global session's verified state (the chosen provider, the finished 3E choice and
the 3F slot the session was offered and the patient picked); it carries ids and the catalog names the booking agent shows, never a
patient detail. It is short-lived, single-use and bound to the Global session and the provider: redeem() consumes it in one atomic
step, so it can be used once only, on any worker. Tickets live on the server (never in a response); the provider agent is reached
in-process with that provider's own tenant context, so no service credential ever leaves the server.

The handed-over provider session starts at the National ID step of the existing phone-first booking flow, with booking writes
blocked (booking_writes_allowed False): Stage 3G ends after the phone is verified, before any appointment is created (Stage 3H).
"""
from __future__ import annotations

import os
import time
from datetime import date, datetime, time as dt_time, timezone
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from medmind.entity_ids import EntityId


class HandoffError(ValueError):
    """The ticket cannot be issued or redeemed (the reason is a fixed word: no patient data)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _ttl() -> int:
    try:
        return max(60, min(int(os.getenv("GLOBAL_HANDOFF_TTL_SECONDS", "600")), 1800))
    except ValueError:
        return 600


class HandoffTicket(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ticket_id: UUID
    global_session_id: str = Field(min_length=1, max_length=128)
    provider_id: EntityId
    booking_type: Literal["doctor", "lab"] = "doctor"
    doctor_id: EntityId | None = None                      # L-3: None for a laboratory (no doctor)
    service_id: EntityId                                   # a laboratory: its FIRST chosen test (all of them in service_ids)
    branch_id: EntityId
    slot_id: EntityId
    option_id: UUID
    slot_date: date
    slot_time: dt_time
    language: Literal["ar", "en"] = "ar"
    consultation_mode: Literal["in_person", "online"] = "in_person"
    # catalog names only (what the booking agent's summary shows); never a patient detail
    doctor_name: str | None = Field(default=None, min_length=1, max_length=400)
    service_name: str = Field(min_length=1, max_length=400)
    # L-3 (a laboratory only): every chosen test (1 to 5, that lab's catalog ids, in the order chosen) and their catalog names
    service_ids: tuple[EntityId, ...] = Field(default=(), max_length=5)
    test_names: tuple[str, ...] = Field(default=(), max_length=5)
    place_name: str | None = Field(default=None, max_length=400)
    specialty_name: str | None = Field(default=None, max_length=200)
    branch_name: str | None = Field(default=None, max_length=400)
    issued_at: float
    expires_at: float

    @model_validator(mode="after")
    def _one_kind(self) -> "HandoffTicket":
        if self.booking_type == "doctor":
            if self.doctor_id is None or not self.doctor_name or self.service_ids or self.test_names:
                raise ValueError("a doctor ticket names its doctor and one service")
        else:
            if self.doctor_id is not None or self.doctor_name is not None:
                raise ValueError("a laboratory ticket has no doctor")
            if not self.service_ids or len(set(self.service_ids)) != len(self.service_ids) or self.service_ids[0] != self.service_id \
                    or len(self.test_names) != len(self.service_ids) or not all(self.test_names):
                raise ValueError("a laboratory ticket names each of its tests once")
        return self


class HandoffLink(BaseModel):
    """What the Global session keeps after a redeemed ticket: where its next messages go. Never sent to the patient."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    ticket_id: UUID
    provider_id: EntityId
    provider_session_id: str = Field(min_length=1, max_length=128)
    slot_id: EntityId | None = None                      # None: this session cancels or reschedules (no time was picked in Global)
    operation: Literal["book", "cancel", "reschedule", "view"] = "book"     # view: only proves the mobile (turn/by_mobile.py)
    started_at: float
    booking_type: Literal["doctor", "lab"] = "doctor"   # L-3: which kind of provider the session was opened at (reloaded each turn)


def issue_ticket(context: Any, *, global_session_id: str, now: float | None = None) -> HandoffTicket:
    """
    The ticket for THIS session's picked slot, from its verified state only: the chosen provider, the finished doctor choice of that
    provider and the slot picked from the numbered times of that choice (an option this session was offered). Anything missing,
    stale or inconsistent refuses (HandoffError).
    """
    from medmind.engine.discovery.choice.providers import _entry, branch_label, label
    from medmind.engine.discovery.choice.slots import slots_are_current

    selection = getattr(context, "provider_selection", None)
    listed = getattr(context, "displayed_slots", None)
    chosen_id = getattr(context, "selected_option_id", None)
    if selection is not None and selection.complete and selection.booking_type == "lab":
        return _issue_lab_ticket(context, selection, listed, chosen_id, global_session_id=global_session_id, now=now)
    if selection is None or not selection.complete or selection.booking_type != "doctor":
        raise HandoffError("no_finished_choice")
    if listed is None or chosen_id is None or not slots_are_current(context):
        raise HandoffError("no_current_slot")
    if context.criteria.provider_id is None or selection.provider_id != context.criteria.provider_id:
        raise HandoffError("provider_mismatch")
    entry = next((e for e in listed.entries if e.option_id == chosen_id), None)
    option = next((o for o in context.offered_options if o.option_id == chosen_id), None)
    if entry is None or option is None:
        raise HandoffError("slot_not_offered")
    if (option.provider_id, option.doctor_id, option.branch_id, option.slot_id) != (
        selection.provider_id, selection.doctor_id, selection.branch_id, entry.slot_id
    ) or listed.service_id not in option.service_ids or listed.service_id not in selection.service_ids:
        raise HandoffError("ids_mismatch")
    doctor = _entry(selection.doctors, selection.doctor_id)
    service = _entry(selection.services, listed.service_id)
    branch = _entry(selection.branches, selection.branch_id)
    language = "en" if getattr(context, "conversation_language", None) == "en" else "ar"
    issued = time.time() if now is None else now
    return HandoffTicket(
        ticket_id=uuid4(), global_session_id=global_session_id, provider_id=selection.provider_id, doctor_id=selection.doctor_id,
        service_id=listed.service_id, branch_id=selection.branch_id, slot_id=entry.slot_id, option_id=entry.option_id,
        slot_date=entry.slot_date, slot_time=entry.slot_time, language=language, consultation_mode=option.consultation_mode,
        doctor_name=label(doctor, language), service_name=label(service, language),
        specialty_name=(doctor.detail_ar if language == "ar" else doctor.detail_en) if doctor else None,
        branch_name=branch_label(branch, language) if branch else None, issued_at=issued, expires_at=issued + _ttl(),
    )


LAB_TEST_TYPES = ("diagnostic",)                   # the L-1 rule: a laboratory booking takes the lab's diagnostic tests only


def lab_bookable_tests(selection: Any) -> bool:
    """p105: every chosen service of a laboratory choice is a laboratory TEST (service_type "diagnostic"), so L-1 can book it."""
    from medmind.engine.discovery.choice.providers import _entry

    tests = [_entry(selection.services, s) for s in getattr(selection, "service_ids", ()) or ()]
    return bool(tests) and all(t is not None and (t.service_type or "") in LAB_TEST_TYPES for t in tests)


def _issue_lab_ticket(context: Any, selection: Any, listed: Any, chosen_id: Any, *, global_session_id: str,
                      now: float | None) -> HandoffTicket:
    """
    L-3: the ticket of a laboratory time, from the session's verified state only: the chosen laboratory, its finished choice (the
    tests, 1 to 5, and the branch) and the time picked from the numbered list of THAT choice (an option this session was offered by
    the verified lab slot search: that lab, branch and day). Anything missing, stale or inconsistent refuses (HandoffError).
    """
    from medmind.engine.discovery.choice.providers import _entry, branch_label, label
    from medmind.engine.discovery.choice.slots import slots_are_current

    if listed is None or chosen_id is None or not slots_are_current(context):
        raise HandoffError("no_current_slot")
    if context.criteria.provider_id is None or selection.provider_id != context.criteria.provider_id:
        raise HandoffError("provider_mismatch")
    if selection.doctor_id is not None or listed.doctor_id is not None or not selection.service_ids or len(selection.service_ids) > 5:
        raise HandoffError("ids_mismatch")
    entry = next((e for e in listed.entries if e.option_id == chosen_id), None)
    option = next((o for o in context.offered_options if o.option_id == chosen_id), None)
    if entry is None or option is None:
        raise HandoffError("slot_not_offered")
    if option.booking_type != "lab" or option.doctor_id is not None or (option.provider_id, option.branch_id, option.slot_id) != (
        selection.provider_id, selection.branch_id, entry.slot_id
    ) or tuple(option.service_ids) != tuple(selection.service_ids) or (option.slot_date, option.slot_time) != (entry.slot_date,
                                                                                                             entry.slot_time):
        raise HandoffError("ids_mismatch")
    language = "en" if getattr(context, "conversation_language", None) == "en" else "ar"
    tests = [_entry(selection.services, s) for s in selection.service_ids]
    branch = _entry(selection.branches, selection.branch_id)
    if any(t is None for t in tests) or branch is None:
        raise HandoffError("ids_mismatch")
    if not lab_bookable_tests(selection):
        raise HandoffError("not_a_lab_test")          # p105: a consultation at a laboratory is not a lab test booking
    place = None
    chosen = getattr(context, "selected_provider", None)
    if chosen is not None and str(getattr(chosen, "provider_id", "")) == str(selection.provider_id):
        from medmind.engine.discovery.replies.doctor import display_name

        place = display_name(chosen.model_dump(mode="json"), language) or None
    issued = time.time() if now is None else now
    names = tuple(label(t, language) for t in tests)
    return HandoffTicket(
        ticket_id=uuid4(), global_session_id=global_session_id, provider_id=selection.provider_id, booking_type="lab",
        service_id=selection.service_ids[0], service_ids=tuple(selection.service_ids), branch_id=selection.branch_id,
        slot_id=entry.slot_id, option_id=entry.option_id, slot_date=entry.slot_date, slot_time=entry.slot_time, language=language,
        service_name=names[0], test_names=names, branch_name=branch_label(branch, language), place_name=place, issued_at=issued,
        expires_at=issued + _ttl(),
    )


class HandoffTicketStore:
    """Server-side tickets: one per Global session and picked slot, redeemed once, dropped when expired. Component 3: kept with the
    conversations (medmind.state.records), so "once" also holds across workers and restarts when the state is in Redis."""

    _REMEMBERED = 3600                                       # a used or issued ticket is remembered this much longer than it lives

    def __init__(self, records: Any = None, *, clock=time.time, max_tickets: int = 5000) -> None:
        from medmind.state.records import MemoryRecords

        self._clock = clock
        self._records = records if records is not None else MemoryRecords(clock=clock, limit=max_tickets * 3)

    async def put(self, ticket: HandoffTicket) -> None:
        from medmind.state.records import RecordsFull

        life = max(1, int(ticket.expires_at - self._clock()))
        try:
            if not await self._records.put_once("issued", f"{ticket.global_session_id}|{ticket.option_id}", "1", life + self._REMEMBERED):
                raise HandoffError("already_issued")
            await self._records.put("ticket", str(ticket.ticket_id), ticket.model_dump_json(), life + self._REMEMBERED)
        except RecordsFull as exc:
            raise HandoffError("too_many_tickets") from exc

    async def give_back(self, ticket: HandoffTicket) -> None:
        """The step could not be opened (the place did not answer): the same time may be asked for again. The ticket itself stays used."""
        await self._records.drop("issued", f"{ticket.global_session_id}|{ticket.option_id}")

    async def remember_left(self, global_session_id: str, provider_id: str, provider_session_id: str) -> None:
        await self._records.put("left", f"{global_session_id}|{provider_id}", provider_session_id, self._REMEMBERED // 2)

    async def left_at(self, global_session_id: str, provider_id: str) -> str | None:
        """The same, only looked at: it stays for the next booking."""
        return await self._records.get("left", f"{global_session_id}|{provider_id}")

    async def take_left(self, global_session_id: str, provider_id: str) -> str | None:
        """The step this conversation left at this place, once."""
        name = f"{global_session_id}|{provider_id}"
        found = await self._records.get("left", name)
        if found is not None:
            await self._records.drop("left", name)
        return found

    async def redeem(self, ticket_id: UUID, *, global_session_id: str, provider_id: str) -> HandoffTicket:
        """The ticket, consumed: it must exist, be unused and unexpired, and belong to this Global session and this provider. Of several
        callers, on any worker, exactly one gets it."""
        name = str(ticket_id)
        if await self._records.get("used", name) is not None:
            raise HandoffError("ticket_used")
        stored = await self._records.get("ticket", name)
        if stored is None:
            raise HandoffError("ticket_unknown")
        ticket = HandoffTicket.model_validate_json(stored)
        if self._clock() >= ticket.expires_at:
            raise HandoffError("ticket_expired")
        if ticket.global_session_id != global_session_id:
            raise HandoffError("session_mismatch")
        if ticket.provider_id != provider_id:
            raise HandoffError("provider_mismatch")
        if not await self._records.put_once("used", name, "1", int(ticket.expires_at - self._clock()) + self._REMEMBERED):
            raise HandoffError("ticket_used")                # the one atomic step: another request took it first
        await self._records.drop("ticket", name)
        return ticket


def prefill_booking_state(state: Any, ticket: HandoffTicket, *, booking_allowed: bool = False) -> None:
    """
    The provider agent's session, started at the National ID step of its phone-first booking flow with the choice already made
    (nothing is asked again). Without booking_allowed the flow stops after the phone is verified (Stage 3G); with it (decided by the
    server, test environment only: Stage 3H) the existing booking write follows the patient's yes.
    """
    state.language = ticket.language
    state.operation_type = "book_appointment"
    state.stage = "awaiting_national_id"
    if ticket.booking_type == "lab":
        # L-3: a laboratory time: no doctor; the tests and the LAB slot (the write is confirm_patient_lab_booking, see the workflow)
        state.booking_kind = "lab"
        state.specialty_name = None
        state.doctor_id = None
        state.doctor_name = None
        state.service_id = str(ticket.service_id)
        state.service_name = ticket.service_name
        state.lab_service_ids = [str(s) for s in ticket.service_ids]
        state.lab_test_names = list(ticket.test_names)
        state.lab_place_name = ticket.place_name
        state.lab_branch_name = ticket.branch_name
        state.lab_preparation = []
        state.slot_id = str(ticket.slot_id)
        state.slot_date = ticket.slot_date.isoformat()
        state.slot_time = ticket.slot_time.strftime("%H:%M")
        state.handoff_source = "global"
        state.booking_writes_allowed = False
        state.global_booking_allowed = bool(booking_allowed)
        return
    state.specialty_name = ticket.specialty_name
    state.doctor_id = str(ticket.doctor_id)
    state.doctor_name = ticket.doctor_name
    state.service_id = str(ticket.service_id)
    state.service_name = ticket.service_name
    state.visit_place_name = None if ticket.consultation_mode == "online" else ticket.branch_name
    state.slot_id = str(ticket.slot_id)
    state.slot_date = ticket.slot_date.isoformat()
    state.slot_time = ticket.slot_time.strftime("%H:%M")
    state.consultation_mode = ticket.consultation_mode
    state.slot_consultation_mode = ticket.consultation_mode
    state.handoff_source = "global"
    state.booking_writes_allowed = False
    state.global_booking_allowed = bool(booking_allowed)


def started_text(ticket: HandoffTicket) -> str:
    """The first question of the booking. The doctor, the day and the time were just said, and the summary says them again before the yes."""
    if ticket.language == "ar":
        return "تمام. ممكن الرقم القومي للمريض؟ 14 رقم."
    return "Great. What is the patient's national ID? It has 14 digits."


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
