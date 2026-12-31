import asyncio
import logging

from app.core import log_privacy

log_privacy.install()

from mcp_server.request_context import bind_patient_credential
from mcp_server.discovery_filters import public_filters
from mcp_server.tools.patient_bookings import (
    cancel_my_booking as cancel_my_booking_impl,
    confirm_patient_booking as confirm_patient_booking_impl,
    confirm_patient_lab_booking as confirm_patient_lab_booking_impl,
    get_verified_patient_profile as get_verified_patient_profile_impl,
    list_my_bookings as list_my_bookings_impl,
    reschedule_my_booking as reschedule_my_booking_impl,
)
from mcp_server.tools.consultations import (
    get_my_consultation_status as get_my_consultation_status_impl,
    start_consultation_verification as start_consultation_verification_impl,
)
from mcp_server.tools.verification import (
    confirm_patient_verification as confirm_patient_verification_impl,
    revoke_patient_verification as revoke_patient_verification_impl,
    start_patient_verification as start_patient_verification_impl,
)
import re
import time

from datetime import date, time as dt_time
from mcp_server.tools.public_discovery import (
    search_global_doctor_slots as search_global_doctor_slots_impl,
)

from typing import (
    AsyncIterator,
    Literal,
)
from mcp_server.tools.public_discovery import (
    list_global_providers as list_global_providers_impl,
)
from mcp_server.tools.public_discovery import (
    search_global_doctors as search_global_doctors_impl,
)
from mcp.server.transport_security import TransportSecuritySettings
from mcp_server.tools.catalog import (
    get_working_hours as get_working_hours_impl,
)
from mcp_server.ids import EntityId
from mcp_server.tools.public_discovery import (
    search_global_services as search_global_services_impl,
)
from mcp_server.tools.public_discovery import (
    search_global_lab_slots as search_global_lab_slots_impl,
)
from mcp_server.tools.public_discovery import (
    list_global_provider_branches as list_global_provider_branches_impl,
)
from mcp.server.fastmcp import (
    Context,
    FastMCP,
)

from mcp_server.tools.appointments import (
    cancel_booking as cancel_booking_impl,
    create_booking as create_booking_impl,
    lookup_booking as lookup_booking_impl,
    reschedule_booking as reschedule_booking_impl,
    search_patient_bookings as search_patient_bookings_impl,

)

from mcp_server.tools.catalog import (
    get_provider_info as get_provider_info_impl,
    list_available_slots as list_available_slots_impl,
    list_doctors as list_doctors_impl,
    list_services as list_services_impl,
    list_specialties as list_specialties_impl,
)

from mcp_server.tools.patients import (
    lookup_patient as lookup_patient_impl,
    resolve_patient as resolve_patient_impl,
    update_patient_profile
        as update_patient_profile_impl,
)

from contextlib import (
    asynccontextmanager,
)
from mcp_server.backend_client import (
    backend_client,
)
logger = logging.getLogger(
    "uvicorn.error"
)

# The lifespan runs once per MCP SESSION, and a client such as the MCP adapter opens a new session for every tool call. The backend client is
# shared by all sessions, so it is started by the first session in use and closed only when the LAST one ends. Closing it whenever any session
# ended broke the calls of the sessions still running ("BackendClient has not been started", "the client has been closed").
_lifespan_users = 0
_lifespan_lock: asyncio.Lock | None = None
_lifespan_lock_loop = None


def _the_lifespan_lock() -> asyncio.Lock:
    """One lock per event loop (a lock is bound to the loop that first waits on it; the server has one loop, tests have many)."""
    global _lifespan_lock, _lifespan_lock_loop

    loop = asyncio.get_running_loop()

    if _lifespan_lock is None or _lifespan_lock_loop is not loop:
        _lifespan_lock = asyncio.Lock()
        _lifespan_lock_loop = loop

    return _lifespan_lock


@asynccontextmanager
async def mcp_lifespan(
    server: FastMCP,
) -> AsyncIterator[dict]:

    global _lifespan_users

    async with _the_lifespan_lock():

        _lifespan_users += 1

        try:

            await (
                backend_client.start()
            )

            if _lifespan_users == 1:

                await (
                    backend_client.warmup()
                )

        except BaseException:

            _lifespan_users -= 1
            raise

    try:

        yield {}

    finally:

        async with _the_lifespan_lock():

            _lifespan_users -= 1

            if _lifespan_users == 0:

                await (
                    backend_client.close()
                )

