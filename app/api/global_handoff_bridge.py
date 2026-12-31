"""
Stage 3G: the server-side bridge from a Global session to the chosen provider's existing booking agent (in-process).

The provider is loaded from the database by the id of a redeemed ticket and must be an active, verified clinic, hospital or medical
center; its tenant context is built exactly as /api/v1/ai/chat builds it (medmind.tenancy.build_tenant_context) and the agent comes
from the same per-tenant registry. The provider agent's own MCP calls use that tenant's server-side credentials: nothing secret is
ever sent to the patient's browser. The handed-over session is reached ONLY through the Global session that redeemed the ticket (its
id is random and never shown). Replies are passed on as text; the agent's structured data (which can hold patient details) is not.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
from uuid import uuid4

from fastapi import Request

from medmind.engine.discovery.handoff import manage as global_manage
from medmind.entity_ids import entity_id
from medmind.engine.discovery.handoff.links import HandoffLink, HandoffTicket, HandoffTicketStore, prefill_booking_state
from medmind.engine.discovery.turn.outcomes import TurnRefused      # Folder 07B-2: the engine's refusal; the router answers it as HTTP

logger = logging.getLogger("uvicorn.error")

DOCTOR_TYPES = ("clinic", "hospital", "medical_center")
LAB_TYPES = ("diagnostic_lab",)                         # L-3: a laboratory time is booked only at a laboratory


def ticket_store(request: Request) -> HandoffTicketStore:
    store = getattr(request.app.state, "global_handoff_tickets", None)
    if store is None:
        from medmind.state.records import build_records

        store = HandoffTicketStore(build_records())          # kept with the conversations: Redis when STATE_BACKEND=redis
        request.app.state.global_handoff_tickets = store
    return store


def _load_provider_row(provider_id: int):
    from app.db.session import SessionLocal
    from app.models.provider import Provider

    with SessionLocal() as session:
        row = session.get(Provider, provider_id)
        if row is None:
            return None
        session.expunge(row)
        return row


def _on_this_line(request: Request, tenant_key: str | None) -> bool:
    """An authenticated channel may act only at the providers its service credential names; the web chat has no such list."""
    allowed = getattr(request.state, "global_allowed_tenants", None)
    return allowed is None or tenant_key in allowed


async def load_provider(request: Request, provider_id: str | int, booking_type: str = "doctor"):
    """The provider row, only when it may take a handed-over booking of this kind (active, verified; a doctor provider for a doctor,
    a laboratory for a laboratory time); else None."""
    loader = getattr(request.app.state, "global_handoff_provider_loader", None)     # tests replace the database read
    try:
        provider_id = int(entity_id(provider_id))           # the agent keeps ids as text; the database key is an integer
    except ValueError:
        return None
    row = await (loader(provider_id) if loader is not None else asyncio.to_thread(_load_provider_row, provider_id))
    kinds = LAB_TYPES if booking_type == "lab" else DOCTOR_TYPES
    if booking_type == "any":                              # D1: an existing appointment may be at either kind of place
        kinds = DOCTOR_TYPES + LAB_TYPES
    if row is None or not getattr(row, "is_active", False) or getattr(row, "verification_status", None) != "verified" \
            or getattr(row, "org_type", None) not in kinds or getattr(row, "id", None) != provider_id:
        return None
    if not _on_this_line(request, getattr(row, "tenant_key", None)):
        logger.warning("global_handoff_refused reason=provider_not_on_this_line")
        return None
    return row


async def provider_agent(request: Request, provider) -> Any:
    from medmind.tenancy.factory import build_tenant_context

    registry = getattr(request.app.state, "medmind_registry", None)
    if registry is None:                                   # the same per-tenant registry /api/v1/ai/chat uses
        from app.api.routers.medmind_ai import _get_registry

        registry = _get_registry(request)
    tenant_context = build_tenant_context(provider)
    return await registry.get(tenant_id=provider.tenant_key, tenant_context=tenant_context)


REQUIRED_DB_FOR_BOOKING = "MedMind_1213_Integration"      # the synthetic-patient integration database (was MedMind_Phase1_Test)


def handoff_booking_enabled() -> bool:
    """
    Stage 3H (your decision D-GA1, 21 Nov: synthetic patients only): a Global handoff may create the appointment ONLY when ALL of
    GLOBAL_HANDOFF_BOOKING=on, APP_ENV=test and DB_NAME=MedMind_1213_Integration hold. Anything else keeps the Stage 3G hold (no write).
    The appointment is then made by the existing confirm_patient_booking with all of its checks; nothing about them is relaxed.
    """
    import os

    if os.getenv("GLOBAL_HANDOFF_BOOKING", "off").strip().lower() != "on":
        return False
    try:
        from app.core.config import get_settings

        settings = get_settings()
        allowed = settings.app_env.strip().lower() == "test" and settings.db_name == REQUIRED_DB_FOR_BOOKING
    except Exception:
        allowed = False
    if not allowed:
        logger.warning("global_handoff_booking_refused reason=not_the_test_environment")
    return allowed


def channel_of(request: Request) -> str:
    """web unless an authenticated channel route set it (voice, whatsapp, mobile)."""
    return getattr(request.state, "global_channel", None) or "web"


def _list_provider_rows():
    from sqlalchemy import select

    from app.db.session import SessionLocal
    from app.models.provider import Provider
    from app.repositories.public_filters import shown_to_patients

    with SessionLocal() as session:
        rows = session.execute(select(Provider).where(Provider.is_active == True,  # noqa: E712
                                                      Provider.verification_status == "verified", *shown_to_patients()).order_by(Provider.id)).scalars().all()
        return [(row.id, row.name, row.name_ar, row.org_type, row.tenant_key) for row in rows]


async def bookable_places(request: Request) -> list:
    """Every active, verified doctor provider and laboratory (public catalog facts only)."""
    lister = getattr(request.app.state, "global_manage_provider_lister", None)        # tests replace the database read
    rows = await (lister() if lister is not None else asyncio.to_thread(_list_provider_rows))
    return [global_manage.Place(str(i), name, name_ar, org_type) for i, name, name_ar, org_type, tenant_key in rows
            if org_type in DOCTOR_TYPES + LAB_TYPES and _on_this_line(request, tenant_key)]


def _provider_of_booking(reference: str, phone: str) -> int | None:
    from datetime import datetime, timedelta, timezone

    from app.db.session import SessionLocal
    from app.repositories.phone_appointment_repository import PhoneAppointmentRepository
    from app.services.patient_service import PatientService

    with SessionLocal() as session:                         # the date rule of the verification service itself
        return PhoneAppointmentRepository(session).provider_of(reference=reference, phone=PatientService._normalize_phone(phone),
                                                               from_date=(datetime.now(timezone.utc) - timedelta(days=1)).date())


async def place_of_booking(request: Request, *, reference: str, phone: str) -> str | None:
    """The place of a current appointment with this number and this mobile, for the server only (never put in a reply, a field or a log); None for anything else,
    also for a place this line may not act at."""
    finder = getattr(request.app.state, "global_booking_finder", None)               # tests replace the database read
    found = await (finder(reference, phone) if finder is not None else asyncio.to_thread(_provider_of_booking, reference, phone))
    if found is None or await load_provider(request, found, "any") is None:
        return None
    return str(found)


class _DatabaseMobiles:
    """app/services/mobile_appointments_service.py, one short database session per question."""

    @staticmethod
    def _run(question: str, **asked):
        from app.api.dependencies import get_patient_identity_protector, get_patient_verification_service
        from app.core.config import get_settings
        from app.db.session import SessionLocal
        from app.repositories.phone_appointment_repository import PhoneAppointmentRepository
        from app.services.mobile_appointments_service import MobileAppointmentsService

        with SessionLocal() as session:
            service = MobileAppointmentsService(phones=PhoneAppointmentRepository(session), verification=get_patient_verification_service(session),
                                                identity=get_patient_identity_protector(), settings=get_settings())
            return getattr(service, question)(**asked)

    async def places(self, **asked):
        return await asyncio.to_thread(self._run, "places", **asked)

    async def read(self, **asked):
        return await asyncio.to_thread(self._run, "read", **asked)


def _mobiles(request: Request):
    return getattr(request.app.state, "global_mobile_appointments", None) or _DatabaseMobiles()         # tests replace the database reads


async def place_that_can_ask(request: Request, *, phone: str, places: list, wanted: str | None = None) -> str | None:
    """Who sends the code for a mobile whose appointments are asked for: a provider where it has one, of the kind that was named when there is one. For the
    server only (as ``place_of_booking``); None when it has none."""
    found = [str(i) for i in await _mobiles(request).places(phone=phone, provider_ids=[int(p.id) for p in places])]
    laboratories = {p.id for p in places if p.org_type in LAB_TYPES}
    fitting = [i for i in found if wanted is not None and (i in laboratories) == (wanted == "lab")]
    for place in fitting + found:
        if await load_provider(request, place, "any") is not None:
            return place
    return None


async def appointments_of_mobile(request: Request, link: HandoffLink, *, places: list, language: str, national_id: str | None = None, reference: str | None = None):
    """(status, appointments) of the mobile that ``link``'s step proved; see MobileAppointmentsService for when "identity" comes instead of them."""
    provider = await load_provider(request, link.provider_id, "any")
    agent = await provider_agent(request, provider) if provider is not None else None
    state = await agent.state_store.get(link.provider_session_id) if agent is not None else None
    if state is None or state.tenant_id != provider.tenant_key or not state.patient_credential or state.verified_phone != state.phone:
        return "expired", []
    owned = await _mobiles(request).read(token=state.patient_credential, provider_id=int(provider.id), phone=state.verified_phone,
                                         provider_ids=[int(p.id) for p in places], national_id=national_id, reference=reference)
    return owned.status, [global_manage.found_booking(row, places, language) for row in owned.rows]


