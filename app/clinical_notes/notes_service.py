"""SOAP draft generation, review and approval for an ONLINE consultation. (MedMind integration, 2026-12-07.)

NOTHING of the review logic is new: generation, grounding, flags, edit, reject, speaker correction and approval are the Clinical Notes folder's
``ReviewService`` / ``NoteGenerator``. This module only (1) turns the consented transcript into the ``ConsultationInput`` they take, labelling every
speaker honestly, (2) builds the ``ReviewerContext`` from the VERIFIED staff scope of this request, and (3) stores through the existing B3 SQL store.

How the transcript becomes a note input:
  * a line the doctor confirmed -> that speaker, not marked as inferred;
  * a line the agent attributed by its track owner (method ``track_owner``, voice NOT checked) -> that speaker, ``speaker_inferred=True`` at confidence
    0.6: the grounding rules treat it as weaker than a confirmed speaker, so it can never alone support clinician-only content;
  * a line given to the doctor automatically whose words read as the patient speaking (a missed speaker change) -> ``unknown`` (``speaker_review``);
  * a line the doctor marked as holding two speakers (``mixed``) -> ``unknown``;
  * every other line -> ``unknown`` (never guessed). The note then asks the doctor to confirm those speakers (the review items of ``ReviewService``).
  * the note is ALWAYS flagged ``requires_doctor_review`` when any speaker is unconfirmed or the transcript is potentially incomplete.
The model never sees an id, a name or a phone: only the transcript text and speaker labels (the ``ConsultationInput`` carries references through
unchanged for storage, as before). Cloud models are used only when the deployment allows them (CLINICAL_NOTES_ALLOW_CLOUD_LLM; see notes_llm).

APPROVAL: refused unless CLINICAL_NOTES_APPROVAL_ENABLED, and then ``ReviewService.approve`` still applies unchanged (draft status, current version,
blocking flags acknowledged, non-empty note) plus: the consultation is proven again by the resolver for THIS request, and consent was active for the
session. The database accepts 'approved' only when the last actor is a clinician.

WHEN: a note is made only after the consultation ended AND its transcript is final (no agent is still writing). One consultation has one live note: asking
again returns the same draft, also when two requests race (the consultation's row lock decides).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Sequence

from sqlalchemy.orm import Session

from app.clinical_notes.consultation_store import ConsultationSessionRepository, latest_for_role
from app.clinical_notes import speaker_review
from app.clinical_notes.chart import SqlChartContext
from app.clinical_notes.agent_leases import AgentLeaseRepository
from app.clinical_notes.db_context import DbActor, acting_as
from app.clinical_notes.note_store import NoteScope, build_persistent_workflow, creation_unit
from app.clinical_notes.notes_compat import ConsultationSidecar, NoteLink, SegmentSidecar
from app.clinical_notes.transcript_store import StoredLine, TranscriptRepository

TRACK_OWNER_CONFIDENCE = 0.6
ADAPTER_VERSION = "medmind-room-1"
POLICY_VERSION = "consented-transcript-1"

# Backend permission code -> the Clinical Notes permission it stands for
PERMISSION_MAP = {"clinical_notes.generate": "clinical_notes:generate", "clinical_notes.view": "clinical_notes:view",
                  "clinical_notes.edit": "clinical_notes:edit", "clinical_notes.approve": "clinical_notes:approve"}


def doctor_of(bound: Any) -> DbActor:
    """The database identity of the doctor this request PROVED to own the consultation (``ConsultationSessionService.resolve``)."""
    return bound.actor


class NotesRefused(Exception):
    """A short public code only."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ReviewReadiness:
    requires_doctor_review: bool
    reasons: tuple
    unknown_lines: int
    automatic_lines: int


class SessionConsentProbe:
    """``allows()`` is true only if BOTH roles' consent was granted at some time in this session. (A line exists only because the agent's gate saw both
    consents active when it was said; this probe re-checks the history before any note is made from it.)"""

    def __init__(self, db: Session, session_id: Any) -> None:
        self._db, self._id = db, session_id

    def allows(self) -> bool:
        rows = ConsultationSessionRepository(self._db).consents(self._id)
        return all(any(r.role == role and r.action == "granted" for r in rows) for role in ("doctor", "patient"))


