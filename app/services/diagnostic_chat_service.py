"""The Backend's side of the diagnostic conversation (``agent/ai_diagnostics``): what reads an image, what is stored, which models and which medical
knowledge it uses. All of them exist already: the Diagnostic Agent client, the analysis service with its reports and doctor's review, the model
gateway (Qwen, then GPT) and the Medical Information Agent's own retriever.

Stored or not: DIAGNOSTIC_CHAT_STORE=off (the default) reads an image and creates no attachment, no report and no request: right for demonstrations.
``on`` sends every image through the existing DiagnosticAnalysisService, so its report waits for a doctor as before.

Laboratory reports are read by a service outside this computer (the Diagnostic Agent's vision provider). In this conversation an image is sent there only when
BOTH hold: the operator allowed it (DIAGNOSTIC_CHAT_EXTERNAL_LABS=on, off by default) and the patient agreed to send exactly this image (``Consent``, given
after a question that names the image and the service). ``_lab_allowed`` checks both again right before the call, whatever the conversation decided.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

try:
    import ai_diagnostics  # noqa: F401
except ImportError:                                               # an editable install of the agent folder made before this package was listed in it
    import medmind

    sys.path.append(str(Path(medmind.__file__).resolve().parents[1]))

from ai_diagnostics.assistant import DiagnosticAssistant, Passage
from ai_diagnostics.exams import LAB
from ai_diagnostics.pipeline import Consent, Image, ReadFailed
from ai_diagnostics.records import ConversationStore
from ai_diagnostics.routing import Recognition

from app.integrations.diagnostic_agent_client import DiagnosticAgentClientError, DiagnosticAgentRequestError

logger = logging.getLogger("uvicorn.error")

_REASONS = {"INVALID_DIAGNOSTIC_IMAGE": "corrupt", "EMPTY_DIAGNOSTIC_FILE": "corrupt", "DIAGNOSTIC_FILE_TOO_LARGE": "too_large", "UNSUPPORTED_DIAGNOSTIC_FILE_TYPE": "file_type",
            "NO_LAB_RESULTS_FOUND": "no_values", "PATHOLOGY_SERVICE_DISABLED": "labs_off", "PATHOLOGY_SERVICE_NOT_CONFIGURED": "labs_off"}


def on(name: str) -> bool:
    return os.getenv(name, "off").strip().lower() in ("on", "1", "true", "yes")


def _seconds(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name) or default)
    except ValueError:
        return default
    return value if value > 0 else default


def external_labs_allowed() -> bool:
    return on("DIAGNOSTIC_CHAT_EXTERNAL_LABS")


def _lab_allowed(image: Image, consent: Consent | None) -> None:
    if not external_labs_allowed():
        raise ReadFailed("labs_not_allowed")
    if consent is None or consent.sha256 != image.sha256:
        logger.error("diagnostic_lab_refused reason=no_consent_for_this_image")
        raise ReadFailed("no_consent")
    logger.info("diagnostic_lab_external_read authorized=patient_and_operator image=%s", image.sha256[:12])


class AgentReader:
    """Reads images with the Diagnostic Agent and keeps nothing."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.deadline = _seconds("DIAGNOSTIC_ANALYSIS_DEADLINE_SECONDS", 60.0)

    async def _ask(self, call: Any) -> Any:
        try:
            return await asyncio.wait_for(call, timeout=self.deadline)
        except DiagnosticAgentRequestError as exc:
            raise ReadFailed(_REASONS.get(exc.code or "", "temporary")) from exc
        except (DiagnosticAgentClientError, asyncio.TimeoutError, ValueError) as exc:
            raise ReadFailed("temporary") from exc

    async def recognise(self, image: Image) -> Recognition:
        found = await self._ask(self.client.recognize_image(image_bytes=image.data, filename="image", content_type=image.content_type))
        return Recognition(found.status, found.exam_type, tuple(found.candidates), {"scores": found.scores, "latency_ms": found.latency_ms, "recognizer_version": found.recognizer_version})

    async def read(self, image: Image, exam_type: str, consent: Consent | None = None) -> dict[str, Any]:
        # the Diagnostic Agent is not told the patient's file name: it can hold a name
        if exam_type == LAB:
            _lab_allowed(image, consent)
            result = await self._ask(self.client.analyze_pathology(image_bytes=image.data, filename="image", content_type=image.content_type))
        else:
            result = await self._ask(self.client.analyze_radiology(image_bytes=image.data, filename="image", content_type=image.content_type, modality=exam_type))
            if result.modality != exam_type:
                raise ReadFailed("temporary")
        return result.model_dump()