mcp = FastMCP(
    "MedMind Booking MCP",
    host="127.0.0.1",
    port=9000,
    lifespan=mcp_lifespan,
    transport_security=TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[
            "127.0.0.1:*",
            "localhost:*",
            "host.docker.internal:*",
        ],
        allowed_origins=[
            "http://127.0.0.1:*",
            "http://localhost:*",
            "http://host.docker.internal:*",
        ],
    ),
)

TENANT_PATTERN = re.compile(
    r"^[A-Za-z0-9]"
    r"[A-Za-z0-9._-]{0,63}$"
)


def _require_request_tenant_id(
    context: Context,
    patient_credential: str | None = None,
) -> str:
    """
    Extract the tenant identity from the current
    Streamable HTTP MCP request.

    Fail closed:
    MCP tools must never silently fall back
    to a global/default tenant.
    """

    request_context = (
        context.request_context
    )

    request = getattr(
        request_context,
        "request",
        None,
    )

    if request is None:

        raise RuntimeError(
            "MCP request does not contain "
            "HTTP request context."
        )

    headers = getattr(
        request,
        "headers",
        None,
    )

    if headers is None:

        raise RuntimeError(
            "MCP request does not contain "
            "HTTP headers."
        )

    # A repeated identity header is refused here as well (the HTTP guard is a pass-through when authentication is disabled).
    get_list = getattr(headers, "getlist", None)

    if get_list is not None:

        for name in ("x-tenant-id", "x-patient-credential"):

            if len(get_list(name)) > 1:

                raise RuntimeError(
                    "Repeated identity header "
                    "on MCP request."
                )

    raw_tenant_id = (
        headers.get(
            "x-tenant-id"
        )
    )

    if not raw_tenant_id:

        raise RuntimeError(
            "Missing X-Tenant-ID on MCP request."
        )

    tenant_id = (
        str(
            raw_tenant_id
        )
        .strip()
    )

    if not TENANT_PATTERN.fullmatch(
        tenant_id
    ):

        raise RuntimeError(
            "Invalid X-Tenant-ID "
            "on MCP request."
        )

    # F2: the verified-patient credential of THIS request (or none). Bound again on every call, so it never leaks to another request.
    # the argument (set by the agent's own code) wins; the header is the fallback
    bind_patient_credential(
        patient_credential
        or headers.get(
            "x-patient-credential"
        )
    )

    return tenant_id


def _request_tenant_id(
    context: Context,
) -> str | None:
    """
    Read X-Tenant-ID from the current
    Streamable HTTP MCP request.

    Diagnostic only for now.
    """

    request_context = (
        context.request_context
    )

    request = getattr(
        request_context,
        "request",
        None,
    )

    if request is None:

        return None

    headers = getattr(
        request,
        "headers",
        None,
    )

    if headers is None:

        return None

    tenant_id = (
        headers.get(
            "x-tenant-id"
        )
        or
        headers.get(
            "X-Tenant-ID"
        )
    )

    if not tenant_id:

        return None

    return str(
        tenant_id
    ).strip()


@mcp.tool()
async def get_provider_info(
    context: Context,
):
    """
    Get the current healthcare provider details.
    """

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    return await get_provider_info_impl(
        tenant_id=tenant_id
    )


