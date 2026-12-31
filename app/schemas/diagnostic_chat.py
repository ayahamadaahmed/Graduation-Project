"""POST /api/v1/diagnostics/chat: what the chat channel gets back. Patient-facing fields only; ``technical`` is empty unless the operator turned
it on for testing (DIAGNOSTIC_CHAT_TECHNICAL, never in production)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ChatImage(BaseModel):
    number: int                                                    # the image's number in the conversation, as the reply names it
    filename: str
    status: Literal["explained", "duplicate", "question", "consent", "refused", "failed"]
    exam_type: Literal["brain_mri", "chest_xray", "kidney_ct", "lab_report"] | None = None
    exam_name: str | None = None
    recognised_by: Literal["image", "patient"] | None = None
    same_as: int | None = None
    reason: str | None = None
    attachment_id: str | None = None                                # only when the result was stored for a doctor's review
    report_id: int | None = None


class DiagnosticChatResponse(BaseModel):
    session_id: str
    reply: str
    language: Literal["ar", "en"]
    agent: str                                                      # diagnostics | booking | medical_information
    response_type: str                                              # results | answer | question | safety | booking's own type | booking_unavailable
    images: list[ChatImage] = Field(default_factory=list)
    waiting_for: Literal["image_type", "lab_consent"] | None = None     # what the reply asks about an image, for a channel that shows buttons
    sources: list[str] = Field(default_factory=list)                 # not written in the reply
    sources_reviewed: bool | None = None                            # by a clinician; None when there are none
    stage: str = ""
    appointment_reference: str | None = None
    provider_tenant_id: str | None = None
    technical: dict[str, Any] | None = None
