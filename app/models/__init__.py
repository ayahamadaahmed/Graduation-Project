from app.models.availability import DoctorAvailabilitySlot
from app.models.branch import Branch
from app.models.doctor import Doctor, DoctorBranch
from app.models.provider import Provider
from app.models.service import Service
from app.models.specialty import Specialty
from app.models.working_hours import DoctorWorkingHour
from app.models.patient import Patient
from app.models.patient_provider_profile import PatientProviderProfile
from app.models.idempotency import (
    IdempotencyRequest,
)
from app.models.diagnostic_attachment import (
    DiagnosticAttachment,
)
from app.models.lab_report import (
    LabReport,
)
from app.models.ehr_encounter import (
    EHREncounter,
)
from app.models.auth import (
    ProviderMembership,
    Role,
    UserAccount,
)
from app.models.staff_audit_log import (
    StaffAuditLog,
)
from app.models.lab_result import (
    LabResult,
)
from app.models.radiology_report import (
    RadiologyReport,
)
from app.models.diagnostic_assessment import (
    DiagnosticAssessment,
)
from app.models.patient_verification import (
    PatientVerificationChallenge,
)
from app.models.platform import (
    PlatformAdmin,
    PlatformAuditLog,
    UserAccountSecurity,
)
__all__ = [
    "Branch",
    "Doctor",
    "DoctorAvailabilitySlot",
    "DoctorBranch",
    "DoctorService",
    "Provider",
    "Service",
    "Specialty",
    "DoctorWorkingHour",
    "Patient",
    "PatientProviderProfile",
    "IdempotencyRequest",
    "ServiceSpecialty",
    "DoctorService",
    "UserAccount",
    "ProviderMembership",
    "StaffAuditLog",
    "EHREncounter",
    "DiagnosticAttachment",
    "LabReport",
    "LabResult",
    "RadiologyReport",
    "DiagnosticAssessment",
    "PatientVerificationChallenge",
    "PlatformAdmin",
    "PlatformAuditLog",
    "UserAccountSecurity",
]


# Folder 20.2b: model registry, diagnostic requests, AI predictions.
from app.models.ai_model_registry import (  # noqa: E402
    AIModel,
    AIModelVersion,
)
from app.models.diagnostic_request import (  # noqa: E402
    DiagnosticRequest,
)
from app.models.ai_prediction import (  # noqa: E402
    AIPrediction,
)

__all__ += [
    "AIModel",
    "AIModelVersion",
    "DiagnosticRequest",
    "AIPrediction",
]
