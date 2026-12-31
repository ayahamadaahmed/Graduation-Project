"""Typed errors for the Clinical Notes Agent.

Error messages are deliberately PHI-free: they must never embed transcript
text, patient data or model output, so they are safe to log and to return to
callers.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .enums import ErrorCode

# Codes where retrying the same request may succeed.
_RETRYABLE = frozenset({ErrorCode.LLM_TIMEOUT, ErrorCode.LLM_UNAVAILABLE, ErrorCode.INTEGRATION_FAILED})  # sending again with the same key is safe


class ErrorInfo(BaseModel):
    """Error contract returned to the API layer / frontend."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: ErrorCode
    message: str
    retryable: bool = False


class ClinicalNotesError(Exception):
    """Base class. Carries a stable ``code`` and a PHI-free ``message``."""

    def __init__(self, code: ErrorCode, message: str, *, details: list[dict] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details  # optional PHI-free facts about the failure (a layer, a short code, a few numbers), returned beside the message

    @property
    def retryable(self) -> bool:
        return self.code in _RETRYABLE

    def to_info(self) -> ErrorInfo:
        return ErrorInfo(code=self.code, message=self.message, retryable=self.retryable)

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"[{self.code.value}] {self.message}"


class InvalidConsultationInput(ClinicalNotesError):
    pass


class LLMError(ClinicalNotesError):
    pass


class AuthorizationError(ClinicalNotesError):
    pass


class WorkflowError(ClinicalNotesError):
    pass