@mcp.tool()
async def resolve_patient(
    context: Context,
    *,
    patient_credential: str | None = None,
    national_id: str,
    patient_name: str,
    phone: str,
    channel: Literal[
        "web",
        "mobile",
        "voice",
        "whatsapp",
    ],
    preferred_language: Literal[
        "ar",
        "en",
    ] = "ar",
):
    """
    Resolve or create a patient before booking.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await resolve_patient_impl(
        tenant_id=tenant_id,

        national_id=national_id,

        patient_name=(
            patient_name
        ),

        phone=phone,

        preferred_language=(
            preferred_language
        ),

        channel=channel,
    )

@mcp.tool()
async def lookup_patient(
    context: Context,
    *,
    patient_credential: str | None = None,
    national_id: str,
    language: Literal[
        "ar",
        "en",
    ] = "ar",
):
    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await lookup_patient_impl(
        tenant_id=tenant_id,
        national_id=national_id,
        language=language,
    )  

@mcp.tool()
async def list_specialties(
    context: Context,
):
    """
    List medical specialties
    for the current healthcare provider.
    """

    total_started_at = (
        time.perf_counter()
    )

    tenant_started_at = (
        time.perf_counter()
    )

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    tenant_ms = (
        (
            time.perf_counter()
            - tenant_started_at
        )
        * 1000
    )

    impl_started_at = (
        time.perf_counter()
    )

    result = await (
        list_specialties_impl(
            tenant_id=tenant_id,
        )
    )

    impl_ms = (
        (
            time.perf_counter()
            - impl_started_at
        )
        * 1000
    )

    total_ms = (
        (
            time.perf_counter()
            - total_started_at
        )
        * 1000
    )

    logger.info(
        "mcp_server_tool_timing "
        "tool=list_specialties "
        "tenant_ms=%.2f "
        "impl_ms=%.2f "
        "total_ms=%.2f",
        tenant_ms,
        impl_ms,
        total_ms,
    )

    return result


@mcp.tool()
async def list_doctors(
    context: Context,
    specialty_id: EntityId | None = None,
    branch_id: EntityId | None = None,
    limit: int = 100,
):
    """
    List doctors for the current provider.
    """

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    return await list_doctors_impl(
        tenant_id=tenant_id,

        specialty_id=(
            specialty_id
        ),

        branch_id=(
            branch_id
        ),

        limit=limit,
    )

@mcp.tool()
async def get_working_hours(
    context: Context,
    doctor_id: EntityId | None = None,
    branch_id: EntityId | None = None,
    day_of_week: int | None = None,
):
    """
    List active doctor working hours
    for the current healthcare provider.

    Optional filters:
    - doctor_id
    - branch_id
    - day_of_week

    Weekday convention:
    Monday = 0
    ...
    Sunday = 6
    """

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    return await get_working_hours_impl(
        tenant_id=tenant_id,
        doctor_id=doctor_id,
        branch_id=branch_id,
        day_of_week=day_of_week,
    )


@mcp.tool()
async def list_services(
    context: Context,
    service_type: str | None = None,
    doctor_id: EntityId | None = None,
    limit: int = 100,
):
    """
    List active healthcare services.

    Can filter services by doctor so the
    booking agent receives only services
    that the selected doctor can provide.
    """

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    return await list_services_impl(
        tenant_id=tenant_id,
        service_type=service_type,
        doctor_id=doctor_id,
        limit=limit,
    )


@mcp.tool()
async def list_available_slots(
    context: Context,
    slot_date: date,
    doctor_id: EntityId | None = None,
    branch_id: EntityId | None = None,
    limit: int = 100,
):
    """
    List available appointment slots.
    """

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    return await list_available_slots_impl(
        tenant_id=tenant_id,

        slot_date=slot_date,

        doctor_id=doctor_id,

        branch_id=branch_id,

        limit=limit,
    )

@mcp.tool()
async def create_booking(
    context: Context,
    *,
    patient_credential: str | None = None,
    national_id: str,
    slot_id: EntityId,
    service_id: EntityId,
    idempotency_key: str,
    channel: Literal[
        "web",
        "mobile",
        "voice",
        "whatsapp",
    ], 
    notes: str | None = None,
    session_reference: str | None = None,
):
    """
    Create a healthcare appointment.

    Reuse idempotency_key for retries
    of the same logical write.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await create_booking_impl(
        tenant_id=tenant_id,

        national_id=national_id,

        slot_id=slot_id,

        service_id=service_id,

        idempotency_key=(
            idempotency_key
        ),

        channel=channel,

        notes=notes,

        session_reference=(
            session_reference
        ),
    )

@mcp.tool()
async def search_patient_bookings(
    context: Context,
    *,
    patient_credential: str | None = None,
    national_id: str,
    include_cancelled: bool = False,
    future_only: bool = False,
    limit: int = 20,
):
    """
    List appointments belonging to a patient.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await search_patient_bookings_impl(
        tenant_id=tenant_id,

        national_id=national_id,

        include_cancelled=(
            include_cancelled
        ),

        future_only=future_only,

        limit=limit,
    )


@mcp.tool()
async def lookup_booking(
    context: Context,
    *,
    patient_credential: str | None = None,
    national_id: str,
    appointment_reference: str,
):
    """
    Secure appointment lookup.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await lookup_booking_impl(
        tenant_id=tenant_id,

        national_id=national_id,

        appointment_reference=(
            appointment_reference
        ),
    )


