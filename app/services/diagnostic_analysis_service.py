"""Diagnostic analysis: one stored attachment -> the Diagnostic Agent -> the ai_diagnostics records (Folder 20.3).

Order of work for one analysis (the Agent is never called inside a database transaction):
  1. load the attachment of THIS provider (another provider's attachment is "not found");
  2. refuse a repeat: a report for this attachment (409 DIAGNOSTIC_ALREADY_ANALYZED), the same image already analysed for
     this patient (409 DIAGNOSTIC_DUPLICATE_IMAGE), or - radiology with an encounter - a processed report of the same type
     in the encounter (409 DIAGNOSTIC_ALREADY_EXISTS_FOR_ENCOUNTER, decision A14);
  3. radiology with an encounter: take this worker's lock for (provider, encounter, type) and check A14 again under it;
  4. claim the attachment atomically (stored/failed -> processing; a stale 'processing' can be taken over) and commit;
  5. read the stored file and call the Agent, bounded by the analysis deadline;
  6. persist the report (+ request + prediction for radiology, 20.2b) and move the attachment to 'processed' in the SAME
     transaction; any failure after the claim leaves the attachment 'failed' (retry allowed), except an A14 race, which
     puts it back to 'stored' because nothing was wrong with the file.
Across Backend workers the database index UX_diag_requests_one_type_per_encounter is the final arbiter: the losing
analysis is rolled back whole (duplicate key 2601/2627) and answered 409 DIAGNOSTIC_ALREADY_EXISTS_FOR_ENCOUNTER with
the winner's report. No index or constraint is changed.

Results are clinical decision support only; they are stored for clinician review and shown with the Agent's limitations.
"""
from __future__ import annotations

import asyncio
import logging
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.integrations.diagnostic_agent_client import (
    DiagnosticAgentRequestError,
    DiagnosticAgentResponseError,
    DiagnosticAgentTimeoutError,
    DiagnosticAgentUnavailableError,
)
from app.repositories.diagnostic_analysis_repository import DiagnosticAnalysisRepository, ReportRef
from app.schemas.pathology_persistence import PathologyPersistenceRequest
from app.schemas.radiology_persistence import RadiologyPersistenceRequest
from app.services.diagnostic_attachment_service import (
    DiagnosticAttachmentError,
    DiagnosticAttachmentNotFoundError,
    InvalidDiagnosticAttachmentError,
)
from app.services.pathology_persistence_adapter import DuplicatePathologyPersistenceError
from app.services.lab_persistence_service import LabPersistenceError
from app.services.radiology_persistence_adapter import DuplicateRadiologyPersistenceError
from app.services.radiology_persistence_service import (
    RadiologyModelVersionNotRegisteredError,
    RadiologyPersistenceError,
)

logger = logging.getLogger(__name__)

RADIOLOGY_MODALITIES = ("brain_mri", "kidney_ct", "chest_xray")
KINDS = ("radiology", "pathology")
A14_INDEX = "UX_diag_requests_one_type_per_encounter"
CLINICAL_USE = "decision_support_only: stored for clinician review; not a diagnosis"

_LOCKS: "weakref.WeakValueDictionary[tuple, asyncio.Lock]" = weakref.WeakValueDictionary()


def _lock_for(key: tuple) -> asyncio.Lock:
    lock = _LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _LOCKS[key] = lock
    return lock