def reviewer_context(resolved: Any, scope: Any, request_id: str) -> Any:
    """From the VERIFIED staff scope of this request: only the clinical-notes permissions the doctor actually holds."""
    from medscribe.domain.review import ReviewerContext

    perms = frozenset(mapped for code, mapped in PERMISSION_MAP.items() if scope.can(code))
    return ReviewerContext(tenant_id=resolved.tenant_id, doctor_ref=resolved.doctor_ref, permissions=perms, request_id=request_id)


def _trust_verified_track_owner() -> bool:
    from os import getenv
    from app.core.config import get_settings
    return getenv("MEDMIND_TRUST_VERIFIED_TRACK_DEMO") == "1" and get_settings().app_env == "test"


def segments_from(lines: Sequence[StoredLine]) -> tuple[list, list, ReviewReadiness]:
    from medscribe.domain.consultation import TranscriptSegmentIn
    from medscribe.domain.enums import Speaker

    trust_verified = _trust_verified_track_owner()
    segments, sidecars, unknown, automatic, changed = [], [], 0, 0, 0
    for line in lines:
        confirmed = line.speaker_confirmed_by_doctor
        auto = (not confirmed) and line.status == "attributed" and line.method == "track_owner"
        speaker = Speaker(line.role) if line.role in ("doctor", "patient") else Speaker.UNKNOWN
        reason, codes = line.reason, tuple(line.evidence_codes)
        if auto and speaker_review.patient_voice_in(line.text, line.role):      # a missed speaker change: nobody is named until the doctor says
            speaker, auto, reason, codes = Speaker.UNKNOWN, False, speaker_review.REASON, codes + (speaker_review.REASON,)
            changed += 1
        trusted_track = (trust_verified and auto
                         and speaker in (Speaker.DOCTOR, Speaker.PATIENT)
                         and reason is None
                         and set(codes) == {"track_owner", "voice_unchecked"})
        if speaker is Speaker.UNKNOWN:
            unknown += 1
        elif auto:
            automatic += 1
        segments.append(TranscriptSegmentIn(text=line.text, speaker=speaker, start_ms=line.start_ms, end_ms=line.end_ms,
                                            speaker_inferred=auto and not trusted_track, speaker_confidence=TRACK_OWNER_CONFIDENCE if auto and not trusted_track else None))
        needs = speaker is Speaker.UNKNOWN or (auto and not trusted_track)
        sidecars.append(SegmentSidecar(
            segment_id=f"u{line.utterance_seq}", utterance_seq=line.utterance_seq, epoch=line.epoch, start_ms=line.start_ms, end_ms=line.end_ms,
            source_participant_seq=None, source_track_seq=None, track_owner_role=line.role if auto else None,
            speaker_status="confirmed_by_doctor" if confirmed else line.status, note_speaker=speaker.value, proposed_role=line.role if auto else None,
            proposal_method=line.method if auto else None, reason=reason, provisional_score=None, attribution_seq=None,
            decided_by="doctor" if confirmed else "engine", text_revised=line.text_edited, needs_review=needs,
            review_note="speaker_unconfirmed" if needs else None, evidence_codes=codes))
    reasons = tuple(r for r, n in (("unknown_speakers", unknown), ("automatic_speakers", automatic), (speaker_review.REASON, changed)) if n)
    return segments, sidecars, ReviewReadiness(bool(reasons), reasons, unknown, automatic)


