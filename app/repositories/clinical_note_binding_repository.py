"""Read-only proof of one consultation's ownership AND branch authorization, for the clinical-note binding resolver (B1.3, extended by B1.4.1).

ONE parameterized SELECT answers eight yes/no questions and returns nothing else: no name, phone, national ID, note, status text or date ever leaves the
database, so the caller cannot leak what it never receives. Every condition carries the verified provider (the tenant), so a row of another provider is
never matched, whatever ids the caller sends. Every id must already be a positive ``int`` (anything else raises ``TypeError`` before a query is built); no SQL
text is assembled from input. Nothing here writes, flushes or commits.

    doctor_active        the doctor exists, belongs to this provider and is active
    doctor_verified      that doctor's verification status is 'verified' (B1.4.1, decision of 2026-11-30)
    profile_active       the patient has an ACTIVE profile at this provider
    appointment_eligible the appointment belongs to this provider, doctor AND patient, and its status is confirmed or completed
    branch_in_scope      the appointment is at a branch the VERIFIED staff context was granted (the ids come from ``StaffScope.branch_ids``, never from the client)
    branch_active        that branch exists, belongs to this provider and is active
    doctor_assigned      an ACTIVE doctor_branches row links this doctor to the appointment's branch
    encounter_ok         (only when an encounter is given) the encounter belongs to this provider, doctor AND patient, is not cancelled, and is either not
                         linked to an appointment or linked to THIS appointment, and is at no branch or at a granted one

``ehr_encounters.appointment_id`` has no foreign key (B0), so the encounter is never trusted through it alone: the appointment is proven separately in the
appointments table, and an encounter that names a DIFFERENT appointment is refused.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from sqlalchemy import case, exists, literal_column, select
from sqlalchemy.orm import Session

from app.clinical_notes.entity_ids import entity_id as _require_id
from app.clinical_notes.booking_tables import appointments as _appointments
from app.models.branch import Branch
from app.models.doctor import Doctor, DoctorBranch
from app.models.ehr_encounter import EHREncounter
from app.models.patient_provider_profile import PatientProviderProfile

# the same rule as today's care relationship (decision D-B1-2); never widened here
APPROVED_APPOINTMENT_STATUSES = ("confirmed", "completed")
INELIGIBLE_ENCOUNTER_STATUSES = ("cancelled",)
REQUIRED_DOCTOR_VERIFICATION = "verified"
MAX_BRANCH_IDS = 100                     # the Provider Admin route cannot grant more than 100 branches to one member; a larger set is refused (fail closed), never truncated


@dataclass(frozen=True)
class BindingFacts:
    doctor_active: bool
    profile_active: bool
    appointment_eligible: bool
    encounter_ok: Optional[bool]          # None: no encounter was asked about
    # B1.4.1: every one defaults to False, so a reader that forgets to answer them refuses (fail closed), never authorizes
    doctor_verified: bool = False
    branch_in_scope: bool = False
    branch_active: bool = False
    doctor_assigned: bool = False

    @property
    def all_ok(self) -> bool:
        return (self.doctor_active and self.doctor_verified and self.profile_active and self.appointment_eligible and self.branch_in_scope
                and self.branch_active and self.doctor_assigned and self.encounter_ok is not False)


def _flag(condition) -> object:
    return case((condition, 1), else_=0)


def _require_branch_ids(value: object) -> list[int]:
    """The granted branches of the VERIFIED staff context: a non-empty, bounded ``frozenset`` of integer ids. Anything else, an empty set and ``None``
    (the all-branches value of a Provider Admin) included, raises before a query is built: no grant means no access, never 'every branch'."""
    if not isinstance(value, frozenset):
        raise TypeError("branch_ids must be a frozenset of integer ids")
    if not value:
        raise ValueError("branch_ids is empty: a doctor without a branch grant reaches no consultation")
    if len(value) > MAX_BRANCH_IDS:
        raise ValueError("branch_ids is larger than the allowed maximum")
    for item in value:
        _require_id("branch_ids item", item)
    return sorted(value)                       # deterministic parameter order


class ClinicalNoteBindingRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    @staticmethod
    def statement(*, provider_id: int, doctor_id: int, patient_id: int, appointment_id: int, branch_ids: frozenset, encounter_id: Optional[int]):
        granted = _require_branch_ids(branch_ids)
        provider_id = _require_id("provider_id", provider_id)
        doctor_id = _require_id("doctor_id", doctor_id)
        patient_id = _require_id("patient_id", patient_id)
        appointment_id = _require_id("appointment_id", appointment_id)
        a = _appointments.c
        one = literal_column("1")
        # the consultation itself, named by all four ids: every branch fact below is about THIS appointment of THIS provider, doctor and patient
        mine = (a.id == appointment_id, a.provider_id == provider_id, a.doctor_id == doctor_id, a.patient_id == patient_id)
        columns = [
            _flag(exists(select(one).select_from(Doctor).where(
                Doctor.id == doctor_id, Doctor.provider_id == provider_id, Doctor.is_active == True))).label("doctor_active"),  # noqa: E712
            _flag(exists(select(one).select_from(Doctor).where(
                Doctor.id == doctor_id, Doctor.provider_id == provider_id, Doctor.verification_status == REQUIRED_DOCTOR_VERIFICATION))).label("doctor_verified"),
            _flag(exists(select(one).select_from(PatientProviderProfile).where(
                PatientProviderProfile.provider_id == provider_id, PatientProviderProfile.patient_id == patient_id,
                PatientProviderProfile.is_active == True))).label("profile_active"),  # noqa: E712
            _flag(exists(select(one).select_from(_appointments).where(
                a.id == appointment_id, a.provider_id == provider_id, a.doctor_id == doctor_id, a.patient_id == patient_id,
                a.status.in_(APPROVED_APPOINTMENT_STATUSES)))).label("appointment_eligible"),
            _flag(exists(select(one).select_from(_appointments).where(*mine, a.branch_id.in_(granted)))).label("branch_in_scope"),
            _flag(exists(select(one).select_from(_appointments).join(
                Branch, (Branch.id == a.branch_id) & (Branch.provider_id == a.provider_id)).where(*mine, Branch.is_active == True))).label("branch_active"),  # noqa: E712
            _flag(exists(select(one).select_from(_appointments).join(
                DoctorBranch, (DoctorBranch.provider_id == a.provider_id) & (DoctorBranch.doctor_id == a.doctor_id) & (DoctorBranch.branch_id == a.branch_id)
            ).where(*mine, DoctorBranch.is_active == True))).label("doctor_assigned"),  # noqa: E712
        ]
        if encounter_id is not None:
            encounter_id = _require_id("encounter_id", encounter_id)
            columns.append(_flag(exists(select(one).select_from(EHREncounter).where(
                EHREncounter.id == encounter_id, EHREncounter.provider_id == provider_id, EHREncounter.patient_id == patient_id,
                EHREncounter.doctor_id == doctor_id,
                (EHREncounter.appointment_id.is_(None)) | (EHREncounter.appointment_id == appointment_id),
                (EHREncounter.branch_id.is_(None)) | (EHREncounter.branch_id.in_(granted)),
                EHREncounter.status.notin_(INELIGIBLE_ENCOUNTER_STATUSES)))).label("encounter_ok"))
        return select(*columns)

    def check(self, *, provider_id: int, doctor_id: int, patient_id: int, appointment_id: int, branch_ids: frozenset,
              encounter_id: Optional[int] = None) -> BindingFacts:
        row = self.session.execute(self.statement(
            provider_id=provider_id, doctor_id=doctor_id, patient_id=patient_id, appointment_id=appointment_id, branch_ids=branch_ids,
            encounter_id=encounter_id)).one()
        return BindingFacts(
            doctor_active=bool(row.doctor_active), profile_active=bool(row.profile_active), appointment_eligible=bool(row.appointment_eligible),
            encounter_ok=bool(row.encounter_ok) if encounter_id is not None else None,
            doctor_verified=bool(row.doctor_verified), branch_in_scope=bool(row.branch_in_scope), branch_active=bool(row.branch_active),
            doctor_assigned=bool(row.doctor_assigned))
