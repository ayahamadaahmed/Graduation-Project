"""Enumerations shared across the Clinical Notes domain.

All enums derive from ``str`` so they serialize to plain JSON strings and stay
Python 3.10 compatible (no ``StrEnum``).
"""
from __future__ import annotations

from enum import Enum


class Language(str, Enum):
    """Language of the consultation. ``AUTO`` means "detect it"."""

    AR = "ar"
    EN = "en"
    MIXED = "mixed"  # Arabic-English code-switching
    AUTO = "auto"


class OutputLanguage(str, Enum):
    """Language of the generated note's section labels and boilerplate.

    Clinical statements keep the wording/terminology used in the consultation.
    """

    AR = "ar"
    EN = "en"


class ArabicDialect(str, Enum):
    EGYPTIAN = "egyptian"
    MSA = "msa"
    OTHER = "other"


class Speaker(str, Enum):
    DOCTOR = "doctor"
    PATIENT = "patient"
    OTHER = "other"  # companion, nurse, interpreter, ...
    UNKNOWN = "unknown"


class SourceType(str, Enum):
    """Who the information came from. Drives what may appear in A and P."""

    PATIENT_REPORTED = "patient_reported"
    CLINICIAN_OBSERVED = "clinician_observed"
    CLINICIAN_STATED = "clinician_stated"
    UNCLEAR = "unclear"  # speaker could not be established
    CLINICIAN_EDIT = "clinician_edit"  # added/modified by the reviewing doctor


class StatementCategory(str, Enum):
    CHIEF_COMPLAINT = "chief_complaint"
    HPI = "history_of_present_illness"
    SYMPTOM = "symptom"
    MEDICAL_HISTORY = "medical_history"
    CURRENT_MEDICATION = "current_medication"
    ALLERGY = "allergy"
    VITAL_SIGN = "vital_sign"
    EXAM_FINDING = "exam_finding"
    OTHER_OBSERVATION = "other_observation"
    ASSESSMENT = "assessment"
    DIAGNOSIS = "diagnosis"
    CLINICAL_IMPRESSION = "clinical_impression"
    TREATMENT_PLAN = "treatment_plan"
    PLANNED_MEDICATION = "planned_medication"
    INVESTIGATION = "investigation"
    FOLLOW_UP = "follow_up"


class MedicationContext(str, Enum):
    CURRENT = "current"  # patient is taking it now
    PLANNED_BY_CLINICIAN = "planned_by_clinician"
    DISCUSSED = "discussed"  # mentioned, no decision stated
    STOPPED = "stopped"


class NoteStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"
    REGENERATION_REQUESTED = "regeneration_requested"


class ReviewAction(str, Enum):
    GENERATED = "generated"
    EDITED = "edited"
    APPROVED = "approved"
    REJECTED = "rejected"
    REGENERATION_REQUESTED = "regeneration_requested"


class FlagType(str, Enum):
    UNSUPPORTED_STATEMENT = "unsupported_statement"
    EVIDENCE_NOT_FOUND = "evidence_not_found"
    NUMBER_MISMATCH = "number_mismatch"
    MEDICATION_MISMATCH = "medication_mismatch"
    CONTRADICTION = "contradiction"
    UNCERTAIN_TRANSCRIPTION = "uncertain_transcription"
    SOURCE_ATTRIBUTION_UNCERTAIN = "source_attribution_uncertain"
    MISSING_INFORMATION = "missing_information"
    SCHEMA_VIOLATION = "schema_violation"
    INJECTION_SUSPECTED = "injection_suspected"


class FlagSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    BLOCKING = "blocking"  # must be resolved or acknowledged before approval


class ErrorCode(str, Enum):
    EMPTY_TRANSCRIPT = "empty_transcript"
    TRANSCRIPT_TOO_LONG = "transcript_too_long"
    INVALID_INPUT = "invalid_input"
    LLM_TIMEOUT = "llm_timeout"
    LLM_UNAVAILABLE = "llm_unavailable"
    LLM_INVALID_OUTPUT = "llm_invalid_output"
    TENANT_MISMATCH = "tenant_mismatch"
    NOT_AUTHORIZED = "not_authorized"
    INVALID_TRANSITION = "invalid_transition"
    VERSION_CONFLICT = "version_conflict"
    NOT_FOUND = "not_found"
    BLOCKING_FLAGS_UNACKNOWLEDGED = "blocking_flags_unacknowledged"
    CHART_UNAVAILABLE = "chart_unavailable"
    CHART_CHANGED = "chart_changed"
    HISTORY_UNAVAILABLE = "history_unavailable"
    INTEGRATION_UNAVAILABLE = "integration_unavailable"
    INTEGRATION_FAILED = "integration_failed"
    CONSENT_REQUIRED = "consent_required"
    CONSENT_UNAVAILABLE = "consent_unavailable"
    DESTINATION_NOT_AUTHORIZED = "destination_not_authorized"
    DESTINATION_UNAVAILABLE = "destination_unavailable"
    IDEMPOTENCY_CONFLICT = "idempotency_conflict"
    ALREADY_EXISTS = "already_exists"
    AUTHENTICATION_FAILED = "authentication_failed"
    PAYLOAD_TOO_LARGE = "payload_too_large"
    INTERNAL_ERROR = "internal_error"
