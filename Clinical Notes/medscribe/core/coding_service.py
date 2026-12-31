"""Coding-suggestion workflow: draft (from the diagnoses of an approved note), then edit, confirm, discard or withdraw.

What the service guarantees:

* **Suggestions only.** The list is built in code (``coding_drafter``): for each diagnosis the doctor wrote, up to five codes of the ACTIVE reference
  whose descriptions share words with it. No model is involved, nothing is invented, no final code is ever assigned by the agent, and a code the
  reference does not contain cannot appear. The reference is imported data that a person loaded and activated; with no active version nothing is
  drafted (``INTEGRATION_UNAVAILABLE``). There is no billing, claim or export route, and no port for one.
* **Confirmed only when a clinician says so.** The doctor selects one to three codes for each diagnosis or says that no code fits; the list can
  be confirmed only when no diagnosis is undecided. ``released`` returns the confirmed list in its release shape (each diagnosis with its
  selected codes, who confirmed, when, against which reference edition) and nothing else; a draft, a discarded list and a withdrawn list are not
  released, and neither is a confirmed list whose note was changed or superseded since.
* **A clinician decides.** Drafting needs ``coding:draft``; editing, confirming, discarding and withdrawing need ``coding:decide``; reading,
  searching the reference and releasing need ``coding:view``. Only the doctor of the note can act on its list.
* **Who:** permission first (a caller without it learns nothing), then tenant (another tenant's list looks like one that does not exist), then
  the doctor: the database decides tenant and patient, the doctor of a list is decided here.
* **Consent:** the patient's consent to coding support is required to draft, edit, confirm and release. Discarding and withdrawing never need
  it. An unanswerable consent check is a refusal (``CONSENT_UNAVAILABLE``), never a yes. Searching the reference involves no patient and needs
  no consent.
* **One edition per list:** a list names the reference version it was drafted against, and a code the doctor adds is looked up in that same
  version, so activating a newer edition never changes a list that exists.
* **One live list per note:** a note has at most one list that is a draft or confirmed. Drafting again returns it. After a list is discarded or
  withdrawn, drafting makes a new one.
* **Only approved notes, still approved.** Drafts come from an approved, current note of the caller's own and name the note version they came
  from. Confirming and releasing need that note to be still approved, still current and still at that version.
* **What was reviewed is what is decided:** each decision names the revision the doctor was looking at; a newer one is ``VERSION_CONFLICT``.
* **Audit:** every change appends one event (who, when, from/to status, reason) in the same transaction as the change. A reason holds counts and
  the doctor's own note, never a diagnosis or a code.
* **Idempotency:** a decision needs an ``Idempotency-Key``. Repeating the same request returns the list as it is and adds nothing; the key
  used for a different action is ``IDEMPOTENCY_CONFLICT``. A draft is idempotent by construction.

Error messages never contain note, diagnosis or code text.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from medscribe.core.coding_drafter import diagnosis_specs, query_tokens, rank_candidates
from medscribe.domain.coding import (
    ALLOWED_ACTIONS,
    LIVE_STATUSES,
    MAX_ENTRIES,
    MAX_EVENT_REASON_CHARS,
    REASON_REQUIRED,
    CodingAction,
    CodingDecisionRequest,
    CodingEditError,
    CodingEntry,
    CodingEvent,
    CodingReferenceVersion,
    CodingSearchHit,
    CodingStatus,
    CodingSuggestions,
    ConfirmedCodes,
    EditCodingRequest,
    apply_edit,
    codes_to_look_up,
    edit_summary,
    resulting_status,
)
from medscribe.domain.enums import ErrorCode, NoteStatus
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.review import Author, ReviewerContext
from medscribe.domain.types import PERM_CODING_DECIDE, PERM_CODING_DRAFT, PERM_CODING_VIEW, utcnow
from medscribe.ports.coding_reference import MAX_POOL, CodingReference
from medscribe.ports.coding_repository import MAX_LIST, CodingRepository
from medscribe.ports.consent import ConsentPort, ConsentPurpose
from medscribe.ports.note_repository import NoteRepository

CHECK_TIMEOUT_SECONDS = 5.0
MAX_SEARCH_CHARS = 200
MAX_SEARCH_HITS = 20

_DENIED = "The caller is not permitted to perform this action."
_NOTE_NOT_FOUND = "Note not found."
_NOT_FOUND = "Coding suggestions not found."
_NO_CONFIRMED = "There are no confirmed codes for this note."
_NO_REFERENCE = "No code reference is available."
_KEY = re.compile(r"^[A-Za-z0-9_\-.:]{8,64}$")

_EDIT_ERRORS = {
    "unknown_entry": "The edit names a diagnosis that is not in the list.",
    "unknown_code": "The edit selects a code that is not in the reference version this list was drafted against.",
    "too_many_candidates": "A diagnosis can hold at most 8 candidate codes.",
    "no_change": "The edit contains no changes.",
}


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:40]


def set_id_for(tenant_id: str, note_id: str, note_version: int, sequence: int) -> str:
    """The id of the ``sequence``-th list (0, 1, ...) drafted for one version of one note: drafting twice at once makes the same id."""

    return "cs_" + _digest("set", tenant_id, note_id, str(note_version), str(sequence))


def entry_id_for(set_id: str, source_item_id: str) -> str:
    return "ent_" + _digest("entry", set_id, source_item_id)


def drafted_event_id(set_id: str) -> str:
    return "cv_" + _digest("drafted", set_id)


def decision_event_id(tenant_id: str, set_id: str, doctor_ref: str, idempotency_key: str) -> str:
    return "cv_" + _digest("decision", tenant_id, set_id, doctor_ref, idempotency_key)


@dataclass(frozen=True)
class DraftResult:
    suggestions: CodingSuggestions
    created: bool  # True when this call made the list; False when the note already had a live one, which is returned as it is


class CodingService:

    def __init__(
        self,
        repository: CodingRepository,
        notes: NoteRepository,
        reference: CodingReference,
        consent: ConsentPort,
        *,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self._repository = repository
        self._notes = notes
        self._reference = reference
        self._consent = consent
        self._now = now

    # --- helpers ---------------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext, permission: str) -> None:
        if not isinstance(ctx, ReviewerContext) or permission not in ctx.permissions:
            raise _denied()

    async def _load_note(self, ctx: ReviewerContext, note_id: str):
        record = await self._notes.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOTE_NOT_FOUND)

        if record.draft.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return record

    async def _load_approved_note(self, ctx: ReviewerContext, note_id: str):
        record = await self._load_note(ctx, note_id)
        draft = record.draft

        if draft.status is not NoteStatus.APPROVED or record.superseded_by is not None:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "Coding suggestions can only be drafted for an approved, current note.")

        if not draft.patient_ref:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note has no patient reference.")

        return record

    @staticmethod
    def _still_current(record, suggestions: CodingSuggestions) -> bool:
        """The note the list came from is still approved, still the current one, and still at the version the list was drafted from."""

        draft = record.draft

        return (
            draft.status is NoteStatus.APPROVED
            and record.superseded_by is None
            and draft.current_version.version == suggestions.note_version
        )

    async def _load(self, ctx: ReviewerContext, set_id: str) -> CodingSuggestions:
        found = await self._repository.get(ctx.tenant_id, set_id)

        if found is None or found.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

        if found.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return found

    async def _require_consent(self, ctx: ReviewerContext, patient_ref: str) -> None:
        """Fails closed: only an explicit ``True`` passes."""

        try:
            granted = await asyncio.wait_for(
                self._consent.is_granted(ctx, patient_ref, ConsentPurpose.CODING_SUPPORT), timeout=CHECK_TIMEOUT_SECONDS
            )
        except Exception:
            raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.") from None

        if granted is True:
            return

        if granted is False:
            raise AuthorizationError(ErrorCode.CONSENT_REQUIRED, "The patient's consent for coding support is not on record.")

        raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.")

    @staticmethod
    def _check_key(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not _KEY.match(idempotency_key):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An Idempotency-Key of 8 to 64 letters, digits or - _ . : is required.")

        return idempotency_key

    async def _mine_for_note(self, ctx: ReviewerContext, note_id: str) -> list[CodingSuggestions]:
        found = await self._repository.list_for_note(ctx.tenant_id, note_id)

        return [s for s in found if s.tenant_id == ctx.tenant_id and s.doctor_ref == ctx.doctor_ref]

    async def _from_reference(self, call):
        """Run a reference call. A refusal of ours passes through; anything the reference raises becomes 'unavailable' without its text."""

        try:
            return await asyncio.wait_for(call, timeout=CHECK_TIMEOUT_SECONDS)
        except WorkflowError:
            raise
        except Exception:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, _NO_REFERENCE) from None

    async def _active_version(self) -> CodingReferenceVersion:
        version = await self._from_reference(self._reference.active_version())

        if version is None:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, _NO_REFERENCE)

        return version

    # --- draft -------------------------------------------------------------------------------------------------------------

    async def draft(self, ctx: ReviewerContext, note_id: str) -> DraftResult:
        """Draft the coding suggestions of the approved note. Calling it again returns the live list (a draft or a confirmed one) when there is
        one."""

        self._authorize(ctx, PERM_CODING_DRAFT)

        record = await self._load_approved_note(ctx, note_id)
        note = record.draft

        await self._require_consent(ctx, note.patient_ref)

        existing = await self._mine_for_note(ctx, note_id)
        live = [s for s in existing if s.status in LIVE_STATUSES]

        if live:
            return DraftResult(live[0], False)

        specs = diagnosis_specs(note.current_version.soap)

        if not specs:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The note documents no diagnosis to suggest codes for.")

        if len(specs) > MAX_ENTRIES:
            raise WorkflowError(
                ErrorCode.INVALID_INPUT,
                f"The note has more than {MAX_ENTRIES} diagnoses: suggestions cannot be drafted from it without leaving some out.",
            )

        reference = await self._active_version()
        version = note.current_version.version
        set_id = set_id_for(ctx.tenant_id, note.note_id, version, len(existing))
        entries = []

        for spec in specs:
            tokens = query_tokens(spec.text)
            rows = await self._from_reference(
                self._reference.candidates(reference.version_id, [t.folded for t in tokens], MAX_POOL)
            ) if tokens else []

            entries.append(CodingEntry(
                entry_id=entry_id_for(set_id, spec.source_item_id),
                source_item_id=spec.source_item_id,
                diagnosis_text=spec.text,
                uncertain=spec.uncertain,
                quotes=list(spec.quotes),
                candidates=rank_candidates(tokens, rows),
            ))

        now = self._now()
        suggestions = CodingSuggestions(
            set_id=set_id,
            tenant_id=ctx.tenant_id,
            patient_ref=note.patient_ref,
            note_id=note.note_id,
            note_version=version,
            doctor_ref=ctx.doctor_ref,
            encounter_ref=note.encounter_ref,
            reference_version_id=reference.version_id,
            reference_system=reference.system,
            reference_edition=reference.edition,
            status=CodingStatus.DRAFT,
            entries=entries,
            events=[CodingEvent(event_id=drafted_event_id(set_id), action=CodingAction.DRAFTED, actor=Author(kind="ai"),
                                at=now, to_status=CodingStatus.DRAFT)],
            created_at=now,
            updated_at=now,
        )

        try:
            await self._repository.add(suggestions)
        except WorkflowError as exc:
            if exc.code not in (ErrorCode.INVALID_INPUT, ErrorCode.VERSION_CONFLICT):
                raise

            # another request drafted for this note at the same moment: its list is the note's list
            live = [s for s in await self._mine_for_note(ctx, note_id) if s.status in LIVE_STATUSES]

            if not live:
                raise

            return DraftResult(live[0], False)

        return DraftResult(suggestions, True)

    # --- read --------------------------------------------------------------------------------------------------------------

    async def get(self, ctx: ReviewerContext, set_id: str) -> CodingSuggestions:
        self._authorize(ctx, PERM_CODING_VIEW)

        return await self._load(ctx, set_id)

    async def list_for_note(self, ctx: ReviewerContext, note_id: str) -> list[CodingSuggestions]:
        self._authorize(ctx, PERM_CODING_VIEW)
        await self._load_note(ctx, note_id)

        return await self._mine_for_note(ctx, note_id)

    async def list_mine(self, ctx: ReviewerContext, *, status: CodingStatus | None = None, limit: int = 100) -> list[CodingSuggestions]:
        self._authorize(ctx, PERM_CODING_VIEW)

        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        return await self._repository.list_for_doctor(ctx.tenant_id, ctx.doctor_ref, status=status, limit=limit)

    async def released(self, ctx: ReviewerContext, note_id: str) -> ConfirmedCodes:
        """The confirmed codes of the note in their release shape. Draft, discarded and withdrawn lists are never released, a patient who has
        withdrawn consent gets nothing released, and neither does a note that was changed or superseded after the codes were confirmed."""

        self._authorize(ctx, PERM_CODING_VIEW)
        record = await self._load_note(ctx, note_id)

        confirmed = [s for s in await self._mine_for_note(ctx, note_id) if s.status is CodingStatus.CONFIRMED]

        if not confirmed or not self._still_current(record, confirmed[0]):
            raise WorkflowError(ErrorCode.NOT_FOUND, _NO_CONFIRMED)

        await self._require_consent(ctx, record.draft.patient_ref)

        return confirmed[0].released()

    # --- the reference -----------------------------------------------------------------------------------------------------

    async def reference_version(self, ctx: ReviewerContext) -> CodingReferenceVersion:
        """The version suggestions are drafted from, or ``INTEGRATION_UNAVAILABLE`` when no person has activated one."""

        self._authorize(ctx, PERM_CODING_VIEW)

        return await self._active_version()

    async def search_reference(self, ctx: ReviewerContext, query: str, *, limit: int = 10) -> list[CodingSearchHit]:
        """Codes of the active reference whose description shares words with ``query``, best first. No patient is involved: the query is words the
        doctor typed, and it is not stored."""

        self._authorize(ctx, PERM_CODING_VIEW)

        if not isinstance(query, str) or not 1 <= len(query.strip()) <= MAX_SEARCH_CHARS:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"A search of 1 to {MAX_SEARCH_CHARS} characters is required.")

        if not 1 <= limit <= MAX_SEARCH_HITS:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_SEARCH_HITS}.")

        tokens = query_tokens(query)

        if not tokens:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The search holds no words.")

        version = await self._active_version()
        rows = await self._from_reference(self._reference.candidates(version.version_id, [t.folded for t in tokens], MAX_POOL))

        return [
            CodingSearchHit(code=c.code, description=c.description, description_ar=c.description_ar, strength=c.strength,
                            matched_terms=c.matched_terms)
            for c in rank_candidates(tokens, rows, limit=limit)
        ]

    # --- decide ------------------------------------------------------------------------------------------------------------

    async def confirm(
        self, ctx: ReviewerContext, set_id: str, request: CodingDecisionRequest, *, idempotency_key: str
    ) -> CodingSuggestions:
        return await self._act(ctx, set_id, CodingAction.CONFIRMED, request, idempotency_key, consent=True, current_note=True)

    async def discard(
        self, ctx: ReviewerContext, set_id: str, request: CodingDecisionRequest, *, idempotency_key: str
    ) -> CodingSuggestions:
        return await self._act(ctx, set_id, CodingAction.DISCARDED, request, idempotency_key)

    async def withdraw(
        self, ctx: ReviewerContext, set_id: str, request: CodingDecisionRequest, *, idempotency_key: str
    ) -> CodingSuggestions:
        return await self._act(ctx, set_id, CodingAction.WITHDRAWN, request, idempotency_key)

    async def edit(
        self, ctx: ReviewerContext, set_id: str, request: EditCodingRequest, *, idempotency_key: str
    ) -> CodingSuggestions:
        return await self._act(ctx, set_id, CodingAction.EDITED, request, idempotency_key, consent=True)

    async def _act(
        self,
        ctx: ReviewerContext,
        set_id: str,
        action: CodingAction,
        request: CodingDecisionRequest | EditCodingRequest,
        idempotency_key: str,
        *,
        consent: bool = False,
        current_note: bool = False,
    ) -> CodingSuggestions:
        self._authorize(ctx, PERM_CODING_DECIDE)

        key = self._check_key(idempotency_key)
        current = await self._load(ctx, set_id)
        event_id = decision_event_id(ctx.tenant_id, current.set_id, ctx.doctor_ref, key)

        replay = self._replayed(current, event_id, action)

        if replay is not None:
            return replay

        if request.base_revision != current.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The coding suggestions have changed. Reload them and try again.")

        if action not in ALLOWED_ACTIONS[current.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"Coding suggestions that are {current.status.value} cannot be {action.value}.")

        if action is CodingAction.EDITED:
            assert isinstance(request, EditCodingRequest)
            reason = (request.note or "").strip() or None
        else:
            reason = (request.reason or "").strip() or None

        if action in REASON_REQUIRED and (reason is None or len(reason) < 3):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "A reason is required for this action.")

        entries = current.entries

        if action is CodingAction.EDITED:
            known = {}

            for code in codes_to_look_up(current.entries, request):
                row = await self._from_reference(self._reference.get_code(current.reference_version_id, code))

                if row is not None:
                    known[code] = row

            try:
                entries = apply_edit(current.entries, request, known)
            except CodingEditError as exc:
                raise WorkflowError(ErrorCode.INVALID_INPUT, _EDIT_ERRORS.get(str(exc), "The edit cannot be applied.")) from None

            reason = (f"changed: {edit_summary(request)}" + (f"; {reason}" if reason else ""))[:MAX_EVENT_REASON_CHARS]

        if action is CodingAction.CONFIRMED and current.confirm_blockers:
            raise WorkflowError(
                ErrorCode.INVALID_INPUT, "The coding suggestions cannot be confirmed yet: " + ", ".join(current.confirm_blockers) + ".",
            )

        if current_note:
            record = await self._load_note(ctx, current.note_id)

            if not self._still_current(record, current):
                raise WorkflowError(ErrorCode.INVALID_TRANSITION, "The note these suggestions came from has changed since they were drafted.")

        if consent:
            await self._require_consent(ctx, current.patient_ref)

        now = max(self._now(), current.updated_at)  # never before the list's last change: server clocks can differ by milliseconds
        new_status = resulting_status(action, current.status)
        event = CodingEvent(
            event_id=event_id,
            action=action,
            actor=Author(kind="clinician", ref=ctx.doctor_ref),
            at=now,
            from_status=current.status,
            to_status=new_status,
            reason=reason,
        )
        data = {name: getattr(current, name) for name in CodingSuggestions.model_fields}
        data.update(entries=[e.model_dump() for e in entries], status=new_status, events=[*current.events, event], updated_at=now)

        if action is not CodingAction.EDITED:
            data.update(decided_by_ref=ctx.doctor_ref, decided_at=now)

        updated = CodingSuggestions.model_validate(data)

        try:
            await self._repository.replace(updated, expected_revision=current.revision)
        except WorkflowError as exc:
            if exc.code is not ErrorCode.VERSION_CONFLICT:
                raise

            # the same request arriving twice at once: the first one won, and this is a repeat of it
            latest = await self._repository.get(ctx.tenant_id, current.set_id)
            replay = None if latest is None else self._replayed(latest, event_id, action)

            if replay is None:
                raise

            return replay

        return updated

    @staticmethod
    def _replayed(suggestions: CodingSuggestions, event_id: str, action: CodingAction) -> CodingSuggestions | None:
        """The list as it is, when this exact request was already carried out; ``IDEMPOTENCY_CONFLICT`` when the key was used for something
        else."""

        for event in suggestions.events:
            if event.event_id == event_id:
                if event.action is not action:
                    raise WorkflowError(ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different action.")

                return suggestions

        return None
