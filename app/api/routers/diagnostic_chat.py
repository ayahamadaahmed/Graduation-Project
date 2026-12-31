"""The diagnostic conversation: send images and ask about them, in one route.

    POST /api/v1/diagnostics/chat      multipart: session_id, message, files (0 to DIAGNOSTIC_CHAT_MAX_IMAGES images)

Route registry class D: the AI chat channel's service credential with scope diagnostics:write, like the attachment and analysis routes beside it;
the provider is the credential's tenant. The conversation belongs to (service, tenant, channel, session_id): the same session id with another
credential or tenant is another conversation. No examination type is asked for: the Diagnostic Agent recognises each image.

The same conversation without a tenant, for patients of the Global chat, is app/api/global_diagnostics.py.

A message that is not about the patient's examinations is answered by the Global Booking Agent in the same conversation, through the authenticated
channel route's own function. That needs the scope ai:chat too; without it the reply says that booking is not available here.
"""
from __future__ import annotations

import contextlib
import json
import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from app.api.diagnostic_turn import read_images, shown_images, technical_details
from app.api.dependencies import DatabaseSession, DiagnosticAttachmentBindingServiceDependency
from app.api.trust import ProtectedProvider, ProtectedService
from app.core.config import get_settings
from app.schemas.diagnostic_chat import DiagnosticChatResponse
from app.services.diagnostic_attachment_binding_service import (
    DiagnosticEncounterNotFoundError,
    DiagnosticEncounterRequiresPatientError,
    DiagnosticPatientNotFoundError,
    DiagnosticPatientProviderMismatchError,
)
from app.services.diagnostic_chat_service import AgentReader, StoringReader, build_assistant, on
from ai_diagnostics.records import ConversationStore

logger = logging.getLogger("uvicorn.error")

_PROVIDER = ProtectedProvider("POST", "/api/v1/diagnostics/chat")
_SERVICE = ProtectedService("POST", "/api/v1/diagnostics/chat")

router = APIRouter(prefix="/diagnostics", tags=["diagnostics"])


@contextlib.contextmanager
def analysis_services(client: Any):
    """(attachment service, analysis service) on a database session of their own, built as the analysis routes build them."""
    from app.api import dependencies as d
    from app.api.routers.diagnostic_analysis import get_diagnostic_analysis_service
    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        attachments = d.get_diagnostic_attachment_service(session)
        radiology = d.get_radiology_persistence_adapter(attachments, d.get_radiology_persistence_service(session))
        pathology = d.get_pathology_persistence_adapter(attachments, d.get_lab_persistence_service(session))
        yield attachments, get_diagnostic_analysis_service(session, attachments, radiology, pathology, client)
    finally:
        session.close()


def _bound(binding: Any, provider_id: int, patient_id: int | None, encounter_id: int | None) -> tuple[int | None, int | None]:
    try:
        found = binding.resolve(provider_id=provider_id, patient_id=patient_id, encounter_id=encounter_id)
    except DiagnosticEncounterRequiresPatientError as exc:
        raise HTTPException(400, {"code": "DIAGNOSTIC_PATIENT_REQUIRED", "message": "A patient is required when an encounter is provided."}) from exc
    except (DiagnosticPatientNotFoundError, DiagnosticPatientProviderMismatchError) as exc:      # never says whether another provider has the patient
        raise HTTPException(404, {"code": "DIAGNOSTIC_PATIENT_NOT_FOUND", "message": "The patient was not found for this provider."}) from exc
    except DiagnosticEncounterNotFoundError as exc:
        raise HTTPException(404, {"code": "DIAGNOSTIC_ENCOUNTER_NOT_FOUND", "message": "The encounter was not found for this patient and provider."}) from exc
    return found.patient_id, found.encounter_id


