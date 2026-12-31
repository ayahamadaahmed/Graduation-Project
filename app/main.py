from __future__ import annotations
import os

from app.core import log_privacy

log_privacy.install()          # before anything else can log

from dotenv import (
  load_dotenv,
)
from app.api.routers import (
    staff_patients,
)
from medmind import privacy
from medmind.models import defaults as model_defaults
from medmind.llm_factory import build_chat_model, build_qwen_http_client, start_keepalive, warm_chat_model
from app.api.routers import global_ai
from app.api.routers import ai_channel
import httpx
from app.api.routers import auth
import logging
import time

from contextlib import (
    asynccontextmanager,
)
from app.db.session import (
    warm_db_pool,
)
from app.db.warm_reads import start_warm_reads
from fastapi import (
    FastAPI,
    Request,
)
from medmind.core.mcp_access import close_global_mcp
from medmind.state.store import (
    StateUnavailable,
    build_state_store,
)

from medmind.state.conversation import (
    build_conversation_memory,
)
from fastapi.responses import (
    JSONResponse,
)
import asyncio

from app.integrations.diagnostic_agent_client import (
    DiagnosticAgentClient,
)

from sqlalchemy.exc import (
    SQLAlchemyError,
)

from app.api.routers import patient_verification
from app.api.routers import patient_bookings
from app.api.routers import platform as platform_router
from app.api.routers import branch_admin
from app.api.routers import staff_admin
from app.api.routers import catalog_admin
from app.api.routers import staff_access_admin
from app.api.routers import staff_availability
from app.api.routers import staff_ehr
from app.api.routers import staff_diagnostics
from app.api.routers import diagnostic_analysis
from app.api.routers import diagnostic_chat
from app.api.routers import ai_escalations
from app.api.routers import staff_sessions
from app.api.routers import booking_analytics
from app.api.routers import staff_day_list
from app.api.routers import care_relationships, staff_clinical_agents, staff_clinical_notes
from app.api.routers import staff_consultation_sessions
from app.api.routers import consultation_room, consultation_ui
from app.api.routers import (
    admin_working_hours,
    appointments,
    catalog,
    health,
    patients,
    post_call,
    public_catalog,
    medmind_ai,
    diagnostics,
)
from medmind.response_verbalizer import (
    QwenResponseVerbalizer,
)
from app.core.config import (
    get_settings,
)

from app.services.medmind_registry import (
    MedMindServiceRegistry,
)

from medmind.understanding.qwen_tool_planner import (
    QwenToolPlanner,
)

from medmind.understanding.planner import (
    ProviderPlanner,
)
from rag_agent import lifecycle as medical_rag
# ============================================================
# LOGGER
# ============================================================

logger = logging.getLogger(
    "uvicorn.error"
)


# ============================================================
# SETTINGS
# ============================================================

settings = get_settings()

from app.api.trust import get_trust_policy  # noqa: E402  (P2-06)
from app.security.route_guard import (  # noqa: E402
    RouteGuardMiddleware,
    assert_registry_complete,
)
from app.security.startup_checks import (  # noqa: E402
    assert_security_settings,
)


# ============================================================
# APPLICATION LIFESPAN
# ============================================================

