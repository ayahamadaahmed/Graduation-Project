from __future__ import annotations
import asyncio
import logging
import re
import time

from fastapi import (
    APIRouter,
    Header,
    HTTPException,
    Request,
    status,
)

from medmind.tenancy.factory import (
    build_tenant_context,
)
from app.api.ai_conversation_audit import audited_ai_turn
from app.api.ai_line import provider_line_turn
from app.schemas.ai_chat import (
    AIChatRequest,
    AIChatResponse,
)

from app.services.medmind_registry import (
    MedMindServiceRegistry,
)
from app.api.trust import ProtectedProvider, ProtectedStaff

# P2-06: tenant and caller come from a verified credential; the route registry holds the policy.
_P_POST_API_V1_AI_CHAT = ProtectedProvider("POST", "/api/v1/ai/chat")
_P_POST_API_V1_AI_WARMUP = ProtectedProvider("POST", "/api/v1/ai/warmup")

logger = logging.getLogger(
    __name__
)


router = APIRouter(
    prefix="/ai",
    tags=[
        "ai"
    ],
)


TENANT_PATTERN = re.compile(
    r"^[A-Za-z0-9]"
    r"[A-Za-z0-9._-]{0,63}$"
)


def _validate_tenant_id(
    tenant_id: str,
) -> str:

    value = (
        tenant_id.strip()
    )

    if not TENANT_PATTERN.fullmatch(
        value
    ):

        raise HTTPException(
            status_code=400,
            detail={
                "code":
                    "INVALID_TENANT_ID",

                "message":
                    (
                        "X-Tenant-ID has "
                        "an invalid format."
                    ),
            },
        )

    return value


def _get_registry(
    request: Request,
) -> MedMindServiceRegistry:

    registry = getattr(
        request.app.state,
        "medmind_registry",
        None,
    )

    if registry is None:

        registry = (
            MedMindServiceRegistry()
        )

        request.app.state.medmind_registry = (
            registry
        )

    return registry


@router.get(
    "/debug/router",
    include_in_schema=False,
)
async def debug_semantic_router(
    request: Request,
    message: str = "عايز أحجز كشف جلدية",
):

    semantic_router = getattr(
        request.app.state,
        "medmind_semantic_router",
        None,
    )

    if semantic_router is None:

        raise HTTPException(
            status_code=503,
            detail=(
                "Semantic router "
                "is not available."
            ),
        )

    started = (
        time.perf_counter()
    )

    matches = (
        semantic_router.route(
            message,
            top_k=8,
        )
    )

    total_ms = (
        (
            time.perf_counter()
            - started
        )
        * 1000
    )

    logger.info(
        "semantic_router_http_debug "
        "message_length=%s "
        "result_count=%s "
        "total_ms=%.2f",
        len(message),
        len(matches),
        total_ms,
    )

    return {
        "message": message,

        "total_ms": round(
            total_ms,
            2,
        ),

        "results": [
            {
                "capability":
                    match.name,

                "score":
                    round(
                        float(
                            match.score
                        ),
                        4,
                    ),
            }
            for match in matches
        ],
    }

# ========================================================
# MEDMIND WARM-UP
# ========================================================