async def _booking(message: str, *, session_id: str, channel: str, line: str, request: Request, provider: Any, principal: Any, tenant: str, language: str) -> DiagnosticChatResponse:
    """The rest of the conversation: exactly what the authenticated channel route answers for this session."""
    from app.api.routers import ai_channel, global_ai

    if "ai:chat" not in principal.scopes:
        return DiagnosticChatResponse(session_id=session_id, language=language, agent="diagnostics", response_type="booking_unavailable",
                                      reply="Booking and general questions are not available from this window. I can explain the scans and lab reports you send here." if language == "en"
                                      else "الحجز والأسئلة العامة مش متاحين من هنا. أقدر أشرح الأشعة والتحاليل اللي تتبعت.")
    answer = await ai_channel.channel_chat(
        payload=ai_channel.ChannelChatRequest(session_id=session_id, message=message, channel=channel, line=line), request=request, provider=provider, principal=principal,
        global_service=await global_ai.get_global_discovery_service(request), x_tenant_id=tenant)
    if isinstance(answer, JSONResponse):                                    # the planner or the catalog is unavailable: its own patient-safe reply
        body = json.loads(bytes(answer.body))
        return DiagnosticChatResponse(session_id=session_id, reply=body.get("reply") or "", language=language, agent="booking", response_type="unavailable")
    medical = getattr(request.state, "global_medical_answer", None) or {}               # the channel's own response has no field for its type and sources
    used, kind = medical.get("sources") or [], medical.get("response_type") or answer.response_type
    return DiagnosticChatResponse(
        session_id=session_id, reply=answer.reply, language=answer.language or language, agent="medical_information" if (kind or "").startswith("medical_") else "booking",
        response_type=kind or "booking", stage=answer.stage, appointment_reference=answer.appointment_reference, provider_tenant_id=answer.provider_tenant_id,
        sources=list(dict.fromkeys(str(s.get("title") or "") for s in used)), sources_reviewed=all(s.get("review_status") == "reviewed" for s in used) if used else None)


@router.post("/chat", response_model=DiagnosticChatResponse)
async def diagnostic_chat(
    request: Request,
    provider: _PROVIDER,
    principal: _SERVICE,
    database: DatabaseSession,
    binding: DiagnosticAttachmentBindingServiceDependency,
    session_id: Annotated[str, Form(min_length=1, max_length=128)],
    message: Annotated[str, Form(max_length=4000)] = "",
    files: Annotated[list[UploadFile] | None, File()] = None,
    channel: Annotated[Literal["web", "mobile", "whatsapp"], Form()] = "web",
    line: Annotated[Literal["all", "provider"], Form()] = "all",
    patient_id: Annotated[int | None, Form(gt=0, le=2_147_483_647)] = None,
    encounter_id: Annotated[int | None, Form(gt=0, le=2_147_483_647)] = None,
    technical: Annotated[bool, Form()] = False,
) -> DiagnosticChatResponse:
    session_id, tenant, provider_id = session_id.strip(), provider.tenant_key, int(provider.id)
    if not session_id:
        raise HTTPException(422, {"code": "SESSION_ID_REQUIRED", "message": "session_id cannot be empty."})
    client = getattr(request.app.state, "medmind_diagnostic_agent_client", None)
    if client is None:
        raise HTTPException(503, {"code": "DIAGNOSTIC_AGENT_UNAVAILABLE", "message": "The Diagnostic Agent is not configured."})

    settings, uploads = get_settings(), list(files or ())
    limit = settings.diagnostic_max_upload_bytes
    images = await read_images(uploads, limit)

    stores = on("DIAGNOSTIC_CHAT_STORE")
    if stores or patient_id is not None or encounter_id is not None:
        patient_id, encounter_id = _bound(binding, provider_id, patient_id, encounter_id)
    database.rollback()                                                     # nothing was written: the connection is free while the images are read
    reader = StoringReader(client, provider_id=provider_id, session_id=session_id, patient_id=patient_id, encounter_id=encounter_id, services=analysis_services) if stores else AgentReader(client)
    assistant = build_assistant(request.app.state, reader, max_bytes=limit, stored=stores)
    said = await assistant.turn(ConversationStore.key(principal.service, tenant, channel, session_id), message, images)

    if said.kind == "handover":
        return await _booking(said.handed, session_id=session_id, channel=channel, line=line, request=request, provider=provider, principal=principal, tenant=tenant, language=said.language)

    logger.info("diagnostic_chat kind=%s images=%d explained=%d writer=%s total_ms=%s", said.kind, len(said.images), sum(s.status == "explained" for s in said.images), said.writer, said.timings_ms.get("total"))
    return DiagnosticChatResponse(session_id=session_id, reply=said.text, language=said.language, agent="diagnostics", response_type=said.kind, images=shown_images(said),
                                  waiting_for=said.waiting_for, sources=said.sources, sources_reviewed=said.sources_reviewed, technical=technical_details(said, technical))