@asynccontextmanager
async def lifespan(
    app: FastAPI,
):

    startup_started = (
        time.perf_counter()
    )

    # The deployment's environment variables win; .env only fills what is not set.
    load_dotenv(
        override=False
    )
    privacy.disable_external_tracing()

    # P2-06: refuse to start on an unsafe security configuration or an unclassified route (fail closed).
    assert_security_settings(
        get_settings()
    )

    assert_registry_complete(
        app
    )

    # ========================================================
    # DATABASE POOL WARM-UP
    # ========================================================

    db_warmup_started = (
        time.perf_counter()
    )

    warm_db_pool()

    db_warmup_ms = (
        (
            time.perf_counter()
            - db_warmup_started
        )
        * 1000
    )

    logger.info(
        "database_pool_warmup "
        "total_ms=%.2f "
        "status=success",
        db_warmup_ms,
    )
    start_warm_reads()          # beside the start: the patient searches are prepared in SQL Server before a patient waits for them

    model_started = (
        time.perf_counter()
    )

    model_name = os.getenv(
        "OPENAI_MODEL",
        model_defaults.OPENAI_MODEL,
    )

    # ========================================================
    # SHARED GPT MODEL
    #
    # Used by the existing MedMind LLM paths and remains
    # available as the final legacy safety layer.
    # ========================================================

    shared_model = build_chat_model(
        model_name,
        timeout=60,
    )


    # ========================================================
    # QWEN PRIMARY PLANNER
    # ========================================================

    groq_api_key = os.getenv(
        "GROQ_API_KEY"
    )

    if not groq_api_key:
        raise RuntimeError(
            "GROQ_API_KEY is required for "
            "the Qwen primary planner."
        )

    qwen_planner_model = os.getenv(
        "QWEN_PLANNER_MODEL",
        model_defaults.QWEN_PLANNER_MODEL,
    )

    qwen_service_tier = os.getenv(
        "QWEN_SERVICE_TIER",
        "on_demand",
    ).strip().lower()

    qwen_planner_timeout = float(
        os.getenv(
            "QWEN_PLANNER_TIMEOUT",
            "3",
        )
    )

    qwen_planner_max_tokens = int(
        os.getenv(
            "QWEN_PLANNER_MAX_TOKENS",
            "160",
        )
    )

    async def qwen_http_request_hook(
        request: httpx.Request,
    ) -> None:
        request.extensions[
            "medmind_started_at"
        ] = time.perf_counter()


    async def qwen_http_response_hook(
        response: httpx.Response,
    ) -> None:
        started_at = response.request.extensions.get(
            "medmind_started_at"
        )

        if started_at is None:
            return

        headers_ms = (
            time.perf_counter() - started_at
        ) * 1000

        logger.info(
            "qwen_http_timing "
            "method=%s "
            "path=%s "
            "headers_ms=%.2f "
            "status_code=%s",
            response.request.method,
            response.request.url.path,
            headers_ms,
            response.status_code,
        )

    # the privacy filter sits in the client: no patient identifier leaves in a planner or reply request
    # one reused connection: long keep-alive, short connect timeout with a connect retry (QWEN_CONNECT_TIMEOUT, QWEN_CONNECT_RETRIES,
    # QWEN_KEEPALIVE_EXPIRY), kept warm every QWEN_KEEPALIVE_SECONDS
    qwen_http_client = build_qwen_http_client(
        timeout=qwen_planner_timeout,
        event_hooks={
            "request": [
                qwen_http_request_hook,
            ],
            "response": [
                qwen_http_response_hook,
            ],
        },
    )

    qwen_planner = QwenToolPlanner(
        api_key=groq_api_key,
        model=qwen_planner_model,
        timeout=qwen_planner_timeout,
        max_tokens=qwen_planner_max_tokens,
        http_client=qwen_http_client,
        service_tier=qwen_service_tier,
        keepalive_seconds=float(os.getenv("QWEN_KEEPALIVE_SECONDS", "25")),
    )

    await qwen_planner.warmup()

    # ========================================================
    # SHARED RESPONSE VERBALIZER
    # ========================================================

    response_verbalizer = (
        QwenResponseVerbalizer(
            client=qwen_planner.client,
            model=qwen_planner.model,
            service_tier=(
                qwen_planner.service_tier
            ),
            timeout_seconds=float(
                os.getenv(
                    "QWEN_VERBALIZER_TIMEOUT",
                    "0.8",
                )
            ),
            max_tokens=int(
                os.getenv(
                    "QWEN_VERBALIZER_MAX_TOKENS",
                    "100",
                )
            ),
        )
    )

    # ========================================================
    # GPT-4.1 FALLBACK PLANNER
    # ========================================================

    fallback_planner_model_name = os.getenv(
        "PLANNER_FALLBACK_MODEL",
        model_defaults.PLANNER_FALLBACK_MODEL,
    )

    gpt_planner_timeout = float(
        os.getenv(
            "GPT_PLANNER_TIMEOUT",
            "4",
        )
    )

    if gpt_planner_timeout <= 0:
        raise RuntimeError(
            "GPT_PLANNER_TIMEOUT must be greater than zero."
        )

    shared_planner_model = build_chat_model(
        fallback_planner_model_name,
        timeout=gpt_planner_timeout,
        max_retries=0,
    )

    # the fallback connection is opened now and kept open, so a fallback does not pay a handshake (GPT_KEEPALIVE_SECONDS=0 disables)
    async def warm_gpt():
        return await warm_chat_model(shared_planner_model)

    gpt_warmed = await warm_gpt()
    gpt_keepalive_seconds = float(os.getenv("GPT_KEEPALIVE_SECONDS", "25"))
    gpt_keepalive = None
    if gpt_keepalive_seconds > 0:
        gpt_keepalive = start_keepalive(warm_gpt, gpt_keepalive_seconds, "gpt", warmed=bool(gpt_warmed))
    # what actually runs (no secret): the connection lines "model_connection ..." above give each provider's connect/read timeouts
    logger.info(
        "understanding_runtime qwen_model=%s qwen_tier=%s qwen_read_timeout_s=%g gpt_model=%s gpt_read_timeout_s=%g understanding_deadline_s=%s "
        "qwen_keepalive_s=%g gpt_keepalive_s=%g",
        qwen_planner_model, qwen_service_tier, qwen_planner_timeout, fallback_planner_model_name, gpt_planner_timeout,
        os.getenv("UNDERSTANDING_TIMEOUT", "5"), float(os.getenv("QWEN_KEEPALIVE_SECONDS", "25")), gpt_keepalive_seconds)


    # ========================================================
    # PRIMARY + FALLBACK
    # ========================================================

    # Component 7: the same planner (one prompt, Qwen then GPT) as the Global chat; its times are the GLOBAL_PLANNER_* settings
    shared_planner = ProviderPlanner(
        primary=qwen_planner,
        fallback=shared_planner_model,
    )

    model_ms = (
        time.perf_counter()
        - model_started
    ) * 1000

    registry_started = (
        time.perf_counter()
    )

    diagnostic_agent_client = (
        DiagnosticAgentClient()
    )

    registry = MedMindServiceRegistry()

    registry_ms = (
        time.perf_counter()
        - registry_started
    ) * 1000

    # ========================================================
    # APPLICATION STATE
    # ========================================================

    app.state.medmind_diagnostic_agent_client = (
        diagnostic_agent_client
    )

    app.state.medmind_model = shared_model

    app.state.medmind_planner_model = (
        shared_planner_model
    )

    app.state.medmind_planner = (
        shared_planner
    )

    app.state.medmind_qwen_planner = (
        qwen_planner
    )

    app.state.medmind_response_verbalizer = (
        response_verbalizer
    )

    app.state.medmind_registry = registry

    app.state.medmind_global_state_store = build_state_store()
    if await app.state.medmind_global_state_store.health():
        logger.info("medmind_state_store backend=%s status=ready", app.state.medmind_global_state_store.backend)
    else:                                   # every turn answers 503 STATE_UNAVAILABLE until it is back; nothing falls back to memory
        logger.error("medmind_state_store backend=%s status=unavailable", app.state.medmind_global_state_store.backend)

    app.state.medmind_global_memory = build_conversation_memory(
        recent_message_limit=12,
        max_stored_messages=100,
    )

    logger.info(
        "medmind_global_session_initialized"
    )

    # The Medical RAG behind the same chat endpoints, with the same Qwen and GPT clients. MEDMIND_MEDICAL_INFO=off disables its answers;
    # a missing knowledge base, index or embedding model is logged and never stops the Backend or booking.
    app.state.medmind_medical_chat = await medical_rag.start(qwen_planner, shared_planner_model)


    total_ms = (
        time.perf_counter()
        - startup_started
    ) * 1000

    logger.info(
        "medmind_ai_startup_timing "
        "model_ms=%.2f "
        "registry_ms=%.2f "
        "total_ms=%.2f",
        model_ms,
        registry_ms,
        total_ms,
    )


    # ========================================================
    # CONSULTATION AGENT (MedMind online consultations, 2026-12-07)
    # OFF unless CONSULTATION_AGENT_ENABLED=true (the start-up check also needs the room flags and a LiveKit key pair). Any number of workers: a database lease per consultation.
    # ========================================================

    agent_supervisor = None
    if get_settings().consultation_agent_enabled:
        from app.clinical_notes.agent_host import AgentSupervisor
        from app.clinical_notes.db_context import AgentSession

        agent_supervisor = AgentSupervisor(get_settings(), AgentSession)      # its own database login, member of sec_service_actor
        await agent_supervisor.start()
        app.state.agent_supervisor = agent_supervisor
        logger.info("consultation_agent_supervisor status=started")

    # ========================================================
    # APPLICATION READY
    # ========================================================

    yield

    # ========================================================
    # SHUTDOWN
    # ========================================================

    # Folder 08 (WP6): every step is bounded and isolated: one that hangs or fails is logged (type only) and the others still run,
    # so shutdown always ends and every client is closed. Agents first (they hold MCP sessions), shared clients last.
    async def _shutdown_step(name, close, seconds=10.0):
        try:
            await asyncio.wait_for(close(), timeout=seconds)
        except asyncio.TimeoutError:
            logger.error("shutdown_step_timeout step=%s seconds=%.0f", name, seconds)
        except Exception as exc:  # noqa: BLE001 - shutdown goes on
            logger.error("shutdown_step_failed step=%s error_type=%s", name, type(exc).__name__)

    # Folder 09 (verified: two keep-alive tasks were left running after every shutdown and kept warming closed clients):
    # they are stopped FIRST, before the clients they use are closed
    async def _stop_keepalives():
        from medmind.llm_factory import stop_keepalive

        await stop_keepalive(gpt_keepalive)
        await stop_keepalive(getattr(qwen_planner, "_keepalive", None))
        if getattr(qwen_planner, "_keepalive", None) is not None:
            qwen_planner._keepalive = None

    await _shutdown_step("model_keepalives", _stop_keepalives)

    if agent_supervisor is not None:
        await _shutdown_step("agent_supervisor", agent_supervisor.stop)
        app.state.agent_supervisor = None

    await _shutdown_step("medmind_registry", registry.close, 20.0)
    await _shutdown_step("global_mcp_session", close_global_mcp)

    await _shutdown_step("diagnostic_agent_client", diagnostic_agent_client.close)

    await _shutdown_step("qwen_http_client", qwen_http_client.aclose)

    await _shutdown_step("global_state_store", app.state.medmind_global_state_store.close)

    app.state.medmind_registry = None
    app.state.medmind_model = None
    app.state.medmind_planner_model = None
    app.state.medmind_planner = None
    app.state.medmind_qwen_planner = None
    app.state.medmind_response_verbalizer = None
    app.state.medmind_diagnostic_agent_client = None
    app.state.medmind_global_state_store = None
    app.state.medmind_global_memory = None
    await _shutdown_step("medical_rag", medical_rag.stop)      # releases the local index lock
    app.state.medmind_medical_chat = None

