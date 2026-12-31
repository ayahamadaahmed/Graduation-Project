"""Where patients are looked up and (for the fictional demonstration) registered.

The STORE decides who may see a patient, never the caller: every read returns only patients the doctor has an active care relationship with
in the doctor's own tenant (in SQL Server: the view ``agent.v_patient_directory`` reads the doctor from the connection's session context), and
an unknown patient and a patient the doctor may not see look exactly the same (``None`` / not listed). Registering a patient also starts the
registering doctor's care relationship with them, in the same transaction.

The National ID reaches a store only as a keyed fingerprint (``medscribe.core.patient_identity``) plus its last four digits.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional, Protocol

from medscribe.domain.patient import LabResultSummary


@dataclass(frozen=True)
class PatientRecord:
    patient_ref: str
    display_name: str                  # as stored (the SYNTH marker included)
    sex: Optional[str] = None
    birth_year: Optional[int] = None
    birth_date: Optional[date] = None
    national_id_last4: Optional[str] = None
    preferred_language: Optional[str] = None
    registered_at: Optional[datetime] = None


@dataclass(frozen=True)
class NewPatient:
    patient_ref: str
    display_name: str
    name_key: str
    sex: str
    birth_date: date
    preferred_language: str
    national_id_fingerprint: bytes
    national_id_last4: str
    fingerprint_key_id: str
    registration_key: str              # the request's Idempotency-Key: the same registration sent twice gives the same patient


class PatientAlreadyRegistered(Exception):
    """A patient with this National ID is already registered in the tenant (under any doctor). Says nothing about who."""


class PatientDirectory(Protocol):

    async def search(
        self, tenant_id: str, doctor_ref: str, *, name_key: Optional[str] = None, national_id_fingerprint: Optional[bytes] = None, limit: int = 10,
    ) -> list[PatientRecord]:
        """The doctor's own patients whose name key CONTAINS ``name_key`` (every word of it), or whose National ID fingerprint is exactly
        ``national_id_fingerprint``: exactly one of the two is given. Ordered by name. Records the lookup in the audit trail (what kind of
        search, never the query itself, and how many were found)."""
        ...

    async def get(self, tenant_id: str, doctor_ref: str, patient_ref: str) -> Optional[PatientRecord]:
        """The patient, or None when unknown OR not the doctor's patient (the two are not told apart)."""
        ...

    async def register(self, tenant_id: str, doctor_ref: str, patient: NewPatient) -> PatientRecord:
        """Store the patient, their identity and the doctor's care relationship together. ``PatientAlreadyRegistered`` when the National ID
        fingerprint is already in the tenant, unless it is this same registration again (same doctor, same ``registration_key``): then the
        patient registered the first time is returned."""
        ...

    async def lab_results(self, tenant_id: str, doctor_ref: str, patient_ref: str, *, limit: int = 20) -> Optional[list[LabResultSummary]]:
        """Recorded lab results of the doctor's patient, newest first; None when this store has no lab results to read at all. Called once
        per history view, so a store with an audit trail records the view here (who, which patient, when; never what was shown)."""
        ...