@mcp.tool()
async def cancel_booking(
    context: Context,
    *,
    patient_credential: str | None = None,
    national_id: str,
    appointment_reference: str,
    idempotency_key: str,
    reason: str | None = None,
    session_reference: str | None = None,
):
    """
    Cancel an appointment.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await cancel_booking_impl(
        tenant_id=tenant_id,

        national_id=national_id,

        appointment_reference=(
            appointment_reference
        ),

        idempotency_key=(
            idempotency_key
        ),

        reason=reason,

        session_reference=(
            session_reference
        ),
    )


@mcp.tool()
async def reschedule_booking(
    context: Context,
    *,
    patient_credential: str | None = None,
    national_id: str,
    appointment_reference: str,
    new_slot_id: EntityId,
    idempotency_key: str,
    reason: str | None = None,
    session_reference: str | None = None,
):
    """
    Reschedule an appointment.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await reschedule_booking_impl(
        tenant_id=tenant_id,

        national_id=national_id,

        appointment_reference=(
            appointment_reference
        ),

        new_slot_id=new_slot_id,

        idempotency_key=(
            idempotency_key
        ),

        reason=reason,

        session_reference=(
            session_reference
        ),
    )


@mcp.tool()
async def start_patient_verification(
    context: Context,
    phone: str,
    intent: Literal[
        "book",
        "manage",
        "cancel",
        "reschedule",
    ],
    channel: Literal[
        "whatsapp",
        "sms",
    ] = "whatsapp",
    language: Literal[
        "ar",
        "en",
    ] = "ar",
):
    """
    Send a one-time code to a PHONE. A code proves control of that phone, nothing more.
    intent=book: the phone being registered for a new booking.
    intent=manage: a phone tied to an existing appointment; a code is sent only if one really is. The answer is the same either way.
    intent=cancel / reschedule: as manage, for that one operation only.
    """

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    return await start_patient_verification_impl(
        tenant_id=tenant_id,
        phone=phone,
        intent=intent,
        channel=channel,
        language=language,
    )


@mcp.tool()
async def confirm_patient_booking(
    context: Context,
    *,
    patient_credential: str | None = None,
    national_id: str,
    patient_name: str,
    phone: str,
    slot_id: EntityId,
    service_id: EntityId,
    idempotency_key: str,
    channel: Literal[
        "web",
        "mobile",
        "voice",
        "whatsapp",
    ],
    preferred_language: Literal[
        "ar",
        "en",
    ] = "ar",
    notes: str | None = None,
):
    """
    Confirm a new booking. Needs the verified-phone credential for THIS phone.
    The national ID is a claim typed for the new booking; it authorizes nothing.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await confirm_patient_booking_impl(
        tenant_id=tenant_id,
        national_id=national_id,
        patient_name=patient_name,
        phone=phone,
        slot_id=slot_id,
        service_id=service_id,
        idempotency_key=idempotency_key,
        channel=channel,
        preferred_language=preferred_language,
        notes=notes,
    )


@mcp.tool()
async def confirm_patient_lab_booking(
    context: Context,
    *,
    patient_credential: str | None = None,
    national_id: str,
    patient_name: str,
    phone: str,
    lab_slot_id: EntityId,
    service_ids: list[EntityId],
    idempotency_key: str,
    channel: Literal[
        "web",
        "mobile",
        "voice",
        "whatsapp",
    ],
    preferred_language: Literal[
        "ar",
        "en",
    ] = "ar",
    notes: str | None = None,
):
    """
    L-2: confirm ONE laboratory time with its tests. Needs the verified-phone credential for THIS phone.
    The national ID is a claim typed for the new booking; it authorizes nothing.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await confirm_patient_lab_booking_impl(
        tenant_id=tenant_id,
        national_id=national_id,
        patient_name=patient_name,
        phone=phone,
        lab_slot_id=lab_slot_id,
        service_ids=service_ids,
        idempotency_key=idempotency_key,
        channel=channel,
        preferred_language=preferred_language,
        notes=notes,
    )


