"""Permission codes and branch scope (P2-18). The codes come from the approved matrix (plan section 6q); default deny.

  * a Provider Admin holds every permission on every branch of their own provider by role (no rows needed);
  * every other staff role needs an explicit grant of the code AND, for branch-bound work, a grant of the branch;
  * some codes can never be granted to anyone but the Provider Admin or a system identity (slot generation, staff management);
  * the working-hours permission is an exceptional grant: default none, and every use is audited.
"""
from dataclasses import dataclass
from uuid import UUID

AVAILABILITY_VIEW = "availability.view"
SLOT_ADD = "availability.slot.add"
SLOT_BLOCK = "availability.slot.block"
DOCTOR_UNAVAILABLE = "availability.doctor.unavailable"
WORKING_HOURS_MANAGE = "availability.working_hours.manage"
BOOKING_VIEW = "booking.view"
BOOKING_CREATE = "booking.create"
BOOKING_CANCEL = "booking.cancel"
BOOKING_RESCHEDULE = "booking.reschedule"
PATIENT_LOOKUP = "patient.lookup"
# Step 1 staff EHR read (2026-11-22): lab staff may read lab reports of their granted branches only with this grant
EHR_LAB_REPORT_VIEW = "ehr.lab_report.view"
# Step 2 AI conversation storage (2026-11-22): handle the human escalations of AI conversations (list, acknowledge, resolve)
AI_ESCALATION_MANAGE = "ai.escalation.manage"
# B1 clinical notes (2026-11-30, decision F1): four explicit, default-deny codes for the responsible doctor ONLY. They are never granted
# automatically, never grantable to any other role, and a Provider Admin may manage the grants but can never use them on a doctor's behalf.
CLINICAL_NOTES_GENERATE = "clinical_notes.generate"
CLINICAL_NOTES_VIEW = "clinical_notes.view"
CLINICAL_NOTES_EDIT = "clinical_notes.edit"
CLINICAL_NOTES_APPROVE = "clinical_notes.approve"

RECEPTIONIST_GRANTABLE = frozenset({
    AVAILABILITY_VIEW, SLOT_ADD, SLOT_BLOCK, DOCTOR_UNAVAILABLE, WORKING_HOURS_MANAGE,
    BOOKING_VIEW, BOOKING_CREATE, BOOKING_CANCEL, BOOKING_RESCHEDULE, PATIENT_LOOKUP,
    AI_ESCALATION_MANAGE,
})
# Doctor and lab staff: the permission matrix for them is still open (decision F1), so only read access can be granted for now.
READ_ONLY_GRANTABLE = frozenset({AVAILABILITY_VIEW, BOOKING_VIEW, PATIENT_LOOKUP})
# lab staff: the same read-only codes plus the lab-report read (never radiology, never visits)
LAB_STAFF_GRANTABLE = READ_ONLY_GRANTABLE | frozenset({EHR_LAB_REPORT_VIEW})
# doctor: the four clinical-note codes (B1, decision F1) on top of the read-only codes; nobody else can be granted them
DOCTOR_NOTES_GRANTABLE = frozenset({CLINICAL_NOTES_GENERATE, CLINICAL_NOTES_VIEW, CLINICAL_NOTES_EDIT, CLINICAL_NOTES_APPROVE})

GRANTABLE_BY_ROLE: dict[str, frozenset[str]] = {
    "receptionist": RECEPTIONIST_GRANTABLE,
    "doctor": READ_ONLY_GRANTABLE | DOCTOR_NOTES_GRANTABLE,
    "lab_staff": LAB_STAFF_GRANTABLE,
}
# never grantable: slot generation (job identity and Provider Admin only) and staff or permission management (Provider Admin only)
NEVER_GRANTABLE = frozenset({"availability.generation.run", "staff.manage", "staff.permissions.manage"})
ALL_CODES = frozenset().union(*GRANTABLE_BY_ROLE.values()) | NEVER_GRANTABLE


@dataclass(frozen=True)
class StaffScope:
    """What one verified staff member may do, read from the database on every request that needs it (revocation is immediate)."""

    role: str
    provider_id: UUID
    permissions: frozenset[str]
    branch_ids: frozenset[UUID] | None      # None = every branch of the provider (Provider Admin)

    @property
    def all_branches(self) -> bool:
        return self.branch_ids is None

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def can_branch(self, branch_id: UUID) -> bool:
        return self.branch_ids is None or branch_id in self.branch_ids