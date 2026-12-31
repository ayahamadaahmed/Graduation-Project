"""The upcoming appointments of one PROVEN mobile, at whatever provider they are.

A one-time code belongs to one provider (``otp_verifications.provider_id``), and so does the credential it gives. That is not changed: there is no code and no
credential for "all providers". What a right code proves, though, is control of the mobile itself, and every appointment is tied to a mobile. So a credential of
the provider that sent the code, re-checked here against its stored challenge, may LIST the appointments of that same mobile, and nothing more:

  * ``places``  before the code: the ids of the providers where this mobile has a current appointment. For the server only, to know who can send the code.
  * ``read``    after it: the appointments themselves. The credential must be live, allow ``view`` and be of exactly this mobile.
  * changing one still needs the credential of ITS OWN provider for that operation; nothing here writes or gives a credential.

A mobile is often shared in a family. Its code then proves the mobile and not whose appointment it is, so ``read`` answers "identity" WITHOUT the appointments
unless everything points to one person: all of them are of one patient, that patient's own record has this mobile, and no other patient's record has it. The
patient's national ID (or the number of the one appointment) then opens the appointments of that person only. The national ID is compared as its keyed hash;
it is never stored, logged or given back.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.repositories.phone_appointment_repository import PhoneAppointmentRepository
from app.security.patient_auth import decode_patient_token, hash_phone
from app.security.tokens import TokenError
from app.services.patient_service import PatientService

MAX_ROWS = 20


class NotProven(PermissionError):
    """The credential is not one of this mobile that may view its appointments."""


@dataclass(frozen=True)
class Owned:
    status: Literal["ok", "identity", "wrong"]          # identity: whose they are is not certain. wrong: the national ID or number given fits none of them
    rows: tuple[dict[str, Any], ...] = ()


class MobileAppointmentsService:
    def __init__(self, *, phones: PhoneAppointmentRepository, verification: Any, identity: Any, settings: Any, timezone: str = "Africa/Cairo") -> None:
        self.phones, self.verification, self.identity, self.settings, self.timezone = phones, verification, identity, settings, timezone

    def _today(self):
        return datetime.now(ZoneInfo(self.timezone)).date()

    def places(self, *, phone: str, provider_ids: Iterable[int]) -> list[int]:
        """The nearest appointment's provider first."""
        return self.phones.providers_of(phone=PatientService._normalize_phone(phone), provider_ids=list(provider_ids), from_date=self._today())

    def _prove(self, token: str | None, provider_id: int, phone: str) -> None:
        if not token:
            raise NotProven("no credential")
        try:
            # the service it was given to is that provider's own session, inside this server; every other claim is checked against the stored challenge
            claims = self.verification.authorize(provider_id=provider_id, service_name=decode_patient_token(token, settings=self.settings).service, token=token)
        except (HTTPException, TokenError, ValueError) as exc:
            raise NotProven("refused") from exc
        if "view" not in claims.operations or not hmac.compare_digest(hash_phone(self.settings, phone), claims.phone_hash):
            raise NotProven("another mobile or operation")

    def read(self, *, token: str | None, provider_id: int, phone: str, provider_ids: Iterable[int], national_id: str | None = None, reference: str | None = None) -> Owned:
        phone, today, allowed = PatientService._normalize_phone(phone), self._today(), list(provider_ids)
        self._prove(token, provider_id, phone)
        rows = [dict(row, provider_id=place) for place in self.phones.providers_of(phone=phone, provider_ids=allowed, from_date=today)
                for row in self.phones.list_for_phone(provider_id=place, phone=phone, from_date=today, limit=MAX_ROWS)]
        rows.sort(key=lambda row: (row["scheduled_date"], row["start_time"]))
        if not rows:
            return Owned("ok")
        if reference is not None:                                      # number, mobile and code: the proof that opens one appointment by its number
            mine = [row for row in rows if row["appointment_reference"].upper() == reference.strip().upper()]
            return Owned("ok", tuple(mine)) if mine else Owned("wrong")
        people = self.phones.people(sorted({row["patient_id"] for row in rows if row["patient_id"] is not None}))
        if national_id is not None:
            try:
                given = self.identity.hash_national_id(national_id)
            except ValueError:
                return Owned("wrong")
            owners = {number for number, (stored, _phone) in people.items() if hmac.compare_digest(stored, given)}
            mine = [row for row in rows if row["patient_id"] in owners]
            return Owned("ok", tuple(mine[:MAX_ROWS])) if mine else Owned("wrong")
        if not self._one_person(rows, people, phone):
            return Owned("identity")
        return Owned("ok", tuple(rows[:MAX_ROWS]))

    def _one_person(self, rows: list[dict[str, Any]], people: dict[int, tuple[str, str]], phone: str) -> bool:
        owners = {row["patient_id"] for row in rows}
        if len(owners) != 1 or not owners <= people.keys():
            return False
        (owner,) = owners
        try:
            own = PatientService._normalize_phone(people[owner][1])
        except HTTPException:
            return False
        return own == phone and self.phones.patients_with(phone) <= {owner}
