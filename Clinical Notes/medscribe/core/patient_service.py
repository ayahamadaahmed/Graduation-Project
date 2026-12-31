"""Patient identification and the patient's approved history, for the Doctor Workspace (before a consultation is recorded).

* ``search``   permission ``patients:view``. A name (at least two letters) or a 14-digit Egyptian National ID. Only the doctor's own patients
               are found (the store decides: an active care relationship in the doctor's tenant). A National ID is looked up through its
               keyed fingerprint (``patient_identity``) and never stored, logged or returned.
* ``get``      permission ``patients:view``. One patient, or NOT_FOUND -- the same answer for "unknown" and "not your patient".
* ``require``  no permission of its own: used before a consultation (a voice session, a typed note) is opened, so every consultation is
               bound to a patient the doctor may see. Knowing a reference is not access.
* ``register`` permission ``patients:register`` AND registration switched on for this server (a separate authorization of the demo) AND the
               request's own ``fictional: true``. Registers a FICTIONAL patient and starts the registering doctor's care relationship. A
               National ID already in the tenant is refused without saying whose it is; the same request sent again (same Idempotency-Key)
               returns the patient registered the first time.
* ``history``  permissions ``patients:view`` and ``patient_history:view``. The patient's previous APPROVED notes (the approved version's own
               statements, nothing reworded or summarised by a model) and recorded lab results, always labelled as history, never as
               something said in the current consultation. No model is called.

Nothing here sends anything to a speech or language-model provider: a consultation carries only the opaque patient reference.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Callable, Optional

from medscribe.core.patient_identity import NationalIdFingerprint
from medscribe.domain.enums import ErrorCode, NoteStatus
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.patient import (
    MAX_HISTORY_NOTES,
    ApprovedNoteSummary,
    PatientHistoryOverview,
    PatientSearchRequest,
    PatientSearchResponse,
    PatientSummary,
    RegisterPatientRequest,
    display_name_of,
    looks_like_national_id,
    name_key,
    parse_national_id,
    shown_name,
)
from medscribe.domain.review import ReviewerContext
from medscribe.domain.types import PERM_HISTORY_VIEW, PERM_PATIENT_REGISTER, PERM_PATIENT_VIEW
from medscribe.ports.note_listing import ApprovedNotesOfPatient
from medscribe.ports.note_repository import NoteRepository
from medscribe.ports.patient_directory import NewPatient, PatientAlreadyRegistered, PatientDirectory, PatientRecord

_DENIED = "The caller is not permitted to perform this action."
NOT_YOUR_PATIENT = "The patient was not found among your patients."
_NO_KEY = "Searching and registering by National ID is not set up on this server (no National ID key). Search by name."
_REGISTRATION_OFF = "Registering patients is switched off on this server."
_ALREADY = ("A patient with this National ID is already registered in this clinic. Search for them first; if they are not among your "
            "patients, ask the clinic administrator to give you access. Registering them again is not possible.")
_CHOOSE_PATIENT = "Choose the patient first: every consultation belongs to one patient."


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def summary_of(record: PatientRecord) -> PatientSummary:
    return PatientSummary(
        patient_ref=record.patient_ref,
        name=shown_name(record.display_name),
        sex=record.sex if record.sex in {"female", "male", "other", "unknown"} else None,
        birth_year=record.birth_year if record.birth_year is not None else (record.birth_date.year if record.birth_date else None),
        birth_date=record.birth_date,
        national_id_last4=record.national_id_last4,
        preferred_language=record.preferred_language if record.preferred_language in {"ar", "en"} else None,
        registered_at=record.registered_at,
    )


def new_patient_ref() -> str:
    return "P-R-" + uuid.uuid4().hex[:12].upper()


def _texts(items) -> list[str]:
    return [item.text for item in items if item is not None]


def summary_of_approved(draft) -> Optional[ApprovedNoteSummary]:
    """The approved version's own statements, or None when the note is not (or no longer) an approved note."""

    approval = draft.approval

    if draft.status is not NoteStatus.APPROVED or approval is None or not 1 <= approval.version <= len(draft.versions):
        return None

    soap = draft.versions[approval.version - 1].soap
    s, a, p = soap.subjective, soap.assessment, soap.plan

    return ApprovedNoteSummary(
        note_id=draft.note_id,
        approved_at=approval.approved_at,
        approved_by_ref=approval.approved_by_ref,
        encounter_ref=draft.encounter_ref,
        chief_complaint=_texts([s.chief_complaint]),
        conditions=_texts(a.diagnoses) + _texts(a.clinician_assessment) + _texts(s.relevant_history),
        investigations=_texts(p.investigations),
        medications=_texts(p.medications) + _texts(s.current_medications),
        allergies=_texts(s.allergies),
        follow_up=_texts(p.follow_up),
    )


@dataclass(frozen=True)
class Registered:
    patient: PatientSummary
    created: bool                      # False: the same registration was sent again and the first one is returned