@router.post(
    "/warmup",
    include_in_schema=False,
)
async def warmup(
    request: Request,
    provider: _P_POST_API_V1_AI_WARMUP,
    x_tenant_id: str = Header(
        ...,
        alias="X-Tenant-ID",
    ),
):
    started = time.perf_counter()

    tenant_id = _validate_tenant_id(
        x_tenant_id
    )

    # Same tenant/provider security check
    # used by the real chat endpoint.
    if provider.tenant_key != tenant_id:

        logger.error(
            "warmup_provider_tenant_mismatch "
            "requested_tenant=%s "
            "resolved_tenant=%s",
            tenant_id,
            provider.tenant_key,
        )

        raise HTTPException(
            status_code=500,
            detail={
                "code":
                    "TENANT_CONTEXT_MISMATCH",

                "message":
                    (
                        "Tenant context could not "
                        "be resolved safely."
                    ),
            },
        )

    try:

        tenant_context = build_tenant_context(
            provider
        )

    except ValueError:

        logger.warning(
            "warmup_unsupported_provider_type "
            "tenant_id=%s "
            "org_type=%s",
            tenant_id,
            provider.org_type,
        )

        raise HTTPException(
            status_code=403,
            detail={
                "code":
                    "PROVIDER_TYPE_UNSUPPORTED",

                "message":
                    (
                        "This provider type is not "
                        "enabled for MedMind."
                    ),
            },
        )

    registry = _get_registry(
        request
    )

    qwen_planner = getattr(
        request.app.state,
        "medmind_qwen_planner",
        None,
    )

    try:

        tenant_warmup = registry.get(
            tenant_id=tenant_id,
            tenant_context=tenant_context,
        )

        if qwen_planner is not None:

            _, qwen_ready = await asyncio.gather(
                tenant_warmup,
                qwen_planner.warmup(),
            )

        else:

            await tenant_warmup
            qwen_ready = False

    except Exception:

        logger.exception(
            "medmind_warmup_failed "
            "tenant_id=%s",
            tenant_id,
        )

        raise HTTPException(
            status_code=503,
            detail={
                "code":
                    "MEDMIND_WARMUP_FAILED",

                "message":
                    (
                        "MedMind warm-up "
                        "could not be completed."
                    ),
            },
        )

    except Exception:

        logger.exception(
            "medmind_warmup_failed "
            "tenant_id=%s",
            tenant_id,
        )

        raise HTTPException(
            status_code=503,
            detail={
                "code":
                    "MEDMIND_WARMUP_FAILED",

                "message":
                    (
                        "MedMind warm-up "
                        "could not be completed."
                    ),
            },
        )

    elapsed_ms = (
        time.perf_counter()
        - started
    ) * 1000

    logger.info(
        "medmind_warmup_timing "
        "tenant_id=%s "
        "qwen_ready=%s "
        "total_ms=%.2f "
        "status=success",
        tenant_id,
        qwen_ready,
        elapsed_ms,
    )

    return {
        "status": "ready",
        "tenant_id": tenant_id,
        "qwen_ready": qwen_ready,
        "elapsed_ms": round(
            elapsed_ms,
            2,
        ),
    }

# ========================================================
# MEDMIND CHAT
# ========================================================

@router.post(
    "/chat",
    response_model=AIChatResponse,
    status_code=status.HTTP_200_OK,
)
@router.post(
    "/chat-v2",
    response_model=AIChatResponse,
    status_code=status.HTTP_200_OK,
    include_in_schema=False,
)
@audited_ai_turn("ai_chat")   # Step 2: one privacy-safe turn record and its MCP tool calls (chat and voice), when storage is on
async def chat(
    payload: AIChatRequest,
    request: Request,
    provider: _P_POST_API_V1_AI_CHAT,  # the same function serves /ai/chat and /ai/chat-v2 (identical registry policy)

    x_tenant_id: str = Header(
        ...,
        alias="X-Tenant-ID",
    ),
) -> AIChatResponse:

    tenant_id = (
        _validate_tenant_id(
            x_tenant_id
        )
    )

    if (
        provider.tenant_key
        != tenant_id
    ):
        logger.error(
            "provider_tenant_mismatch "
            "requested_tenant=%s "
            "resolved_tenant=%s",
            tenant_id,
            provider.tenant_key,
        )

        raise HTTPException(
            status_code=500,
            detail={
                "code":
                    "TENANT_CONTEXT_MISMATCH",

                "message":
                    (
                        "Tenant context could not "
                        "be resolved safely."
                    ),
            },
        )


    try:
        build_tenant_context(provider)          # refuses a kind of provider this agent does not serve

    except ValueError:

        logger.warning(
            "unsupported_provider_type "
            "tenant_id=%s "
            "org_type=%s",
            tenant_id,
            provider.org_type,
        )

        raise HTTPException(
            status_code=403,
            detail={
                "code":
                    "PROVIDER_TYPE_UNSUPPORTED",

                "message":
                    (
                        "This provider type is not "
                        "enabled for MedMind."
                    ),
            },
        )

    # The booking assistant no longer analyses attachments (diagnostics are served by the diagnostics endpoints).
    if payload.attachment_ids:
        raise HTTPException(
            status_code=422,
            detail={
                "code":
                    "ATTACHMENTS_NOT_SUPPORTED",

                "message":
                    (
                        "The booking assistant does not accept "
                        "attachments. Use the diagnostics endpoints."
                    ),
            },
        )

    # the Global Booking Agent, kept to this provider; the answer keeps this API's shape
    return await provider_line_turn(payload=payload, request=request, provider=provider)