@mcp.tool()
async def get_verified_patient_profile(
    context: Context,
    *,
    patient_credential: str | None = None,
    phone: str,
    national_id: str,
):
    """
    p45: the display name and preferred language the caller may reuse. Needs the verified-phone BOOK credential for THIS phone.
    A match only for the national ID's own active record whose stored phone is this phone, with a profile at this provider; the same
    shape ({match: false}) for every other case. A national ID alone opens nothing.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await get_verified_patient_profile_impl(
        tenant_id=tenant_id,
        phone=phone,
        national_id=national_id,
    )


@mcp.tool()
async def list_my_bookings(
    context: Context,
    *,
    patient_credential: str | None = None,
    phone: str,
    language: Literal[
        "ar",
        "en",
    ] = "ar",
    limit: int = 10,
):
    """
    List the upcoming appointments tied to the verified phone (and only those).
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await list_my_bookings_impl(
        tenant_id=tenant_id,
        phone=phone,
        language=language,
        limit=limit,
    )


@mcp.tool()
async def cancel_my_booking(
    context: Context,
    *,
    patient_credential: str | None = None,
    phone: str,
    appointment_reference: str,
    idempotency_key: str,
    reason: str | None = None,
):
    """
    Cancel an appointment tied to the verified phone.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await cancel_my_booking_impl(
        tenant_id=tenant_id,
        phone=phone,
        appointment_reference=appointment_reference,
        idempotency_key=idempotency_key,
        reason=reason,
    )


@mcp.tool()
async def reschedule_my_booking(
    context: Context,
    *,
    patient_credential: str | None = None,
    phone: str,
    appointment_reference: str,
    new_slot_id: EntityId,
    idempotency_key: str,
    reason: str | None = None,
):
    """
    Reschedule an appointment tied to the verified phone.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await reschedule_my_booking_impl(
        tenant_id=tenant_id,
        phone=phone,
        appointment_reference=appointment_reference,
        new_slot_id=new_slot_id,
        idempotency_key=idempotency_key,
        reason=reason,
    )


@mcp.tool()
async def confirm_patient_verification(
    context: Context,
    challenge_id: EntityId,
    code: str,
):
    """
    Exchange the code the patient typed or spoke for a short-lived patient credential.
    The credential is for the agent runtime only: never show it to the model or the patient.
    """

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    return await confirm_patient_verification_impl(
        tenant_id=tenant_id,
        challenge_id=challenge_id,
        code=code,
    )


@mcp.tool()
async def revoke_patient_verification(
    context: Context,
    challenge_id: EntityId,
):
    """
    Revoke a verification challenge and the credential it produced.
    """

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    return await revoke_patient_verification_impl(
        tenant_id=tenant_id,
        challenge_id=challenge_id,
    )


@mcp.tool()
async def start_consultation_verification(
    context: Context,
    phone: str,
    channel: Literal[
        "whatsapp",
        "sms",
    ] = "whatsapp",
    language: Literal[
        "ar",
        "en",
    ] = "ar",
):
    """
    Send a one-time code to the phone of an online appointment, so the patient can ask about the online consultation.
    Confirm it with confirm_patient_verification. The credential is for the patient's own consultation only:
    it cannot book, view, cancel or reschedule anything. The answer is the same whether or not the phone is known.
    """

    tenant_id = (
        _require_request_tenant_id(
            context
        )
    )

    return await start_consultation_verification_impl(
        tenant_id=tenant_id,
        phone=phone,
        channel=channel,
        language=language,
    )


@mcp.tool()
async def get_my_consultation_status(
    context: Context,
    *,
    patient_credential: str | None = None,
    consultation_id: EntityId,
):
    """
    Whether the verified patient's own online consultation is open, and who has consented to the recording.
    Needs the credential of start_consultation_verification. Status only: no transcript, no note, no medical data.
    Consent can only be given or withdrawn by the patient on the consultation page, never by an agent.
    """

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    return await get_my_consultation_status_impl(
        tenant_id=tenant_id,
        consultation_id=consultation_id,
    )


@mcp.tool()
async def list_global_providers(
    org_type: Literal[
        "clinic",
        "hospital",
        "medical_center",
        "diagnostic_lab",
    ],
    limit: int = 20,
    sector_type: Literal["public", "private"] | None = None,
    location: str | None = None,
):
    """
    Search publicly listed healthcare providers.

    Optional sector_type (public or private) and location
    (governorate, district or city) narrow the search.

    Public discovery only.
    No patient or booking operations.
    """

    return await list_global_providers_impl(
        org_type=org_type,
        limit=limit,
        **public_filters(sector_type, location),
    )