class NotesService:
    def __init__(self, db: Session, session_factory: Callable[[], Session], *, llm: Any, approval_enabled: bool = False,
                 extractor_timeout_seconds: Optional[float] = None) -> None:
        self._db, self._factory, self._llm, self._approval = db, None, llm, bool(approval_enabled)
        self._open = session_factory
        self._timeout = extractor_timeout_seconds

    def _workflow(self, bound: Any):
        self._factory = acting_as(self._open, doctor_of(bound))
        resolved = bound.resolved
        scope = NoteScope.from_resolved(resolved, consultation_session_id=bound.session.id)
        return build_persistent_workflow(session_factory=self._factory, scope=scope, identity=resolved.identity_binding(),
                                         consent=SessionConsentProbe(self._db, bound.session.id), model=self._llm, allow_approved=self._approval,
                                         chart=SqlChartContext(self._factory, scope),
                                         extractor_timeout_seconds=self._timeout)

    async def start(self, bound: Any, scope_of_staff: Any, request_id: str) -> Any:
        """The SOAP draft of this session: ``(draft, created)``. The live note when there is one; otherwise made from the consented transcript."""
        flow = self._workflow(bound)
        ctx = reviewer_context(bound.resolved, scope_of_staff, request_id)
        live = flow.repository.live_note_id()
        if live is not None:
            return await flow.service.get(ctx, live), False
        self._require_final_transcript(bound.session)
        segments, sidecar, reasons, incomplete = self._from_transcript(bound)
        try:
            result = await flow.start_draft(ctx, segments=segments, sidecar=sidecar, consent_epoch=1,
                                            requires_doctor_review=bool(reasons) or incomplete, review_reasons=reasons,
                                            warnings=(("transcript_potentially_incomplete",) if incomplete else ()))
        except Exception:
            live = flow.repository.live_note_id()                        # another request stored its draft while this one was being written
            if live is None:
                raise
            return await flow.service.get(ctx, live), False
        return result.draft, True

    def _from_transcript(self, bound: Any) -> tuple:
        """(segments, provenance, review reasons, incomplete) of this session's transcript as it is now."""
        repo = TranscriptRepository(self._db)
        lines = repo.lines(bound.session.id)
        if not lines:
            raise NotesRefused("NO_TRANSCRIPT")
        status = repo.status(bound.session.id)
        segments, sidecars, readiness = segments_from(lines)
        incomplete = status.get("potentially_incomplete") is not False       # no report at all (the agent died) is not "complete"
        reasons = readiness.reasons + (("transcript_potentially_incomplete",) if incomplete else ())
        resolved = bound.resolved
        digest = hashlib.sha256("|".join(str(x) for x in resolved.fingerprint[1:]).encode()).hexdigest()
        # the references are the PROVEN ids of this request, not the session's agent-side names (an older row may still carry its old ids there)
        return segments, ConsultationSidecar(
            adapter_version=ADAPTER_VERSION, policy_version="track-owner-demo-2" if _trust_verified_track_owner() else POLICY_VERSION, time_base="session_ms", tenant_id=resolved.tenant_id,
            session_id=bound.session.session_ref, appointment_ref=resolved.appointment_ref, patient_ref=resolved.patient_ref,
            doctor_ref=resolved.doctor_ref, encounter_ref=resolved.encounter_ref, provider_ref=resolved.provider_ref,
            consent={"both_granted": True}, completeness={"potentially_incomplete": incomplete, "reasons": list(status.get("reasons", []))},
            excluded=(), segments=tuple(sidecars), binding_digest=digest), reasons, incomplete

    def _require_final_transcript(self, session: Any) -> None:
        if session.status in ("open", "closing"):
            raise NotesRefused("CONSULTATION_NOT_ENDED" if session.status == "open" else "TRANSCRIPT_NOT_FINAL")
        lease = AgentLeaseRepository(self._db).get(session.id)
        if lease is not None and lease.live(datetime.now(timezone.utc)):
            raise NotesRefused("TRANSCRIPT_NOT_FINAL")

    async def correct_speakers(self, bound: Any, scope_of_staff: Any, request_id: str, note_id: str, request: Any) -> Any:
        """The doctor says who spoke some segments: ``ReviewService`` makes the draft again from the same words and keeps the old one. The new note and its
        link to the consultation are stored together, or neither."""
        flow = self._workflow(bound)
        ctx = reviewer_context(bound.resolved, scope_of_staff, request_id)
        if not SessionConsentProbe(self._db, bound.session.id).allows():
            raise NotesRefused("CONSENT_NOT_ACTIVE")
        async with creation_unit(self._factory):
            result = await flow.service.correct_speakers(ctx, note_id, request)
            old = flow.links.get(tenant_id=ctx.tenant_id, doctor_ref=ctx.doctor_ref, note_id=note_id)
            flow.links.add(NoteLink(note_id=result.draft.note_id, tenant_id=old.tenant_id, doctor_ref=old.doctor_ref, patient_ref=old.patient_ref,
                                    sidecar=old.sidecar, poc_tenant_id=old.poc_tenant_id, consent_epoch=old.consent_epoch,
                                    requires_doctor_review=old.requires_doctor_review, review_reasons=old.review_reasons, warnings=old.warnings))
        return result.draft

    def service(self, bound: Any):
        return self._workflow(bound).service

    def require_approval_allowed(self) -> None:
        if not self._approval:
            raise NotesRefused("APPROVAL_DISABLED")