class DiagnosticAnalysisError(Exception):
    """An analysis refused or failed; carries the HTTP answer."""

    def __init__(self, status_code: int, code: str, message: str, *, reference: ReportRef | None = None,
                 attachment_status: str | None = None, agent_code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.reference = reference
        self.attachment_status = attachment_status
        self.agent_code = agent_code


@dataclass
class AnalysisOutcome:
    kind: str
    attachment_id: str
    attachment_status: str
    report: ReportRef
    request_id: int | None
    result: dict[str, Any] = field(default_factory=dict)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_a14_race(exc: BaseException) -> bool:
    seen = exc
    while seen is not None:
        if isinstance(seen, IntegrityError):
            text = str(getattr(seen, "orig", seen))
            return A14_INDEX.lower() in text.lower() or (
                ("2601" in text or "2627" in text) and "diagnostic_requests" in text)
        seen = seen.__cause__ or seen.__context__
    return False


class DiagnosticAnalysisService:
    def __init__(self, *, session, attachment_service, radiology_adapter, pathology_adapter, agent_client,
                 deadline_seconds: float = 60.0, stale_after_seconds: float = 300.0) -> None:
        if deadline_seconds <= 0 or stale_after_seconds <= 0:
            raise ValueError("deadline and stale limit must be greater than zero")
        self.session = session
        self.repository = DiagnosticAnalysisRepository(session)
        self.attachment_service = attachment_service
        self.radiology_adapter = radiology_adapter
        self.pathology_adapter = pathology_adapter
        self.agent_client = agent_client
        self.deadline_seconds = deadline_seconds
        self.stale_after_seconds = stale_after_seconds

    # ============================================================ checks usable before an upload is stored
    def check_encounter_free(self, *, provider_id: int, patient_id: int | None, encounter_id: int | None, modality: str) -> None:
        """A14 pre-check (radiology): raise 409 if a processed report of this type exists in the encounter."""
        if patient_id is None or encounter_id is None:
            return
        existing = self.repository.radiology_for_encounter(
            provider_id=provider_id, patient_id=patient_id, encounter_id=encounter_id, modality=modality)
        if existing is not None:
            raise DiagnosticAnalysisError(
                409, "DIAGNOSTIC_ALREADY_EXISTS_FOR_ENCOUNTER",
                f"A {modality} analysis already exists for this encounter.", reference=existing)

    # ============================================================ analysis
    async def analyze(self, *, provider_id: int, attachment_id: str, kind: str, modality: str | None = None,
                      requested_by: int | None = None) -> AnalysisOutcome:
        kind, modality = self._validate(kind, modality)
        attachment = self._load(provider_id, attachment_id)
        self._refuse_repeat(provider_id, attachment, kind, modality)
        if kind == "radiology" and attachment.encounter_id is not None and attachment.patient_id is not None:
            async with _lock_for((provider_id, attachment.encounter_id, modality)):
                self.check_encounter_free(provider_id=provider_id, patient_id=attachment.patient_id,
                                          encounter_id=attachment.encounter_id, modality=modality)
                return await self._run(provider_id, attachment, kind, modality, requested_by)
        return await self._run(provider_id, attachment, kind, modality, requested_by)

    # ------------------------------------------------------------ steps
    @staticmethod
    def _validate(kind: str, modality: str | None) -> tuple[str, str | None]:
        kind = (kind or "").strip().lower()
        if kind not in KINDS:
            raise DiagnosticAnalysisError(422, "DIAGNOSTIC_KIND_UNSUPPORTED", "kind must be radiology or pathology.")
        if kind == "radiology":
            modality = (modality or "").strip().lower()
            if modality not in RADIOLOGY_MODALITIES:
                raise DiagnosticAnalysisError(422, "DIAGNOSTIC_MODALITY_UNSUPPORTED",
                                              "modality must be brain_mri, kidney_ct or chest_xray.")
            return kind, modality
        if modality:
            raise DiagnosticAnalysisError(422, "DIAGNOSTIC_MODALITY_UNSUPPORTED", "pathology takes no modality.")
        return kind, None

    def _load(self, provider_id: int, attachment_id: str):
        try:
            return self.attachment_service.get(provider_id=provider_id, attachment_id=attachment_id)
        except InvalidDiagnosticAttachmentError as exc:
            raise DiagnosticAnalysisError(422, "INVALID_DIAGNOSTIC_ATTACHMENT", "attachment_id is not valid.") from exc
        except DiagnosticAttachmentNotFoundError as exc:
            raise DiagnosticAnalysisError(404, "DIAGNOSTIC_ATTACHMENT_NOT_FOUND",
                                          "The diagnostic attachment was not found.") from exc

    def _refuse_repeat(self, provider_id: int, attachment, kind: str, modality: str | None) -> None:
        existing = self.repository.report_for_attachment(provider_id=provider_id, attachment_id=attachment.id)
        # the status column is read fresh: lifecycle changes are atomic UPDATEs, not ORM attribute changes
        current = self.repository.current_status(attachment_id=attachment.id, provider_id=provider_id)
        if existing is not None or current == "processed":
            raise DiagnosticAnalysisError(409, "DIAGNOSTIC_ALREADY_ANALYZED",
                                          "This attachment has already been analysed.", reference=existing,
                                          attachment_status=current)
        if attachment.patient_id is not None:
            same = self.repository.same_image_report(
                kind=kind, provider_id=provider_id, patient_id=attachment.patient_id, sha256=attachment.sha256,
                modality=modality, exclude_attachment_id=attachment.id)
            if same is not None:
                raise DiagnosticAnalysisError(409, "DIAGNOSTIC_DUPLICATE_IMAGE",
                                              "This image has already been analysed for this patient.", reference=same)
        if kind == "radiology":
            self.check_encounter_free(provider_id=provider_id, patient_id=attachment.patient_id,
                                      encounter_id=attachment.encounter_id, modality=modality)

    def _claim(self, provider_id: int, attachment) -> None:
        now = _now()
        try:
            won = self.repository.claim(attachment_id=attachment.id, provider_id=provider_id, now=now,
                                        stale_before=now - timedelta(seconds=self.stale_after_seconds))
            self.session.commit()
        except Exception as exc:
            self.session.rollback()
            raise DiagnosticAnalysisError(503, "DIAGNOSTIC_PERSISTENCE_FAILED",
                                          "The analysis could not be started.") from exc
        if not won:
            current = self.repository.current_status(attachment_id=attachment.id, provider_id=provider_id)
            self.session.rollback()
            if current == "processed":
                raise DiagnosticAnalysisError(409, "DIAGNOSTIC_ALREADY_ANALYZED", "This attachment has already been analysed.",
                                              reference=self.repository.report_for_attachment(
                                                  provider_id=provider_id, attachment_id=attachment.id),
                                              attachment_status=current)
            raise DiagnosticAnalysisError(409, "DIAGNOSTIC_ANALYSIS_IN_PROGRESS",
                                          "This attachment is already being analysed.", attachment_status=current)

    def _release(self, provider_id: int, attachment, to_status: str) -> str:
        """After a failure: processing -> failed (or -> stored after an A14 race). Never raises."""
        try:
            self.repository.move(attachment_id=attachment.id, provider_id=provider_id, from_status="processing",
                                 to_status=to_status, now=_now())
            self.session.commit()
        except Exception:  # the answer to the caller matters more; the stale limit frees the claim later
            self.session.rollback()
            logger.exception("diagnostic_analysis_release_failed attachment_db_id=%s", attachment.id)
        return to_status

    async def _call_agent(self, kind: str, modality: str | None, data: bytes, attachment):
        if kind == "radiology":
            call = self.agent_client.analyze_radiology(image_bytes=data, filename=attachment.original_filename,
                                                       content_type=attachment.content_type, modality=modality)
        else:
            call = self.agent_client.analyze_pathology(image_bytes=data, filename=attachment.original_filename,
                                                       content_type=attachment.content_type)
        try:
            return await asyncio.wait_for(call, timeout=self.deadline_seconds)
        except asyncio.TimeoutError as exc:
            raise DiagnosticAgentTimeoutError("analysis deadline passed") from exc

    async def _run(self, provider_id: int, attachment, kind: str, modality: str | None, requested_by: int | None) -> AnalysisOutcome:
        self._claim(provider_id, attachment)
        public_id = attachment.attachment_id
        try:
            path = self.attachment_service.resolve_path(provider_id=provider_id, attachment_id=public_id)
            data = path.read_bytes()
        except (DiagnosticAttachmentError, OSError) as exc:
            status_ = self._release(provider_id, attachment, "failed")
            raise DiagnosticAnalysisError(500, "DIAGNOSTIC_FILE_UNAVAILABLE", "The stored file could not be read.",
                                          attachment_status=status_) from exc

        # ---------------------------------------------------------------- the Agent (no transaction is open)
        try:
            response = await self._call_agent(kind, modality, data, attachment)
        except DiagnosticAgentTimeoutError as exc:
            raise DiagnosticAnalysisError(504, "DIAGNOSTIC_AGENT_TIMEOUT", "The Diagnostic Agent did not answer in time.",
                                          attachment_status=self._release(provider_id, attachment, "failed")) from exc
        except DiagnosticAgentUnavailableError as exc:
            raise DiagnosticAnalysisError(503, "DIAGNOSTIC_AGENT_UNAVAILABLE", "The Diagnostic Agent is unavailable.",
                                          attachment_status=self._release(provider_id, attachment, "failed")) from exc
        except DiagnosticAgentRequestError as exc:
            status_ = self._release(provider_id, attachment, "failed")
            agent_status = getattr(exc, "status_code", None) or 422
            agent_code = getattr(exc, "code", None)
            if agent_status == 504:
                raise DiagnosticAnalysisError(504, "DIAGNOSTIC_AGENT_TIMEOUT", "The Diagnostic Agent did not answer in time.",
                                              attachment_status=status_, agent_code=agent_code) from exc
            if agent_status >= 500:
                raise DiagnosticAnalysisError(503 if agent_status == 503 else 502, "DIAGNOSTIC_AGENT_ERROR",
                                              "The Diagnostic Agent could not analyse this file.",
                                              attachment_status=status_, agent_code=agent_code) from exc
            raise DiagnosticAnalysisError(422, "DIAGNOSTIC_INPUT_REJECTED", "The Diagnostic Agent rejected this file.",
                                          attachment_status=status_, agent_code=agent_code) from exc
        except (DiagnosticAgentResponseError, ValueError) as exc:
            raise DiagnosticAnalysisError(502, "DIAGNOSTIC_AGENT_INVALID_RESPONSE",
                                          "The Diagnostic Agent returned an invalid answer.",
                                          attachment_status=self._release(provider_id, attachment, "failed")) from exc

        # ---------------------------------------------------------------- persistence (one transaction)
        def mark_processed() -> None:
            if self.repository.move(attachment_id=attachment.id, provider_id=provider_id, from_status="processing",
                                    to_status="processed", now=_now()) != 1:
                raise RuntimeError("the attachment is no longer being processed by this analysis")

        try:
            if kind == "radiology":
                if getattr(response, "modality", modality) != modality:
                    raise ValueError("the Agent answered for another modality")
                request = RadiologyPersistenceRequest(
                    schema_version="1.0", attachment_id=public_id, modality=modality,
                    classification=response.classification,
                    probabilities={k: Decimal(str(v)) for k, v in response.probabilities.items()},
                    confidence=Decimal(str(response.confidence)),
                    inference_latency_ms=Decimal(str(response.inference_latency_ms)),
                    model_name=response.model_name, model_version=response.model_version,
                    limitations=list(response.limitations))
                report = self.radiology_adapter.persist(provider_id=provider_id, request=request,
                                                        requested_by=requested_by, before_commit=mark_processed)
                request_id = self.radiology_adapter.radiology_persistence_service.last_request_id
                result = {"modality": modality, "classification": response.classification,
                          "probabilities": dict(response.probabilities), "confidence": response.confidence,
                          "model_name": response.model_name, "model_version": response.model_version,
                          "inference_latency_ms": response.inference_latency_ms, "limitations": list(response.limitations)}
            else:
                request = PathologyPersistenceRequest(
                    schema_version="1.0", attachment_id=public_id, document_type=response.document_type,
                    unreadable_fields=list(response.unreadable_fields),
                    results=[r.model_dump() for r in response.results])
                report = self.pathology_adapter.persist(provider_id=provider_id, request=request, before_commit=mark_processed)
                request_id = None
                result = {"document_type": response.document_type, "unreadable_fields": list(response.unreadable_fields),
                          "result_count": len(response.results), "results": [r.model_dump() for r in response.results]}
        except (ValidationError, ValueError) as exc:
            raise DiagnosticAnalysisError(502, "DIAGNOSTIC_AGENT_INVALID_RESPONSE",
                                          "The Diagnostic Agent returned an invalid answer.",
                                          attachment_status=self._release(provider_id, attachment, "failed")) from exc
        except RadiologyModelVersionNotRegisteredError as exc:
            raise DiagnosticAnalysisError(503, "MODEL_VERSION_NOT_REGISTERED",
                                          "The Agent used a model version that is not registered.",
                                          attachment_status=self._release(provider_id, attachment, "failed")) from exc
        except (DuplicateRadiologyPersistenceError, DuplicatePathologyPersistenceError) as exc:
            existing = self.repository.report_for_attachment(provider_id=provider_id, attachment_id=attachment.id)
            self.session.rollback()
            raise DiagnosticAnalysisError(409, "DIAGNOSTIC_ALREADY_ANALYZED", "This attachment has already been analysed.",
                                          reference=existing) from exc
        except (RadiologyPersistenceError, LabPersistenceError) as exc:
            if kind == "radiology" and _is_a14_race(exc):
                status_ = self._release(provider_id, attachment, "stored")
                winner = self.repository.radiology_for_encounter(
                    provider_id=provider_id, patient_id=attachment.patient_id, encounter_id=attachment.encounter_id,
                    modality=modality) if attachment.encounter_id and attachment.patient_id else None
                self.session.rollback()
                raise DiagnosticAnalysisError(409, "DIAGNOSTIC_ALREADY_EXISTS_FOR_ENCOUNTER",
                                              f"A {modality} analysis already exists for this encounter.",
                                              reference=winner, attachment_status=status_) from exc
            raise DiagnosticAnalysisError(503, "DIAGNOSTIC_PERSISTENCE_FAILED", "The result could not be stored.",
                                          attachment_status=self._release(provider_id, attachment, "failed")) from exc

        ref = ReportRef(kind, int(report.id), report.patient_id, report.encounter_id, report.status)
        logger.info("diagnostic_analysis_done kind=%s provider_id=%s report_id=%s", kind, provider_id, report.id)
        return AnalysisOutcome(kind=kind, attachment_id=public_id, attachment_status="processed", report=ref,
                               request_id=request_id, result=result)

    # ============================================================ status (chat polling)
    def status(self, *, provider_id: int, attachment_id: str) -> tuple[Any, str, ReportRef | None]:
        attachment = self._load(provider_id, attachment_id)
        current = self.repository.current_status(attachment_id=attachment.id, provider_id=provider_id)
        return attachment, current, self.repository.report_for_attachment(provider_id=provider_id, attachment_id=attachment.id)
