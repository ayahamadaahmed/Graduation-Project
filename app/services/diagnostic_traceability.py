"""Links every stored radiology result to the registered, frozen model version that produced it (Folder 20.2b).

The Diagnostic Agent names its weights as ``<file>@sha256:<first 16 hex>`` (Folder 19 release contract). Folder 20.2
registered each frozen artifact as an ``active`` ai_model_versions row labelled ``sha256:<first 16 hex>`` whose
artifact_uri ends with the file name. A result is stored only when its model_version resolves to exactly one such
row for the model of its modality; anything else (a retired placeholder, an unknown hash, another modality's
weights) is refused before any row is written.

The database's own guard triggers check the prediction's model modality only for BRAIN_MRI, CHEST_XRAY and CBC
(their CASE has no KIDNEY_CT branch), so this resolver is what keeps kidney CT results on the kidney model.

No model is loaded, changed or re-hashed here: the registry rows are compared as text.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import ROUND_HALF_EVEN, Decimal

from app.repositories.diagnostic_traceability_repository import DiagnosticTraceabilityRepository

logger = logging.getLogger(__name__)

# modality -> (ai_models.model_code, ai_models.modality, diagnostic_requests.diagnostic_type)
RADIOLOGY_REGISTRY = {
    "brain_mri": ("BRAIN_MRI_TUMOR", "MRI", "BRAIN_MRI"),
    "chest_xray": ("CHEST_XRAY_PNEUMONIA", "XRAY", "CHEST_XRAY"),
    "kidney_ct": ("KIDNEY_CT_CLASSIFIER", "CT", "KIDNEY_CT"),
}

_AGENT_VERSION = re.compile(r"(?P<file>[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.keras)@sha256:(?P<hash>[0-9a-f]{16})")
_CONFIDENCE_STEP = Decimal("0.0001")   # ai_predictions.confidence_score is decimal(5,4)


class ModelVersionNotRegisteredError(RuntimeError):
    """The result's model_version is not an active registered version of its modality's model."""


@dataclass(frozen=True, slots=True)
class ResolvedModelVersion:
    model_version_id: int
    diagnostic_type: str


def parse_agent_model_version(model_version: str) -> tuple[str, str] | None:
    match = _AGENT_VERSION.fullmatch(model_version.strip())
    return (match["file"], match["hash"]) if match else None


def to_confidence_score(confidence: Decimal) -> Decimal:
    score = confidence.quantize(_CONFIDENCE_STEP, rounding=ROUND_HALF_EVEN)
    if not Decimal(0) <= score <= Decimal(1):
        raise ValueError("confidence must be between 0 and 1.")
    return score


class DiagnosticTraceabilityRecorder:
    def __init__(self, repository: DiagnosticTraceabilityRepository) -> None:
        self.repository = repository

    def resolve(self, *, modality: str, model_version: str) -> ResolvedModelVersion:
        entry = RADIOLOGY_REGISTRY.get(modality)
        parsed = parse_agent_model_version(model_version)
        if entry is None or parsed is None:
            raise ModelVersionNotRegisteredError("The model version is not a registered frozen model version.")
        model_code, registry_modality, diagnostic_type = entry
        file_name, short_hash = parsed
        versions = [
            v for v in self.repository.find_active_versions(
                model_code=model_code, modality=registry_modality, version_label="sha256:" + short_hash)
            if (v.artifact_uri or "").replace("\\", "/").rsplit("/", 1)[-1] == file_name
        ]
        if len(versions) != 1:
            raise ModelVersionNotRegisteredError("The model version is not a registered frozen model version.")
        return ResolvedModelVersion(versions[0].model_version_id, diagnostic_type)

    def record(
        self,
        *,
        resolved: ResolvedModelVersion,
        provider_id: int,
        patient_id: int | None,
        encounter_id: int | None,
        radiology_report_id: int,
        classification: str,
        confidence: Decimal,
        probabilities_json: str,
        requested_by: int | None = None,
    ) -> int | None:
        """Insert the request and its prediction in the caller's transaction. Returns request_id, or None when
        the result has no patient yet (diagnostic_requests.patient_id is NOT NULL)."""
        if patient_id is None:
            logger.info("diagnostic_traceability_deferred reason=no_patient radiology_report_id=%s",
                        radiology_report_id)
            return None
        request = self.repository.create_request(
            diagnostic_type=resolved.diagnostic_type,
            patient_id=patient_id,
            provider_id=provider_id,
            encounter_id=encounter_id,
            radiology_report_id=radiology_report_id,
            requested_by=requested_by,
            completed_at=datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0),
        )
        self.repository.create_prediction(
            request_id=request.request_id,
            model_version_id=resolved.model_version_id,
            predicted_label=classification,
            confidence_score=to_confidence_score(confidence),
            probabilities_json=probabilities_json,
        )
        return int(request.request_id)