# ============================================================
# FASTAPI APP
# ============================================================

app = FastAPI(
    title=settings.app_name,

    version="0.1.0",

    description=(
        "Clean FastAPI backend for the "
        "MedMind healthcare platform."
    ),

    lifespan=lifespan,
)

# P2-06: in enforce mode, routes that are not integrated yet stay disabled (never exposed through the header alone).
app.add_middleware(
    RouteGuardMiddleware,
    policy=get_trust_policy,
)

# Folder 08 (WP7): body size, nesting and list limits of the AI conversation routes, before any JSON is parsed
from app.security.request_limits import AIRequestLimitsMiddleware  # noqa: E402

app.add_middleware(AIRequestLimitsMiddleware)

# Step 3: credentialed CORS ONLY for the exact origins in CORS_ALLOWED_ORIGINS (a frontend on another site). Empty (the default) =
# no CORS middleware at all, exactly as before. Added last, so it is the outermost layer and answers preflight requests itself.
from app.security.allowed_origins import allowed_origins as _allowed_origins  # noqa: E402

if _allowed_origins(settings):
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(_allowed_origins(settings)),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Tenant-ID", "X-Patient-Credential", "Idempotency-Key"],
        max_age=600,
    )


# ============================================================
# DATABASE ERROR HANDLER
# ============================================================