class PatientService:

    def __init__(
        self,
        directory: PatientDirectory,
        notes: NoteRepository,
        approved_notes: ApprovedNotesOfPatient,
        *,
        fingerprint: Optional[NationalIdFingerprint] = None,
        registration_enabled: bool = False,
        binds_consultations: bool = True,
        new_ref: Callable[[], str] = new_patient_ref,
    ) -> None:
        self._directory = directory
        self._notes = notes
        self._approved = approved_notes
        self._fingerprint = fingerprint
        self._registration_enabled = registration_enabled
        self.binds_consultations = binds_consultations
        self._new_ref = new_ref

    # ---- what this server offers (for the page) ---------------------------------------------------------------------------------------

    @property
    def national_id_enabled(self) -> bool:
        return self._fingerprint is not None

    @property
    def registration_enabled(self) -> bool:
        return self._registration_enabled and self._fingerprint is not None

    # ---- helpers ----------------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext, *permissions: str) -> None:
        if not isinstance(ctx, ReviewerContext) or any(p not in ctx.permissions for p in permissions):
            raise _denied()

    async def _record(self, ctx: ReviewerContext, patient_ref: str) -> PatientRecord:
        record = await self._directory.get(ctx.tenant_id, ctx.doctor_ref, patient_ref)

        if record is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, NOT_YOUR_PATIENT)

        return record

    # ---- the operations ---------------------------------------------------------------------------------------------------------------

    async def search(self, ctx: ReviewerContext, request: PatientSearchRequest) -> PatientSearchResponse:
        self._authorize(ctx, PERM_PATIENT_VIEW)

        if looks_like_national_id(request.query):
            if self._fingerprint is None:
                raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, _NO_KEY)

            found = await self._directory.search(ctx.tenant_id, ctx.doctor_ref, national_id_fingerprint=self._fingerprint.of(request.query),
                                                 limit=request.limit)

            return PatientSearchResponse(searched_by="national_id", items=[summary_of(r) for r in found])

        key = name_key(request.query)

        if sum(c.isalpha() for c in key) < 2:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "Search by at least two letters of the name, or by the 14-digit National ID.")

        found = await self._directory.search(ctx.tenant_id, ctx.doctor_ref, name_key=key, limit=request.limit)

        return PatientSearchResponse(searched_by="name", items=[summary_of(r) for r in found])

    async def get(self, ctx: ReviewerContext, patient_ref: str) -> PatientSummary:
        self._authorize(ctx, PERM_PATIENT_VIEW)

        return summary_of(await self._record(ctx, patient_ref))

    async def require(self, ctx: ReviewerContext, patient_ref: Optional[str]) -> None:
        """Refuse a consultation that names no patient (when consultations are bound) or a patient the doctor may not see."""

        if not isinstance(ctx, ReviewerContext):
            raise _denied()

        if patient_ref is None:
            if self.binds_consultations:
                raise WorkflowError(ErrorCode.INVALID_INPUT, _CHOOSE_PATIENT)

            return

        await self._record(ctx, patient_ref)

    async def register(self, ctx: ReviewerContext, request: RegisterPatientRequest, *, idempotency_key: str) -> Registered:
        self._authorize(ctx, PERM_PATIENT_REGISTER)

        if not self._registration_enabled:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, _REGISTRATION_OFF)

        if self._fingerprint is None:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, _NO_KEY)

        facts = parse_national_id(request.national_id)
        ref = self._new_ref()
        patient = NewPatient(
            patient_ref=ref,
            display_name=display_name_of(request.full_name),
            name_key=name_key(request.full_name),
            sex=facts.sex,
            birth_date=facts.birth_date,
            preferred_language=request.preferred_language,
            national_id_fingerprint=self._fingerprint.of(request.national_id),
            national_id_last4=facts.last4,
            fingerprint_key_id=self._fingerprint.key_id,
            registration_key=idempotency_key,
        )

        try:
            record = await self._directory.register(ctx.tenant_id, ctx.doctor_ref, patient)
        except PatientAlreadyRegistered:
            raise WorkflowError(ErrorCode.ALREADY_EXISTS, _ALREADY) from None

        return Registered(summary_of(record), created=record.patient_ref == ref)

    async def history(self, ctx: ReviewerContext, patient_ref: str, *, limit: int = 10) -> PatientHistoryOverview:
        self._authorize(ctx, PERM_PATIENT_VIEW, PERM_HISTORY_VIEW)

        if not 1 <= limit <= MAX_HISTORY_NOTES:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_HISTORY_NOTES}.")

        record = await self._record(ctx, patient_ref)
        notes: list[ApprovedNoteSummary] = []

        for note_id in await self._approved.approved_note_ids(ctx.tenant_id, patient_ref, limit=limit):
            stored = await self._notes.get(ctx.tenant_id, note_id)

            if stored is None or stored.draft.tenant_id != ctx.tenant_id or stored.draft.patient_ref != patient_ref:
                continue

            summary = summary_of_approved(stored.draft)

            if summary is not None:
                notes.append(summary)

        notes.sort(key=lambda n: (n.approved_at, n.note_id), reverse=True)
        conditions: list[str] = []
        seen: set[str] = set()

        for note in notes:
            for condition in note.conditions:
                if name_key(condition) not in seen:
                    seen.add(name_key(condition))
                    conditions.append(condition)

        labs = await self._directory.lab_results(ctx.tenant_id, ctx.doctor_ref, patient_ref)

        return PatientHistoryOverview(
            patient=summary_of(record), approved_notes=notes, conditions=conditions, lab_results=labs or [], labs_available=labs is not None,
        )