def _whose(request: Request, provider):
    """For one place's own steps: the numbers of the appointments that may be listed for this mobile, or that its patient has to be asked for."""
    async def whose(state, national_id: str | None = None) -> tuple[str, list[str]]:
        owned = await _mobiles(request).read(token=state.patient_credential, provider_id=int(provider.id), phone=state.phone, provider_ids=[int(provider.id)], national_id=national_id)
        return owned.status, [str(row["appointment_reference"]).upper() for row in owned.rows]
    return whose


def codes_in_the_console() -> bool:
    """Of this server, never of one number: APP_ENV=test with the codes printed in its window."""
    try:
        from app.core.config import get_settings

        settings = get_settings()
        return settings.patient_otp_delivery == "console" and settings.app_env.strip().lower() == "test"
    except Exception:  # noqa: BLE001 - only a note
        return False


# the step's operation, one of SessionState's own: a value it does not know is written, but never read back (state_corrupt). To see appointments is the
# read-only one; it has no workflow, so nothing can be changed in such a step before a place's own cancellation or change is opened
MANAGED = {"cancel": "cancel_appointment", "reschedule": "reschedule_appointment", "view": "search_appointments"}


async def start_manage(request: Request, place_id: str, kind: str, language: str = "ar", *, reference: str | None = None, wanted: str | None = None, when: tuple[str | None, str | None] = (None, None)) -> HandoffLink:
    """D1: a provider-agent session already set to cancel or reschedule, at the phone step of the engine's own flow. ``reference``: the booking number the
    patient gave (it opens nothing before the code; it only says which of the mobile's own appointments is meant). ``wanted``: "lab" or "doctor"."""
    provider = await load_provider(request, place_id, "any")
    if provider is None:
        logger.warning("global_manage_refused reason=provider_not_eligible")
        raise TurnRefused(status_code=409, detail="This place cannot take the request here right now.")
    agent = await provider_agent(request, provider)
    session_id = f"gm-{uuid4().hex}"
    state = await agent.state_store.get_or_create(session_id=session_id, tenant_id=provider.tenant_key, channel=channel_of(request))
    state.language = "en" if language == "en" else "ar"
    state.operation_type = MANAGED[kind]
    state.stage = f"awaiting_{kind}_national_id"           # the engine's name for its phone step
    state.appointment_reference, state.wanted_kind = reference, wanted
    if kind == "reschedule":                               # the new time asked for with the wish: the step uses it once the appointment is known
        state.pending_operation_entities.update({name: value for name, value in zip(("date_text", "time_text"), when) if value})
    state.handoff_source = "global"
    state.booking_writes_allowed = False                   # this session never creates an appointment
    state.global_booking_allowed = False
    await agent.state_store.save(state)
    logger.info("global_manage_started kind=%s", kind)
    return HandoffLink(ticket_id=uuid4(), provider_id=str(provider.id), provider_session_id=session_id, operation=kind,
                       started_at=time.time(), booking_type="lab" if provider.org_type in LAB_TYPES else "doctor")


