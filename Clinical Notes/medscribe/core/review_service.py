"""Doctor review workflow: edit, approve, reject, regenerate.

The service enforces the rules that make an AI draft safe to review:

* **Who:** every call needs a ``ReviewerContext`` from the authenticated
  backend with the right permission. The caller must be in the note's tenant
  and be the doctor the note belongs to. A note of another tenant looks
  exactly like a note that does not exist.
* **What state:** only a ``draft`` can change. Approved, rejected and
  superseded notes are final.
* **Which version:** edits and approvals name the version they were made on;
  a newer version means ``VERSION_CONFLICT`` and nothing changes.
* **Nothing is self-certified:** an edited note is validated again from
  scratch. Anything the doctor adds or changes is labelled ``clinician_edit``
  by the service, so it can never pass as patient-reported or as grounded AI
  output. The AI never approves anything.
* **Approval is deliberate:** every blocking flag of the exact version must be
  acknowledged by id, and an empty note cannot be approved.
* **The chart (only when a chart port is given):** the patient's allergies and
  medications are read when a note is generated and merged with what the request
  supplied (nothing is dropped), so the validator checks the plan against them.
  They are read again at approval; if the chart now conflicts with the note in a
  way the stored report did not show, approval is refused (``CHART_CHANGED``) until
  the note is regenerated or the item removed. An unreadable chart refuses
  generation, regeneration and approval (``CHART_UNAVAILABLE``): an unread chart
  must not look like a clear one. The chart never writes into a note.

Error messages never contain note or transcript text.

Not done here (the backend owns them): authentication, role administration,
persistence, retention, and the EHR write after approval.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any, Callable

from medscribe.core.attribution_review import FLAG_PREFIX as REVIEW_ITEM_PREFIX
from medscribe.core.chart_check import merge_context, new_blocking_flags

from medscribe.core.note_generator import GenerationResult, NoteGenerator
from medscribe.core.validator import validate_note
from medscribe.domain.consultation import ConsultationInput
from medscribe.domain.enums import (
    ErrorCode,
    FlagSeverity,
    NoteStatus,
    ReviewAction,
    SourceType,
)
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.review import (
    ApprovalRecord,
    ApproveNoteRequest,
    Author,
    CorrectSpeakersRequest,
    EditNoteRequest,
    NoteDraft,
    NoteVersion,
    RegenerationRequest,
    RejectNoteRequest,
    ReviewerContext,
    ReviewEvent,
)
from medscribe.domain.soap import SOAPItem, SOAPNote
from medscribe.domain.types import (
    PERM_APPROVE,
    PERM_EDIT,
    PERM_GENERATE,
    PERM_VIEW,
    utcnow,
)
from medscribe.domain.validation import ValidationFlag
from medscribe.ports.chart_context import ChartContextPort, ChartPurpose, ChartSnapshot, ChartStamp
from medscribe.ports.note_repository import NoteRecord, NoteRepository

MAX_VERSIONS = 50
SPEAKER_CORRECTION = "speaker correction by the clinician"     # the audit reason of correct_speakers: reserved, never a regeneration's own text

# Generation-time flags (assembler and generator) describe what the AI could not
# include. They stay visible after an edit unless they block approval or point at
# an item the doctor has since changed.
_GENERATION_FLAG_PREFIXES = ("flg_asm_", "flg_gen_")

_DENIED = "The caller is not permitted to perform this action."
_NOT_FOUND = "Note not found."
_SECTIONS = ("subjective", "objective", "assessment", "plan")
_UNCHANGED_IGNORING = {"uncertain", "uncertainty_note"}


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _evolve(draft: NoteDraft, **changes: Any) -> NoteDraft:
    """A new draft with ``changes``, validated again so its invariants hold."""

    data = {name: getattr(draft, name) for name in NoteDraft.model_fields}
    data.update(changes)
    return NoteDraft.model_validate(data)


def _same_item(old: SOAPItem, new: SOAPItem) -> bool:
    return old.model_dump(exclude=_UNCHANGED_IGNORING) == new.model_dump(
        exclude=_UNCHANGED_IGNORING
    )


def _map_items(note: SOAPNote, fn: Callable[[SOAPItem], SOAPItem]) -> SOAPNote:
    sections = {}

    for name in _SECTIONS:
        section = getattr(note, name)
        values: dict[str, Any] = {}

        for field_name in section.FIELD_CATEGORIES:
            value = getattr(section, field_name)

            if value is None:
                values[field_name] = None
            elif isinstance(value, SOAPItem):
                values[field_name] = fn(value)
            else:
                values[field_name] = [fn(item) for item in value]

        sections[name] = type(section)(**values)

    return SOAPNote(language=note.language, **sections)


def attribute_edits(previous: SOAPNote, submitted: SOAPNote) -> SOAPNote:
    """Label what the doctor changed or added as ``clinician_edit``.

    An item that is identical to the previous version (ignoring only the
    uncertainty marker) keeps its source and evidence. Any other item is the
    doctor's own content, whatever source the request claims for it.
    """

    before = {item.item_id: item for item in previous.all_items()}

    def relabel(item: SOAPItem) -> SOAPItem:
        if item.source_type is SourceType.CLINICIAN_EDIT:
            return item

        old = before.get(item.item_id)

        if old is not None and _same_item(old, item):
            return item

        return SOAPItem.model_validate(
            {**item.model_dump(), "source_type": SourceType.CLINICIAN_EDIT}
        )

    return _map_items(submitted, relabel)


def _carried_flags(
    flags: list[ValidationFlag], previous: SOAPNote, current: SOAPNote
) -> list[ValidationFlag]:
    before = {item.item_id: item for item in previous.all_items()}
    after = {item.item_id: item for item in current.all_items()}
    kept = []

    for flag in flags:
        if flag.flag_id.startswith(REVIEW_ITEM_PREFIX):
            # a review item (who said this?) stays until the doctor answers it: an edit elsewhere never removes it. Only an item that names
            # nothing but statements the doctor has since changed or removed in the note is answered by that edit.
            answered = flag.item_id is not None and "Not in the note:" not in flag.message and not (
                flag.item_id in after and after[flag.item_id] == before.get(flag.item_id)
            )

            if not answered:
                kept.append(flag)

            continue

        if flag.severity is FlagSeverity.BLOCKING:
            continue

        if not flag.flag_id.startswith(_GENERATION_FLAG_PREFIXES):
            continue

        if flag.item_id is not None and not (
            flag.item_id in after and after[flag.item_id] == before.get(flag.item_id)
        ):
            continue

        kept.append(flag)

    return kept


class ReviewService:

    def __init__(
        self,
        repository: NoteRepository,
        generator: NoteGenerator,
        *,
        now: Callable[[], datetime] = utcnow,
        chart: ChartContextPort | None = None,
    ) -> None:
        self._repository = repository
        self._generator = generator
        self._now = now
        self._chart = chart

    # --- helpers ---------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext, permission: str) -> None:
        if not isinstance(ctx, ReviewerContext) or permission not in ctx.permissions:
            raise _denied()

    async def _load(self, ctx: ReviewerContext, note_id: str, permission: str) -> NoteRecord:
        # Permission first: a caller without it learns nothing about any note.
        self._authorize(ctx, permission)

        record = await self._repository.get(ctx.tenant_id, note_id)

        if record is None or record.draft.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

        if record.draft.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return record

    @staticmethod
    def _require_draft(draft: NoteDraft, action: str) -> None:
        if draft.status is not NoteStatus.DRAFT:
            raise WorkflowError(
                ErrorCode.INVALID_TRANSITION,
                f"A note that is {draft.status.value} cannot be {action}.",
            )

    @staticmethod
    def _require_version(expected: int, draft: NoteDraft) -> None:
        if expected != draft.current_version.version:
            raise WorkflowError(
                ErrorCode.VERSION_CONFLICT,
                "The note has a newer version. Reload it and try again.",
            )

    @staticmethod
    def _clinician(ctx: ReviewerContext) -> Author:
        return Author(kind="clinician", ref=ctx.doctor_ref)

    async def _read_chart(
        self, ctx: ReviewerContext, patient_ref: str | None, purpose: ChartPurpose, note_id: str | None = None
    ) -> ChartSnapshot:
        """The patient's chart as the calling doctor may see it. Only called when a chart port is configured."""

        assert self._chart is not None

        if not patient_ref:
            raise WorkflowError(
                ErrorCode.CHART_UNAVAILABLE, "The chart cannot be read because there is no patient reference."
            )

        return await self._chart.fetch(ctx, patient_ref, purpose=purpose, note_id=note_id)

    # --- generate / read -----------------------------------------------------------

    async def create_draft(
        self, ctx: ReviewerContext, request: ConsultationInput
    ) -> GenerationResult:
        """Generate and store a new draft owned by the calling doctor."""

        self._authorize(ctx, PERM_GENERATE)

        if request.tenant_id != ctx.tenant_id:
            raise AuthorizationError(
                ErrorCode.TENANT_MISMATCH, "The request belongs to a different tenant."
            )

        if request.doctor_ref not in (None, ctx.doctor_ref):
            raise _denied()

        # The authenticated identity decides ownership, not the request body.
        request = request.model_copy(update={"doctor_ref": ctx.doctor_ref})

        stamp = None

        if self._chart is not None:
            snapshot = await self._read_chart(ctx, request.patient_ref, ChartPurpose.NOTE_GENERATION)
            request = request.model_copy(
                update={"clinical_context": merge_context(request.clinical_context, snapshot, chart_first=True)}
            )
            stamp = ChartStamp(snapshot.fetched_at, snapshot.fingerprint)

        result = await self._generator.generate(request)
        await self._repository.add(NoteRecord(result.draft, request.clinical_context, chart=stamp))

        return result

    async def get(self, ctx: ReviewerContext, note_id: str) -> NoteDraft:
        return (await self._load(ctx, note_id, PERM_VIEW)).draft

    # --- edit ----------------------------------------------------------------------------

    async def edit(
        self, ctx: ReviewerContext, note_id: str, request: EditNoteRequest
    ) -> NoteDraft:
        record = await self._load(ctx, note_id, PERM_EDIT)
        draft = record.draft
        current = draft.current_version

        self._require_draft(draft, "edited")
        self._require_version(request.base_version, draft)

        if len(draft.versions) >= MAX_VERSIONS:
            raise WorkflowError(
                ErrorCode.INVALID_INPUT, "This note has reached its maximum number of versions."
            )

        if request.soap.language is not draft.output_language:
            raise WorkflowError(
                ErrorCode.INVALID_INPUT, "The note language cannot be changed by an edit."
            )

        soap = attribute_edits(current.soap, request.soap)

        if soap == current.soap:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The edit contains no changes.")

        report = validate_note(
            soap,
            draft.transcript,
            context=record.clinical_context,
            carried_flags=_carried_flags(current.validation.flags, current.soap, soap),
            low_asr_confidence=self._generator.low_asr_confidence,
        )

        now = self._now()
        actor = self._clinician(ctx)
        version = NoteVersion(
            version=current.version + 1,
            soap=soap,
            validation=report,
            author=actor,
            created_at=now,
            change_summary=request.change_summary,
        )
        event = ReviewEvent(
            action=ReviewAction.EDITED,
            actor=actor,
            at=now,
            from_status=NoteStatus.DRAFT,
            to_status=NoteStatus.DRAFT,
            version=version.version,
        )
        updated = _evolve(
            draft,
            versions=[*draft.versions, version],
            review_events=[*draft.review_events, event],
            updated_at=now,
        )

        await self._repository.replace(replace(record, draft=updated), expected_revision=record.revision)

        return updated

    # --- approve / reject ------------------------------------------------------------------

    async def approve(
        self, ctx: ReviewerContext, note_id: str, request: ApproveNoteRequest
    ) -> NoteDraft:
        record = await self._load(ctx, note_id, PERM_APPROVE)
        draft = record.draft
        current = draft.current_version

        self._require_draft(draft, "approved")
        self._require_version(request.version, draft)

        if not current.soap.all_items():
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An empty note cannot be approved.")

        known = {flag.flag_id for flag in current.validation.flags}
        acknowledged = set(request.acknowledged_flag_ids)

        if acknowledged - known:
            raise WorkflowError(
                ErrorCode.INVALID_INPUT,
                "Some acknowledged flags do not belong to this version of the note.",
            )

        unacknowledged = set(current.validation.blocking_flag_ids) - acknowledged

        if unacknowledged:
            raise WorkflowError(
                ErrorCode.BLOCKING_FLAGS_UNACKNOWLEDGED,
                f"{len(unacknowledged)} blocking flag(s) must be acknowledged before approval.",
            )

        checked = await self._check_chart_again(ctx, record) if self._chart is not None else None

        now = self._now()
        actor = self._clinician(ctx)
        approval = ApprovalRecord(
            approved_by_ref=ctx.doctor_ref,
            approved_at=now,
            version=current.version,
            acknowledged_flag_ids=sorted(acknowledged),
            chart_checked_at=checked.fetched_at if checked else None,
            chart_fingerprint=checked.fingerprint if checked else None,
        )
        event = ReviewEvent(
            action=ReviewAction.APPROVED,
            actor=actor,
            at=now,
            from_status=NoteStatus.DRAFT,
            to_status=NoteStatus.APPROVED,
            version=current.version,
        )
        updated = _evolve(
            draft,
            status=NoteStatus.APPROVED,
            approval=approval,
            review_events=[*draft.review_events, event],
            updated_at=now,
        )

        await self._repository.replace(replace(record, draft=updated), expected_revision=record.revision)

        return updated

    async def _check_chart_again(self, ctx: ReviewerContext, record: NoteRecord) -> ChartSnapshot:
        """Read the chart now and refuse when it conflicts with the note in a way the stored report did not show.

        The note is validated again with its stored context plus whatever the chart holds now (nothing is removed, so a
        resolved allergy never makes a note look safer). A blocking flag that the stored report did not have means the
        doctor never saw it. Flags the doctor already acknowledged are in the stored report and do not stop approval.
        """

        draft = record.draft
        current = draft.current_version
        snapshot = await self._read_chart(ctx, draft.patient_ref, ChartPurpose.NOTE_APPROVAL, draft.note_id)
        fresh = validate_note(
            current.soap,
            draft.transcript,
            context=merge_context(record.clinical_context, snapshot),
            carried_flags=_carried_flags(current.validation.flags, current.soap, current.soap),
            low_asr_confidence=self._generator.low_asr_confidence,
        )

        if new_blocking_flags(current.validation, fresh):
            raise WorkflowError(
                ErrorCode.CHART_CHANGED,
                "The patient's chart now conflicts with this note. Regenerate the note, or remove the conflicting "
                "item, and review it again.",
            )

        return snapshot

    async def reject(
        self, ctx: ReviewerContext, note_id: str, request: RejectNoteRequest
    ) -> NoteDraft:
        record = await self._load(ctx, note_id, PERM_APPROVE)
        draft = record.draft

        self._require_draft(draft, "rejected")

        now = self._now()
        event = ReviewEvent(
            action=ReviewAction.REJECTED,
            actor=self._clinician(ctx),
            at=now,
            from_status=NoteStatus.DRAFT,
            to_status=NoteStatus.REJECTED,
            version=draft.current_version.version,
            reason=request.reason,
        )
        updated = _evolve(
            draft,
            status=NoteStatus.REJECTED,
            review_events=[*draft.review_events, event],
            updated_at=now,
        )

        await self._repository.replace(replace(record, draft=updated), expected_revision=record.revision)

        return updated

    # --- regenerate -----------------------------------------------------------------------------

    async def correct_speakers(
        self, ctx: ReviewerContext, note_id: str, request: CorrectSpeakersRequest
    ) -> GenerationResult:
        """The doctor's answer to review items: who spoke some segments. The draft is made again from the SAME transcript with those segments as the
        doctor decided (no longer inferred, no longer unknown), exactly as a regeneration is: the old draft is kept, superseded, and the audit trail
        records which segment was given which role and what it was before. The voice recording's own transcript is not changed."""

        record = await self._load(ctx, note_id, PERM_GENERATE)
        draft = record.draft

        self._require_draft(draft, "corrected")
        self._require_version(request.version, draft)

        segments = list(draft.transcript.segments)
        known = {s.id for s in segments}

        if not set(request.segments) <= known:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "There is no such transcript segment in this note.")

        changes = []

        for index, segment in enumerate(segments):
            role = request.segments.get(segment.id)

            if role is None or (segment.speaker is role and not segment.speaker_inferred):
                continue

            before = segment.speaker.value + (" (automatic)" if segment.speaker_inferred else "")
            changes.append(f"segment {segment.id}: {before} -> {role.value}")
            segments[index] = segment.model_copy(update={"speaker": role, "speaker_inferred": False, "speaker_confidence": None})

        if not changes:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The correction contains no changes.")

        transcript = draft.transcript.model_copy(update={"segments": segments})
        context, stamp = record.clinical_context, record.chart

        if self._chart is not None:
            snapshot = await self._read_chart(ctx, draft.patient_ref, ChartPurpose.NOTE_REGENERATION, draft.note_id)
            context = merge_context(record.clinical_context, snapshot)
            stamp = ChartStamp(snapshot.fetched_at, snapshot.fingerprint)

        result = await self._generator.regenerate(draft, clinical_context=context, transcript=transcript)

        now = self._now()
        event = ReviewEvent(
            action=ReviewAction.REGENERATION_REQUESTED,
            actor=self._clinician(ctx),
            at=now,
            from_status=NoteStatus.DRAFT,
            to_status=NoteStatus.REGENERATION_REQUESTED,
            version=draft.current_version.version,
            reason=(SPEAKER_CORRECTION + ": " + "; ".join(changes))[:1000],
        )
        superseded = _evolve(
            draft,
            status=NoteStatus.REGENERATION_REQUESTED,
            review_events=[*draft.review_events, event],
            updated_at=now,
        )

        await self._repository.replace_and_add(
            replace(record, draft=superseded, superseded_by=result.draft.note_id),
            expected_revision=record.revision,
            added=NoteRecord(result.draft, context, supersedes=draft.note_id, chart=stamp),
        )

        return result

    async def regenerate(
        self, ctx: ReviewerContext, note_id: str, request: RegenerationRequest
    ) -> GenerationResult:
        """Replace a draft with a freshly generated one.

        The new draft is generated first. Only if that succeeds, and the old
        note has not changed in the meantime, are both stored together. A
        provider failure therefore leaves the doctor's draft untouched.

        The doctor's instructions are recorded in the audit trail. They are NOT
        sent to the model: free text is untrusted input, and passing it on
        needs its own design and tests.
        """

        record = await self._load(ctx, note_id, PERM_GENERATE)
        draft = record.draft

        self._require_draft(draft, "regenerated")

        if request.instructions.strip().lower().startswith(SPEAKER_CORRECTION):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "That wording is reserved for a speaker correction: use the speaker correction instead.")

        context, stamp = record.clinical_context, record.chart

        if self._chart is not None:
            # what is stored is kept and the chart as it is now is added: regeneration never forgets an allergy
            snapshot = await self._read_chart(ctx, draft.patient_ref, ChartPurpose.NOTE_REGENERATION, draft.note_id)
            context = merge_context(record.clinical_context, snapshot)
            stamp = ChartStamp(snapshot.fetched_at, snapshot.fingerprint)

        result = await self._generator.regenerate(draft, clinical_context=context)

        now = self._now()
        event = ReviewEvent(
            action=ReviewAction.REGENERATION_REQUESTED,
            actor=self._clinician(ctx),
            at=now,
            from_status=NoteStatus.DRAFT,
            to_status=NoteStatus.REGENERATION_REQUESTED,
            version=draft.current_version.version,
            reason=request.instructions,
        )
        superseded = _evolve(
            draft,
            status=NoteStatus.REGENERATION_REQUESTED,
            review_events=[*draft.review_events, event],
            updated_at=now,
        )

        await self._repository.replace_and_add(
            replace(record, draft=superseded, superseded_by=result.draft.note_id),
            expected_revision=record.revision,
            added=NoteRecord(result.draft, context, supersedes=draft.note_id, chart=stamp),
        )

        return result