@app.exception_handler(
    SQLAlchemyError
)
async def sqlalchemy_exception_handler(
    request: Request,
    exc: SQLAlchemyError,
) -> JSONResponse:

    return JSONResponse(
        status_code=503,

        content={
            "detail": {
                "code":
                    "DATABASE_ERROR",

                "message":
                    (
                        "The database operation "
                        "could not be completed."
                    ),
            }
        },
    )


@app.exception_handler(StateUnavailable)
async def state_unavailable_handler(request: Request, exc: StateUnavailable) -> JSONResponse:
    """The conversation store (Redis) cannot be reached: nothing was guessed and no workflow step ran."""
    return JSONResponse(status_code=503, content={"detail": {"code": "STATE_UNAVAILABLE",
                                                             "message": "The conversation store is unavailable. Try again shortly."}})


# ============================================================
# LIVE HEALTH
# ============================================================

@app.get(
    "/health/live"
)
def health_live():

    return {
        "status":
            "ok"
    }


# ============================================================
# ROOT
# ============================================================

@app.get(
    "/",
    tags=[
        "root"
    ],
)
def root() -> dict[
    str,
    str,
]:

    return {
        "service":
            settings.app_name,

        "status":
            "running",

        "docs":
            "/docs",
    }


# ============================================================
# ROUTERS
# ============================================================

app.include_router(
    health.router
)

app.include_router(
    catalog.router,
    prefix="/api/v1",
)