async def start(request: Request, ticket: HandoffTicket) -> HandoffLink:
    """A new provider-agent session for the redeemed ticket, pre-filled at the National ID step (writes blocked unless Stage 3H)."""
    booking = handoff_booking_enabled()
    if ticket.booking_type == "lab" and not booking:
        # L-3: a laboratory time is handed over ONLY with booking allowed (the 3H gate); there is no 3G "hold" for a laboratory
        logger.warning("global_handoff_refused reason=lab_booking_not_enabled")
        raise TurnRefused(status_code=409, detail="Laboratory times cannot be booked from here right now.")
    provider = await load_provider(request, ticket.provider_id, ticket.booking_type)
    if provider is None:
        logger.warning("global_handoff_refused reason=provider_not_eligible")
        raise TurnRefused(status_code=409, detail="This place cannot take the booking here right now.")
    agent = await provider_agent(request, provider)
    session_id = f"gh-{uuid4().hex}"
    state = await agent.state_store.get_or_create(session_id=session_id, tenant_id=provider.tenant_key, channel=channel_of(request))
    await _patient_of_before(request, ticket, agent, state)
    prefill_booking_state(state, ticket, booking_allowed=booking)
    await agent.state_store.save(state)
    logger.info("global_handoff_started kind=%s stage=%s booking=%s", ticket.booking_type, state.stage, "on" if booking else "hold")
    return HandoffLink(ticket_id=ticket.ticket_id, provider_id=ticket.provider_id, provider_session_id=session_id,
                       slot_id=ticket.slot_id, started_at=time.time(), booking_type=ticket.booking_type)


