"""Model registry reads and request/prediction inserts (Folder 20.2b).

Column-level least privilege (Folder 20.2b grant set B): the resolver reads only ai_models (model_id, model_code,
modality, is_active) and ai_model_versions (model_version_id, model_id, version_label, artifact_uri, status), and
the recorder only INSERTs diagnostic_requests and ai_predictions. Nothing here selects, updates or deletes request or
prediction rows.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Select, select, true
from sqlalchemy.orm import Session

from app.models.ai_model_registry import AIModel, AIModelVersion
from app.models.ai_prediction import AIPrediction
from app.models.diagnostic_request import DiagnosticRequest


@dataclass(frozen=True, slots=True)
class RegisteredVersion:
    model_version_id: int
    artifact_uri: str | None


def active_versions_query(*, model_code: str, modality: str, version_label: str) -> Select:
    """The resolver's registry read.

    20.2b r2: the bit column is compared with ``== true()``, which SQL Server receives as ``is_active = 1``.
    r1 used ``is_(True)``, which the mssql dialect renders as ``is_active IS 1``: error 102 (incorrect syntax).
    """
    return (
        select(AIModelVersion.model_version_id, AIModelVersion.artifact_uri)
        .join(AIModel, AIModel.model_id == AIModelVersion.model_id)
        .where(
            AIModel.model_code == model_code,
            AIModel.modality == modality,
            AIModel.is_active == true(),
            AIModelVersion.version_label == version_label,
            AIModelVersion.status == "active",
        )
    )


class DiagnosticTraceabilityRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def find_active_versions(self, *, model_code: str, modality: str, version_label: str) -> list[RegisteredVersion]:
        rows = self.session.execute(
            active_versions_query(model_code=model_code, modality=modality, version_label=version_label)
        ).all()
        return [RegisteredVersion(int(r.model_version_id), r.artifact_uri) for r in rows]

    def create_request(
        self,
        *,
        diagnostic_type: str,
        patient_id: int,
        provider_id: int,
        encounter_id: int | None,
        radiology_report_id: int,
        requested_by: int | None,
        completed_at: datetime,
    ) -> DiagnosticRequest:
        request = DiagnosticRequest(
            diagnostic_type=diagnostic_type,
            patient_id=patient_id,
            provider_id=provider_id,
            encounter_id=encounter_id,
            radiology_report_id=radiology_report_id,
            requested_by=requested_by,
            priority="routine",
            status="ai_completed",
            completed_at=completed_at,
        )
        self.session.add(request)
        self.session.flush()   # INSERT + SCOPE_IDENTITY() in one batch (mssql+pyodbc dialect)
        return request

    def create_prediction(
        self,
        *,
        request_id: int,
        model_version_id: int,
        predicted_label: str,
        confidence_score: Decimal,
        probabilities_json: str,
    ) -> AIPrediction:
        prediction = AIPrediction(
            request_id=request_id,
            model_version_id=model_version_id,
            predicted_label=predicted_label,
            confidence_score=confidence_score,
            probabilities_json=probabilities_json,
        )
        self.session.add(prediction)
        self.session.flush()
        return prediction