app.include_router(
    public_catalog.router,
    prefix="/api/v1",
)

app.include_router(
    admin_working_hours.router,
    prefix="/api/v1",
)

app.include_router(
    patients.router,
    prefix="/api/v1",
)

app.include_router(
    appointments.router,
    prefix="/api/v1",
)

app.include_router(
    patient_verification.router,
    prefix="/api/v1",
)

app.include_router(
    patient_bookings.router,
    prefix="/api/v1",
)

app.include_router(
    platform_router.router,
    prefix="/api/v1",
)

app.include_router(
    branch_admin.router,
    prefix="/api/v1",
)

app.include_router(
    staff_admin.router,
    prefix="/api/v1",
)

app.include_router(
    catalog_admin.router,
    prefix="/api/v1",
)

app.include_router(
    staff_access_admin.router,
    prefix="/api/v1",
)

app.include_router(
    staff_availability.router,
    prefix="/api/v1",
)

app.include_router(
    ai_channel.router,
    prefix="/api/v1",
)

app.include_router(
    global_ai.router,
    prefix="/api/v1",
)

app.include_router(
    medmind_ai.router,
    prefix="/api/v1",
)

app.include_router(
    diagnostics.router,
    prefix="/api/v1",
)

app.include_router(
    post_call.router,
    prefix="/api/v1",
)

app.include_router(
    auth.router,
    prefix="/api/v1",
)

app.include_router(
    staff_patients.router,
    prefix="/api/v1",
)

# Step 1 staff EHR read (2026-11-22): read-only patient records for doctors and lab staff
app.include_router(
    staff_ehr.router,
    prefix="/api/v1",
)

# Folder 20.3: diagnostic analysis - staff (doctor, care relationship) and the chat channel (service credential)
app.include_router(
    staff_diagnostics.router,
    prefix="/api/v1",
)

app.include_router(
    diagnostic_analysis.router,
    prefix="/api/v1",
)

# the diagnostic conversation: images recognised, explained and asked about (agent/ai_diagnostics), same credential and scope
app.include_router(
    diagnostic_chat.router,
    prefix="/api/v1",
)

# Step 2 AI conversation storage (2026-11-22): human escalation records (service creates, provider staff handle)
app.include_router(
    ai_escalations.router,
    prefix="/api/v1",
)

# Step 3 staff login sessions (2026-11-23): refresh, logout, revocation (503 while STAFF_SESSIONS_ENABLED is false)
app.include_router(
    staff_sessions.router,
    prefix="/api/v1",
)

# Step 4 booking analytics (2026-11-23): read-only appointment counts for the Provider Admin of the own provider
app.include_router(
    booking_analytics.router,
    prefix="/api/v1",
)

# Step 5 front-desk day list (2026-11-24): one provider-local day of appointments for the front desk (read only, audited)
app.include_router(
    staff_day_list.router,
    prefix="/api/v1",
)

# B1.1 clinical notes (2026-11-30): six stub routes, DISABLED in the route registry and by CLINICAL_NOTES_ENABLED (default false); no handler does any work
app.include_router(
    staff_clinical_notes.router,
    prefix="/api/v1",
)

# H4c consultation sessions (2026-12-07): five doctor routes for persistent consultation sessions, DISABLED in the route registry and by
# CONSULTATION_SESSIONS_ENABLED (default false); separate from the six clinical-note stubs above
app.include_router(
    staff_consultation_sessions.router,
    prefix="/api/v1",
)
# MedMind online-consultation room (2026-12-07): doctor token/transcript routes and patient join/consent/state routes, DISABLED in the route registry
# and by CONSULTATION_ROOM_ENABLED (default false)
app.include_router(
    consultation_room.staff_router,
    prefix="/api/v1",
)
app.include_router(
    consultation_room.patient_router,
    prefix="/api/v1",
)
app.include_router(care_relationships.router, prefix="/api/v1")          # who may see a patient's consultation records: approve, end
app.include_router(staff_clinical_agents.router, prefix="/api/v1")          # care plan, follow-up, referral, instructions, coding: drafts of an approved note
app.include_router(consultation_room.portal_router, prefix="/api/v1")      # the patient portal: a signed-in patient's own consultations
app.include_router(consultation_ui.router)

# Accounts: one e-mail sign-in for every account type, password reset, patient accounts
from app.api.routers import account_admin, account_auth, patient_account  # noqa: E402

for _router in (account_auth.router, patient_account.router, account_admin.router):
    app.include_router(_router, prefix="/api/v1")
