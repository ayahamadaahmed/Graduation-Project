"""A ``PatientDirectory`` in memory (tests and the in-memory demo): the same rules as the SQL store, nothing written anywhere.

A doctor sees a patient only through a care relationship (``allow``, or registering the patient). Every search is recorded in ``lookups``
the way the SQL store's audit trail records it: the kind of search, the doctor, how many were found -- never the query.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable, Optional

from medscribe.domain.patient import LabResultSummary, shown_name
from medscribe.domain.patient import name_key as key_of
from medscribe.ports.patient_directory import NewPatient, PatientAlreadyRegistered, PatientRecord


@dataclass
class _Stored:
    record: PatientRecord
    name_key: str
    fingerprint: Optional[bytes] = None
    registered_by: Optional[str] = None
    registration_key: Optional[str] = None


@dataclass(frozen=True)
class Lookup:
    tenant_id: str
    doctor_ref: str
    kind: str                       # "name", "national_id", "history"
    patient_ref: Optional[str]
    found: int


class InMemoryPatientDirectory:

    def __init__(self, *, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 on_register: Optional[Callable[[str, str, str], None]] = None) -> None:
        self._on_register = on_register          # (tenant, doctor, patient): e.g. the in-memory history store's own care list
        self._patients: dict[tuple[str, str], _Stored] = {}
        self._care: set[tuple[str, str, str]] = set()
        self._now = now
        self.lookups: list[Lookup] = []

    # ---- set-up (tests and the demo) --------------------------------------------------------------------------------------------------

    def add(self, tenant_id: str, record: PatientRecord, *, fingerprint: Optional[bytes] = None) -> None:
        self._patients[(tenant_id, record.patient_ref)] = _Stored(record, key_of(shown_name(record.display_name)), fingerprint)

    def allow(self, tenant_id: str, doctor_ref: str, patient_ref: str) -> None:
        self._care.add((tenant_id, doctor_ref, patient_ref))

    def revoke(self, tenant_id: str, doctor_ref: str, patient_ref: str) -> None:
        self._care.discard((tenant_id, doctor_ref, patient_ref))

    def __len__(self) -> int:
        return len(self._patients)

    # ---- the port ---------------------------------------------------------------------------------------------------------------------

    def _visible(self, tenant_id: str, doctor_ref: str) -> list[_Stored]:
        return [s for (tenant, ref), s in self._patients.items() if tenant == tenant_id and (tenant_id, doctor_ref, ref) in self._care]

    async def search(self, tenant_id: str, doctor_ref: str, *, name_key: Optional[str] = None, national_id_fingerprint: Optional[bytes] = None,
                     limit: int = 10) -> list[PatientRecord]:
        if (name_key is None) == (national_id_fingerprint is None):
            raise ValueError("Search by a name key or by a National ID fingerprint, exactly one of them.")

        if name_key is not None:
            words = name_key.split()
            found = [s for s in self._visible(tenant_id, doctor_ref) if all(w in s.name_key for w in words)]
        else:
            found = [s for s in self._visible(tenant_id, doctor_ref) if s.fingerprint is not None and s.fingerprint == national_id_fingerprint]

        found.sort(key=lambda s: (s.name_key, s.record.patient_ref))
        result = [s.record for s in found[:limit]]
        self.lookups.append(Lookup(tenant_id, doctor_ref, "name" if name_key is not None else "national_id", None, len(result)))

        return result

    async def get(self, tenant_id: str, doctor_ref: str, patient_ref: str) -> Optional[PatientRecord]:
        stored = self._patients.get((tenant_id, patient_ref))

        return stored.record if stored is not None and (tenant_id, doctor_ref, patient_ref) in self._care else None

    async def register(self, tenant_id: str, doctor_ref: str, patient: NewPatient) -> PatientRecord:
        for (tenant, ref), stored in self._patients.items():
            if tenant == tenant_id and stored.fingerprint == patient.national_id_fingerprint:
                repeat = (stored.registered_by == doctor_ref and stored.registration_key == patient.registration_key
                          and (tenant_id, doctor_ref, ref) in self._care)
                self.lookups.append(Lookup(tenant_id, doctor_ref, "register", ref if repeat else None, int(repeat)))

                if repeat:
                    return stored.record                                    # the same registration again, by a doctor who still treats them

                raise PatientAlreadyRegistered()                            # recorded first, as the SQL store does

        record = PatientRecord(
            patient_ref=patient.patient_ref, display_name=patient.display_name, sex=patient.sex, birth_year=patient.birth_date.year,
            birth_date=patient.birth_date, national_id_last4=patient.national_id_last4, preferred_language=patient.preferred_language,
            registered_at=self._now(),
        )
        self._patients[(tenant_id, patient.patient_ref)] = _Stored(record, patient.name_key, patient.national_id_fingerprint, doctor_ref,
                                                                   patient.registration_key)
        self._care.add((tenant_id, doctor_ref, patient.patient_ref))
        self.lookups.append(Lookup(tenant_id, doctor_ref, "register", patient.patient_ref, 1))

        if self._on_register is not None:
            self._on_register(tenant_id, doctor_ref, patient.patient_ref)

        return record

    async def lab_results(self, tenant_id: str, doctor_ref: str, patient_ref: str, *, limit: int = 20) -> Optional[list[LabResultSummary]]:
        self.lookups.append(Lookup(tenant_id, doctor_ref, "history", patient_ref, 0))

        return None                                                         # no lab results are kept in memory


def demo_record(ref: str, full_name: str, sex: str, born: date, last4: Optional[str] = None, language: str = "ar") -> PatientRecord:
    return PatientRecord(patient_ref=ref, display_name="SYNTH " + full_name, sex=sex, birth_year=born.year, birth_date=born,
                         national_id_last4=last4, preferred_language=language)
