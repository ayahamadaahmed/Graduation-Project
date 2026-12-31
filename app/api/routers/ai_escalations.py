"""Human escalation routes of the AI conversation storage (feature adoption Step 2).

    POST /ai/escalations                                     service (scope ai:escalate): the AI chat / voice channel asks for a human
    GET  /staff/ai/escalations                               Provider Admin; receptionist with ai.escalation.manage
    POST /staff/ai/escalations/{escalation_id}/acknowledge   same
    POST /staff/ai/escalations/{escalation_id}/resolve       same

Caller and tenant come from verified credentials (route registry: class D and class B). Codes only, no free text. All four answer
503 AI_STORAGE_DISABLED until AI_CONVERSATION_STORAGE_ENABLED=true (after the p120 SQL package created the tables).
"""
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.dependencies import DatabaseSession, StaffAuditServiceDependency
from app.api.trust import ProtectedProvider, ProtectedService, ProtectedStaff
from app.core.config import get_settings
from app.repositories.ai_conversation_repository import AIConversationRepository
from app.services.ai_escalation_service import AIEscalationService

_API = "/api/v1"
_P_REQUEST = ProtectedProvider("POST", _API + "/ai/escalations")
_SVC_REQUEST = ProtectedService("POST", _API + "/ai/escalations")
_S_LIST = ProtectedStaff("GET", _API + "/staff/ai/escalations")
_S_ACK = ProtectedStaff("POST", _API + "/staff/ai/escalations/{escalation_id}/acknowledge")
_S_RESOLVE = ProtectedStaff("POST", _API + "/staff/ai/escalations/{escalation_id}/resolve")

router = APIRouter(tags=["ai escalations"])


class EscalationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=1, max_length=128)
    channel: Literal["web", "mobile", "voice", "whatsapp"]
    reason: Literal["patient_request", "agent_unable", "safety", "complaint", "technical", "other"]
    priority: Literal["normal", "urgent"] = "normal"

    @field_validator("session_id")
    @classmethod
    def strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Empty session id.")
        return value


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution: Literal["handled", "no_response", "duplicate", "not_needed", "other"]


class EscalationOut(BaseModel):
    id: UUID
    conversation_id: UUID
    reason: str
    priority: str
    status: str
    channel: str
    requested_by_service: str
    created_at: datetime
    acknowledged_at: datetime | None = None
    resolved_at: datetime | None = None
    resolution: str | None = None


class EscalationListResponse(BaseModel):
    items: list[EscalationOut]
    total: int
    limit: int
    offset: int


def get_ai_escalation_service(session: DatabaseSession, audit: StaffAuditServiceDependency) -> AIEscalationService:
    return AIEscalationService(repository=AIConversationRepository(session), audit=audit,
                               enabled=bool(get_settings().ai_conversation_storage_enabled))


EscalationServiceDependency = Annotated[AIEscalationService, Depends(get_ai_escalation_service)]


@router.post("/ai/escalations", response_model=EscalationOut, status_code=status.HTTP_201_CREATED)
def request_escalation(data: EscalationRequest, provider: _P_REQUEST, service_principal: _SVC_REQUEST,
                       service: EscalationServiceDependency) -> dict:
    return service.request_escalation(provider_id=provider.id, service=service_principal.service, session_id=data.session_id,
                                      channel=data.channel, reason=data.reason, priority=data.priority)


@router.get("/staff/ai/escalations", response_model=EscalationListResponse)
def list_escalations(
    staff: _S_LIST,
    service: EscalationServiceDependency,
    status_filter: Annotated[Literal["open", "acknowledged", "resolved", "cancelled", "active"] | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> dict:
    return service.list_for_staff(staff=staff, status_filter=status_filter, limit=limit, offset=offset)


@router.post("/staff/ai/escalations/{escalation_id}/acknowledge", response_model=EscalationOut)
def acknowledge_escalation(escalation_id: UUID, staff: _S_ACK, service: EscalationServiceDependency) -> dict:
    return service.acknowledge(staff=staff, escalation_id=escalation_id)


@router.post("/staff/ai/escalations/{escalation_id}/resolve", response_model=EscalationOut)
def resolve_escalation(escalation_id: UUID, data: ResolveRequest, staff: _S_RESOLVE, service: EscalationServiceDependency) -> dict:
    return service.resolve(staff=staff, escalation_id=escalation_id, resolution=data.resolution)