class StoringReader(AgentReader):
    """Reads images through the existing analysis service: the attachment, the report and the doctor's review, exactly as the analysis routes.
    Every image has its own database session, because several are read at the same time."""

    def __init__(self, client: Any, *, provider_id: int, session_id: str, patient_id: int | None, encounter_id: int | None, services: Any) -> None:
        super().__init__(client)
        self.provider_id, self.session_id, self.patient_id, self.encounter_id, self.services = provider_id, session_id, patient_id, encounter_id, services

    async def read(self, image: Image, exam_type: str, consent: Consent | None = None) -> dict[str, Any]:
        if exam_type == LAB:
            _lab_allowed(image, consent)                          # before the image is stored or sent
        from app.services.diagnostic_analysis_service import DiagnosticAnalysisError
        from app.services.diagnostic_attachment_service import DiagnosticAttachmentError

        with self.services(self.client) as (attachments, analysis):
            try:
                kept = await asyncio.to_thread(lambda: attachments.store(
                    provider_id=self.provider_id, session_id=self.session_id, original_filename=image.filename or "image", content_type=image.content_type,
                    data=image.data, patient_id=self.patient_id, encounter_id=self.encounter_id).attachment_id)
                done = await analysis.analyze(provider_id=self.provider_id, attachment_id=kept, kind="pathology" if exam_type == LAB else "radiology",
                                              modality=None if exam_type == LAB else exam_type)
            except DiagnosticAttachmentError as exc:
                raise ReadFailed("temporary") from exc
            except DiagnosticAnalysisError as exc:
                raise ReadFailed("stored_before" if exc.status_code == 409 else _REASONS.get(exc.agent_code or "", "temporary")) from exc
            return {**done.result, "attachment_id": done.attachment_id, "report_id": done.report.report_id}


# ------------------------------------------------------------------------------------------------ what the application already has
def _models(state: Any) -> Any:
    """Qwen first, GPT as the fallback, on the application's own clients and gateway; its own label, circuit and limits."""
    pair = getattr(state, "medmind_diagnostic_models", None)
    qwen, gpt = getattr(state, "medmind_qwen_planner", None), getattr(state, "medmind_planner_model", None)
    if pair is None and (qwen is not None or gpt is not None):
        from medmind.models.requests import ModelPair

        pair = state.medmind_diagnostic_models = ModelPair(
            primary=qwen, fallback=gpt, max_tokens=900, label="diagnostic", temperature=0.2, fallback_attempts=1,
            primary_timeout=min(_seconds("DIAGNOSTIC_CHAT_PRIMARY_TIMEOUT", 6.0), 30.0), fallback_timeout=min(_seconds("DIAGNOSTIC_CHAT_FALLBACK_TIMEOUT", 10.0), 30.0))
    return pair


def _records(state: Any) -> Any:
    records = getattr(state, "medmind_diagnostic_records", None)
    if records is None:
        from medmind.state.records import build_records

        records = state.medmind_diagnostic_records = build_records()
    return records


_KNOWN: dict[tuple[str, str], tuple[float, list[Passage]]] = {}          # general texts by (topic, language): no patient data
_KNOWN_SECONDS, _KNOWN_LIMIT, _WAIT_SECONDS = 1800.0, 200, 4.0


async def medical_passages(topic: str, language: str) -> list[Passage]:
    """The Medical RAG's own answer to "what is <topic>?", through its one bridge: its retrieval, visibility rules, checks and sources. The question is made
    here from the name of a term or a value; the patient's words and values are not in it. Nothing when it is off, late or has no evidence."""
    try:
        from rag_agent.medical_information import chat as medical
    except ImportError:
        return []
    bridge = medical.current()
    if bridge is None or getattr(bridge, "runtime", None) is None:
        return []
    key = (topic, language)
    known = _KNOWN.get(key)
    if known is not None and time.monotonic() - known[0] < _KNOWN_SECONDS:
        return known[1]

    async def ask() -> list[Passage]:
        answer = await bridge.runtime.agent.answer(f"What is {topic}?" if language == "en" else f"يعني إيه {topic}؟", language=language, tenant_key=None)
        if answer.status != "answered" or not answer.sources:
            return []
        found = [Passage(text=answer.message if n == 0 else "", title=str(source.get("title") or ""), reviewed=source.get("review_status") == "reviewed") for n, source in enumerate(answer.sources)]
        while len(_KNOWN) >= _KNOWN_LIMIT:
            _KNOWN.pop(next(iter(_KNOWN)))
        _KNOWN[key] = (time.monotonic(), found)
        return found

    return await asyncio.wait_for(ask(), timeout=_WAIT_SECONDS)


def build_assistant(state: Any, reader: Any, *, max_bytes: int, stored: bool = False) -> DiagnosticAssistant:
    return DiagnosticAssistant(store=ConversationStore(_records(state)), reader=reader, models=_models(state), knowledge=medical_passages, max_bytes=max_bytes, labs_allowed=external_labs_allowed(),
                               stored=stored)