@mcp.tool()
async def update_patient_profile(
    context: Context,
    *,
    patient_credential: str | None = None,

    patient_id: EntityId,

    channel: Literal[
        "web",
        "mobile",
        "voice",
        "whatsapp",
    ],

    language: Literal[
        "ar",
        "en",
    ],

    patient_name: str | None = None,

    phone: str | None = None,
):

    tenant_id = (
        _require_request_tenant_id(
            context,
            patient_credential=patient_credential,
        )
    )

    if (
        patient_name is None
        and
        phone is None
    ):

        raise ValueError(
            "At least one patient field "
            "must be provided."
        )

    return await (
        update_patient_profile_impl(
            tenant_id=
                tenant_id,

            patient_id=
                patient_id,

            patient_name=
                patient_name,

            phone=
                phone,

            language=
                language,

            channel=
                channel,
        )
    ) 

@mcp.tool()
async def search_global_lab_slots(
    provider_id: EntityId,
    branch_id: EntityId,
    slot_date: date,
    limit: int = 20,
):
    """
    Read-only laboratory availability: the times with a free place at
    ONE branch of a verified public laboratory on one day.

    Ids and times only. Public data only.
    Does not reserve or create appointments.
    """
    return await search_global_lab_slots_impl(
        provider_id=provider_id,
        branch_id=branch_id,
        slot_date=slot_date,
        limit=limit,
    )


@mcp.tool()
async def list_global_provider_branches(
    provider_id: EntityId,
):
    """
    List the active branches of one verified
    public provider (ids, names, governorate).

    Public data only.
    No patient or booking operations.
    Does not return booking availability.
    """
    return await list_global_provider_branches_impl(
        provider_id=provider_id,
    )


@mcp.tool()
async def search_global_services(
    query: str | None = None,
    limit: int = 20,
    sector_type: Literal["public", "private"] | None = None,
    location: str | None = None,
    provider_id: EntityId | None = None,
):
    """
    Search public healthcare services
    across verified providers.

    provider_id (optional) keeps the search inside one
    verified provider; with it the query may be left out.

    Public data only.
    Does not return booking availability.
    """
    return await search_global_services_impl(
        query=query,
        limit=limit,
        **public_filters(sector_type, location),
        **(
            {"provider_id": provider_id}
            if provider_id is not None
            else {}
        ),
    )  

@mcp.tool()
async def search_global_doctors(
    specialty: str | None = None,
    doctor_name: str | None = None,
    service_query: str | None = None,
    limit: int = 20,
    sector_type: Literal["public", "private"] | None = None,
    location: str | None = None,
    provider_id: EntityId | None = None,
):
    """
    Search verified doctors across healthcare providers.

    Returns public doctor, specialty, service and
    branch information.

    provider_id (optional) keeps the search inside one
    verified provider.

    No patient data.
    No tenant-scoped operations.
    No appointment creation.
    No availability guarantees.
    """

    return await search_global_doctors_impl(
        specialty=specialty,
        doctor_name=doctor_name,
        service_query=service_query,
        limit=limit,
        **public_filters(sector_type, location),
        **(
            {"provider_id": provider_id}
            if provider_id is not None
            else {}
        ),
    )    

@mcp.tool()
async def search_global_doctor_slots(
    provider_id: EntityId,
    doctor_id: EntityId,
    branch_id: EntityId,
    service_id: EntityId,
    slot_date: date,
    start_from: dt_time | None = None,
    start_until: dt_time | None = None,
    limit: int = 20,
    consultation_mode: Literal["in_person", "online"] | None = None,
):
    """
    Read-only global doctor availability.

    Returns publicly available slot snapshots, each with its visit mode (in_person / online).
    consultation_mode keeps only that visit mode; a slot with no stored mode is in person.
    Does not reserve or create appointments.
    """

    return await search_global_doctor_slots_impl(
        provider_id=provider_id,
        doctor_id=doctor_id,
        branch_id=branch_id,
        service_id=service_id,
        slot_date=slot_date,
        start_from=start_from,
        start_until=start_until,
        limit=limit,
        consultation_mode=consultation_mode,
    )

if __name__ == "__main__":

    # P2-05: never start the HTTP transport without the authentication guard.
    from mcp_server.secure_http import (
        run_secure_http,
    )

    run_secure_http()