# What the patient gave and proved for a booking they left before it was made. It goes to the next booking of the SAME conversation at the
# SAME place only: another place gets nothing (a credential belongs to one provider, and a name may come from that provider's file).
_PATIENT = ("national_id", "patient_id", "patient_name", "phone", "phone_confirmed", "verified_phone", "patient_credential",
            "patient_credential_expires_at", "patient_credential_operations", "verified_profile_language", "pending_write")


async def keep_patient(request: Request, global_session_id: str, link: HandoffLink) -> None:
    """The step was left with nothing written: the next booking of this conversation at this place may take over what was proved."""
    await ticket_store(request).remember_left(global_session_id, link.provider_id, link.provider_session_id)


async def proven_phone(request: Request, global_session_id: str, provider_id: str) -> str | None:
    """The mobile this conversation proved at this place (never shown): a cancellation sends its own code to it without asking for it again."""
    left = await ticket_store(request).left_at(global_session_id, provider_id)
    provider = await load_provider(request, provider_id, "any") if left else None
    if provider is None:
        return None
    before = await (await provider_agent(request, provider)).state_store.get(left)
    if before is None or before.tenant_id != provider.tenant_key or before.handoff_source != "global" or before.verified_phone != before.phone:
        return None
    return before.phone


async def _patient_of_before(request: Request, ticket: HandoffTicket, agent, state) -> None:
    left = await ticket_store(request).take_left(ticket.global_session_id, ticket.provider_id)
    before = await agent.state_store.get(left) if left else None
    if before is None or before.tenant_id != state.tenant_id or before.handoff_source != "global":
        return
    for name in _PATIENT:
        setattr(state, name, getattr(before, name))
    await agent.state_store.clear(left)


async def operations(request: Request, link: HandoffLink):
    """The open step's place: its own MCP session and its own store, checked again at every message; None when it may not take it."""
    from medmind.engine.operations.runner import Operations

    managing = link.operation != "book"
    provider = await load_provider(request, link.provider_id, "any" if managing else link.booking_type)
    if provider is None:
        logger.warning("global_operation_refused reason=provider_not_eligible")
        return None
    if (link.booking_type == "lab" or managing) and not handoff_booking_enabled():
        logger.warning("global_operation_refused reason=not_enabled")
        return None
    agent = await provider_agent(request, provider)
    return Operations(tenant_id=provider.tenant_key, tools=agent.tools, state_store=agent.state_store, whose=_whose(request, provider))
