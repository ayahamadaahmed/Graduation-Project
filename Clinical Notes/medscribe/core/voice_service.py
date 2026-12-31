"""Voice workflow: record a consultation, receive its transcript, let the doctor review it, then hand it to note generation.

What the service guarantees:

* **The doctor decides.** Only a caller with ``voice:record`` (open, send audio, end, cancel) or ``voice:review`` (correct, acknowledge, confirm
  speakers, review, reopen, make a note) can act, and only on their own sessions. Viewing needs ``voice:view``. Permission first (a caller
  without it learns nothing), then tenant (another tenant's session looks like one that does not exist), then the doctor.
* **Consent.** The patient's consent to record the consultation (``consultation_recording``) is required to open a session, to open the audio
  stream, to review and to make a note. An unanswerable check is a refusal (``CONSENT_UNAVAILABLE``), never a yes. No real consent source is
  wired yet: see ``ports/consent.py``.
* **A provider is untrusted.** Every recognition result is checked before it becomes part of a transcript; an unusable one is counted and
  dropped. Partial results are returned to the caller and forgotten. Audio is passed through to the provider and never kept, logged or stored.
  With no usable provider nothing is recorded (``INTEGRATION_UNAVAILABLE``); a provider that breaks while in use ends the session as ``failed``
  (what was received is kept, and the transcript says it is incomplete).
* **Nothing is guessed.** A speaker label is not a role: the doctor confirms a role for every label before the review. A segment recognised
  with low confidence must be corrected or acknowledged before the review, a correction keeps the original wording, and a corrected segment is
  passed on without a recognition score because the doctor, not the recogniser, wrote it. Nothing here infers a clinical fact.
* **What was reviewed is what is used.** ``reviewed`` carries the SHA-256 of the transcript (text, times, confidence, roles). Nothing can change
  after it unless the doctor reopens the session. Only a reviewed session makes a note, and it makes a DRAFT through the existing note workflow:
  the doctor still has to read it and approve it there. Nothing here approves a note.
* **Exactly once, as far as this side can make it.** Every doctor action needs an ``Idempotency-Key``; repeating a request returns the stored
  result. Audio chunks are numbered: a repeated chunk number returns the answer already given and sends nothing to the provider again.
* **Audit.** Every change appends one event (who, when, from/to status, reason, reference) in the same transaction as the change. Error
  messages never contain transcript text.

Streams live in this process: a restart loses them. A session whose stream was lost is ended as ``failed`` with what it has; it is never
resumed silently. Not done here: reading a transcript is not written to an access log (see the notes in docs); retention and deletion of
sessions are for the production database.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydantic import ValidationError

from medscribe.domain.consultation import ConsultationInput
from medscribe.domain.enums import ErrorCode, Language, Speaker
from medscribe.domain.errors import AuthorizationError, ClinicalNotesError, WorkflowError
from medscribe.domain.review import Author, NoteDraft, ReviewerContext
from medscribe.domain.types import (
    MAX_SEGMENTS,
    MAX_TRANSCRIPT_CHARS,
    PERM_GENERATE,
    PERM_VOICE_RECORD,
    PERM_VOICE_REVIEW,
    PERM_VOICE_VIEW,
    utcnow,
)
from medscribe.domain.voice import (
    ALLOWED_ACTIONS,
    AUTOMATIC_REVIEW,
    MAX_REASON_CHARS,
    AutoRole,
    AcknowledgeSegmentsRequest,
    AudioAck,
    ConfirmSpeakersRequest,
    CorrectSegmentRequest,
    CreateNoteFromVoiceRequest,
    CreateVoiceSessionRequest,
    PartialText,
    Provenance,
    ReferenceMatch,
    ReferenceMatchStatus,
    SegmentResolution,
    SpeakerAssignment,
    VoiceAction,
    VoiceDecisionRequest,
    VoiceEvent,
    VoiceEvidence,
    VoiceSegment,
    VoiceSession,
    VoiceStatus,
    clean_text,
    detect_language,
    resulting_status,
)
from medscribe.core import speaker_resolution
from medscribe.core.role_suggester import RoleSuggester, RoleSuggestionSet
from medscribe.domain.consultation import TranscriptSegmentIn
from medscribe.core.voice_recording_service import RECORDING_MARK, RecordingMixin, TranscribeResult  # noqa: F401 - TranscribeResult is part of this module's interface
from medscribe.ports.consent import ConsentPort, ConsentPurpose
from medscribe.ports.speech_to_text import (
    capabilities_of,
    MAX_AUDIO_CHUNK_BYTES,
    MAX_CALL_TIMEOUT_SECONDS,
    AudioChunk,
    SpeechToTextPort,
    SttFailure,
    SttReferenceMatch,
    SttResult,
    SttStream,
    SttUnavailable,
    StreamConfig,
)
from medscribe.ports.voice_reference import VoiceReferenceRepository
from medscribe.ports.voice_repository import MAX_LIST, VoiceRepository
from medscribe.voice.recording import Recording
from medscribe.voice.stt_intake import FinalSTTTranscript, STTUtterance, build_consultation_from_stt

CONSENT_TIMEOUT_SECONDS = 5.0
STT_TIMEOUT_SECONDS = 15.0
IDLE_STREAM_SECONDS = 300.0
RECORD_ATTEMPTS = 3

_DENIED = "The caller is not permitted to perform this action."
_NOT_FOUND = "Voice session not found."
_KEY = re.compile(r"^[A-Za-z0-9_\-.:]{8,64}$")
_CODE = re.compile(r"^[a-z0-9_]{1,40}$")


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:40]


def session_id_for(tenant_id: str, doctor_ref: str, idempotency_key: str) -> str:
    """The session opened with this key by this doctor: the same key always gives the same id."""

    return "vs_" + _digest("session", tenant_id, doctor_ref, idempotency_key)


def created_event_id(session_id: str) -> str:
    return "ve_" + _digest("created", session_id)


def decision_event_id(tenant_id: str, session_id: str, doctor_ref: str, idempotency_key: str) -> str:
    return "ve_" + _digest("decision", tenant_id, session_id, doctor_ref, idempotency_key)


def stt_event_id(tenant_id: str, session_id: str, kind: str, revision: int) -> str:
    """Segments added or a failure: the agent's own events, one per revision, so a retry of the same step cannot add a second."""

    return "ve_" + _digest(kind, tenant_id, session_id, str(revision))


@dataclass(frozen=True)
class CreateResult:
    session: VoiceSession
    created: bool


@dataclass(frozen=True)
class NoteResult:
    session: VoiceSession
    note: NoteDraft
    created: bool


@dataclass
class _Live:
    stream: SttStream
    last_seq: int = 0
    last_ack: Optional[AudioAck] = None
    received_bytes: int = 0
    fingerprint: Any = field(default_factory=hashlib.sha256)    # a running SHA-256 of the audio, in order; the audio itself is not kept
    last_used: float = 0.0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class VoiceService(RecordingMixin):

    def __init__(
        self,
        repository: VoiceRepository,
        stt: SpeechToTextPort,
        consent: ConsentPort,
        notes: Any = None,
        role_suggester: Optional[RoleSuggester] = None,
        reference_repository: Optional[VoiceReferenceRepository] = None,
        *,
        now: Callable[[], datetime] = utcnow,
        monotonic: Callable[[], float] = time.monotonic,
        stt_timeout: float = STT_TIMEOUT_SECONDS,
        idle_seconds: float = IDLE_STREAM_SECONDS,
    ) -> None:
        self._repository = repository
        self._stt = stt
        self._consent = consent
        self._notes = notes  # a ReviewService, or None: then no note can be made
        self._role_suggester = role_suggester  # advisory only, or None: then no suggestion can be made (see role_suggester.py)
        self._reference_repository = reference_repository  # optional (Phase 1, item 3): the doctor's enrolled voiceprint, or None: then no live match is attempted
        self._now = now
        self._monotonic = monotonic
        self._stt_timeout = stt_timeout
        declared = capabilities_of(stt)
        # an adapter that recognises on this computer declares that one call takes longer than a network call does; never less than the default
        self._call_timeout = min(max(stt_timeout, declared.call_timeout_seconds or 0.0), MAX_CALL_TIMEOUT_SECONDS) if declared else stt_timeout
        self._idle_seconds = idle_seconds
        self._live: Dict[Tuple[str, str], _Live] = {}
        self._locks: Dict[Tuple[str, str], asyncio.Lock] = {}
        self._recordings: Dict[Tuple[str, str], Recording] = {}   # the complete recordings waiting to be transcribed (see ``voice_recording_service``)

    # --- helpers ---------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext, *permissions: str) -> None:
        if not isinstance(ctx, ReviewerContext) or not all(p in ctx.permissions for p in permissions):
            raise _denied()

    async def _load(self, ctx: ReviewerContext, session_id: str) -> VoiceSession:
        session = await self._repository.get(ctx.tenant_id, session_id)

        if session is None or session.tenant_id != ctx.tenant_id:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

        if session.doctor_ref != ctx.doctor_ref:
            raise _denied()

        return session

    @staticmethod
    def _check_key(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not _KEY.match(idempotency_key):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An Idempotency-Key of 8 to 64 letters, digits or - _ . : is required.")

        return idempotency_key

    def _clock(self, session: VoiceSession) -> datetime:
        """The time of a new event: never before the session's last change (two servers' clocks may differ by a few milliseconds)."""

        return max(self._now(), session.updated_at)

    def _require_language_supported(self, request: CreateVoiceSessionRequest) -> None:
        """Refuse, before any audio exists, a language mode the provider says it cannot serve. A provider that declares nothing is not restricted."""

        declared = capabilities_of(self._stt)

        if declared is not None and request.language.value not in declared.languages:
            raise WorkflowError(
                ErrorCode.INVALID_INPUT,
                f"The speech-to-text provider does not support the '{request.language.value}' language mode (it supports: {', '.join(declared.languages)}). "
                "Choose one of those, or enter the transcript as text.",
            )

    async def _require_consent(self, ctx: ReviewerContext, patient_ref: str) -> None:
        """Fails closed: only an explicit ``True`` passes."""

        try:
            granted = await asyncio.wait_for(
                self._consent.is_granted(ctx, patient_ref, ConsentPurpose.CONSULTATION_RECORDING), timeout=CONSENT_TIMEOUT_SECONDS
            )
        except Exception:
            raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.") from None

        if granted is True:
            return

        if granted is False:
            raise AuthorizationError(ErrorCode.CONSENT_REQUIRED, "The patient's consent to record the consultation is not on record.")

        raise WorkflowError(ErrorCode.CONSENT_UNAVAILABLE, "The patient's consent could not be verified.")

    def _lock_for(self, key: Tuple[str, str]) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())

    @staticmethod
    def _replayed(session: VoiceSession, event_id: str, action: VoiceAction) -> VoiceSession | None:
        """The session as it is, when this exact request was already carried out; ``IDEMPOTENCY_CONFLICT`` when the key was used for
        something else."""

        for event in session.events:
            if event.event_id == event_id:
                if event.action is not action:
                    raise WorkflowError(ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different action.")

                return session

        return None

    @staticmethod
    def _evolve(session: VoiceSession, **changes: Any) -> VoiceSession:
        """A new session with ``changes``, validated again so its invariants hold."""

        data = {name: getattr(session, name) for name in VoiceSession.model_fields}
        data.update(changes)

        return VoiceSession.model_validate(data)

    def _next(self, session: VoiceSession, action: VoiceAction, actor: Author, event_id: str, *, reason: str | None = None,
              reference: str | None = None, **changes: Any) -> VoiceSession:
        """The session after one more event."""

        now = self._clock(session)
        event = VoiceEvent(
            event_id=event_id, action=action, actor=actor, at=now, from_status=session.status,
            to_status=resulting_status(action, session.status), reason=reason, reference=reference,
        )

        return self._evolve(
            session, status=event.to_status, events=[*session.events, event], updated_at=max(now, session.updated_at), **changes
        )

    async def _store(self, ctx: ReviewerContext, before: VoiceSession, after: VoiceSession, replay: Callable[[VoiceSession], VoiceSession | None]) -> VoiceSession:
        """Replace ``before`` by ``after``. If someone else got there first, look again: it may be this very request, already carried out."""

        try:
            await self._repository.replace(after, expected_revision=before.revision)
        except WorkflowError as exc:
            if exc.code is not ErrorCode.VERSION_CONFLICT:
                raise

            latest = await self._repository.get(ctx.tenant_id, before.session_id)
            replayed = None if latest is None else replay(latest)

            if replayed is None:
                raise

            return replayed

        return after

    # --- open / read -----------------------------------------------------------------------------------------------------------

    async def create(self, ctx: ReviewerContext, request: CreateVoiceSessionRequest, *, idempotency_key: str) -> CreateResult:
        """Open a session for one patient. Repeating the call with the same key returns the same session."""

        self._authorize(ctx, PERM_VOICE_RECORD)

        key = self._check_key(idempotency_key)
        session_id = session_id_for(ctx.tenant_id, ctx.doctor_ref, key)
        existing = await self._repository.get(ctx.tenant_id, session_id)

        if existing is not None:
            if existing.patient_ref != request.patient_ref:
                raise WorkflowError(ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different session.")

            return CreateResult(existing, False)

        self._require_language_supported(request)
        await self._require_consent(ctx, request.patient_ref)

        now = self._now()
        session = VoiceSession(
            session_id=session_id,
            tenant_id=ctx.tenant_id,
            patient_ref=request.patient_ref,
            doctor_ref=ctx.doctor_ref,
            encounter_ref=request.encounter_ref,
            language=request.language,
            dialect_hint=request.dialect_hint,
            status=VoiceStatus.OPEN,
            events=[VoiceEvent(
                event_id=created_event_id(session_id), action=VoiceAction.CREATED, actor=Author(kind="clinician", ref=ctx.doctor_ref), at=now,
                to_status=VoiceStatus.OPEN,
            )],
            created_at=now,
            updated_at=now,
        )

        try:
            await self._repository.add(session)
        except WorkflowError as exc:
            if exc.code not in (ErrorCode.INVALID_INPUT, ErrorCode.VERSION_CONFLICT):
                raise

            # the same call arriving twice at once: the first one won, and this is a repeat of it
            existing = await self._repository.get(ctx.tenant_id, session_id)

            if existing is None:
                raise

            return CreateResult(existing, False)

        return CreateResult(session, True)

    async def get(self, ctx: ReviewerContext, session_id: str) -> VoiceSession:
        self._authorize(ctx, PERM_VOICE_VIEW)

        return await self._load(ctx, session_id)

    async def list_mine(self, ctx: ReviewerContext, *, status: VoiceStatus | None = None, limit: int = 100) -> List[VoiceSession]:
        self._authorize(ctx, PERM_VOICE_VIEW)

        if not 1 <= limit <= MAX_LIST:
            raise WorkflowError(ErrorCode.INVALID_INPUT, f"limit must be between 1 and {MAX_LIST}.")

        return await self._repository.list_for_doctor(ctx.tenant_id, ctx.doctor_ref, status=status, limit=limit)

    # --- audio -----------------------------------------------------------------------------------------------------------------

    async def _abort(self, key: Tuple[str, str]) -> None:
        self._drop_recording(key)
        live = self._live.pop(key, None)

        if live is not None:
            try:
                await asyncio.wait_for(live.stream.abort(), timeout=self._stt_timeout)
            except Exception:  # noqa: BLE001 - best effort: the caller is already reporting the real problem
                pass

    async def _reap_idle(self) -> None:
        now = self._monotonic()

        for key in [k for k, live in self._live.items() if now - live.last_used > self._idle_seconds]:
            await self._abort(key)

    async def _record_failure(self, ctx: ReviewerContext, session: VoiceSession, code: str) -> VoiceSession:
        """Record that the provider failed (best effort: the caller reports the failure either way). Only an open session can fail."""

        key = (ctx.tenant_id, session.session_id)
        await self._abort(key)

        if session.status is not VoiceStatus.OPEN:
            return session

        try:
            after = self._next(session, VoiceAction.FAILED, Author(kind="ai"), stt_event_id(ctx.tenant_id, session.session_id, "failed", session.revision),
                               reference=code if _CODE.match(code) else "stt_failure")
            await self._repository.replace(after, expected_revision=session.revision)

            return after
        except Exception:  # noqa: BLE001
            return session

    @staticmethod
    def _evidence_by_span(evidence: Any) -> Dict[Tuple[int, int], VoiceEvidence]:
        """The stream's per-line acoustic evidence (``SegmentVoiceEvidence``), by (start_ms, end_ms). Anything unusable is simply left out: a segment
        without evidence is resolved as uncertain, never guessed."""

        found: Dict[Tuple[int, int], VoiceEvidence] = {}

        for item in evidence or []:
            try:
                head = getattr(item, "head", None) or (None, None)
                tail = getattr(item, "tail", None) or (None, None)
                found[(int(item.start_ms), int(item.end_ms))] = VoiceEvidence(
                    measured_ms=item.measured_ms, doctor=item.doctor, patient=item.patient, reference=item.reference,
                    overlap=[{"label": label, "share": share} for label, share in item.overlap][:16],
                    doctor_label=item.doctor_label, patient_label=item.patient_label,
                    head_doctor=head[0], head_patient=head[1], tail_doctor=tail[0], tail_patient=tail[1],
                )
            except (ValidationError, ValueError, TypeError, AttributeError):
                continue

        return found

    def _accept(self, session: VoiceSession, results: List[SttResult], evidence: Any = None) -> Tuple[List[VoiceSegment], List[PartialText], int]:
        """Turn what the provider reported into segments. Anything unusable is dropped and counted; partial results are only shown. ``evidence`` is
        the stream's acoustic evidence per line (automatic speaker resolution), attached to the segment of the same span."""

        by_span = self._evidence_by_span(evidence)
        segments: List[VoiceSegment] = []
        partials: List[PartialText] = []
        rejected = 0
        received_at = self._now()
        provenance_base = dict(provider=self._stt.provider_name, model=self._stt.model_name, received_at=received_at, synthetic=bool(self._stt.synthetic))

        for result in results:
            try:
                if not isinstance(result, SttResult):
                    raise ValueError("not a recognition result")

                text = clean_text(result.text)

                if not result.is_final:
                    partials.append(PartialText(text=text, start_ms=result.start_ms, speaker_label=result.speaker_label))
                    continue

                language = result.language if result.language not in (None, Language.AUTO) else detect_language(text)
                segments.append(VoiceSegment(
                    seq=len(session.segments) + len(segments) + 1,
                    text=text,
                    original_text=text,
                    speaker_label=result.speaker_label,
                    start_ms=result.start_ms,
                    end_ms=result.end_ms,
                    language=language,
                    asr_confidence=result.confidence,
                    provenance=Provenance(result_id=result.result_id, **provenance_base),
                    voice_evidence=by_span.get((result.start_ms, result.end_ms)),
                ))
            except (ValidationError, ValueError, TypeError, AttributeError):
                rejected += 1

        return segments, partials, rejected

    def _reference_match_from_stream(
        self, new_segments: List[VoiceSegment], session: VoiceSession, match: Optional[SttReferenceMatch]
    ) -> Optional[ReferenceMatch]:
        """Translate the adapter's PORT-level ``SttReferenceMatch`` (Phase 1, item 3) into the domain
        ``ReferenceMatch`` the SAME way an ``SttResult`` becomes a ``VoiceSegment`` -- never the adapter's job.
        ``None`` when there is nothing to translate: no reference was compared at all, the session already has
        one stored (set at most once, see ``ports/voice_repository.py``), or the matched label has not actually
        appeared in the transcript yet (never invented ahead of the segments that justify it)."""

        if match is None or session.reference_match is not None:
            return None

        if not match.matched:
            return ReferenceMatch(
                status=ReferenceMatchStatus.UNCERTAIN, label=None, similarity=match.similarity, margin=match.margin,
                model_name=match.model_name, matched_at=self._clock(session),
            )

        if match.label is None or not any(s.speaker_label == match.label for s in new_segments):
            return None

        return ReferenceMatch(
            status=ReferenceMatchStatus.MATCHED, label=match.label, similarity=match.similarity, margin=match.margin,
            model_name=match.model_name, matched_at=self._clock(session),
        )

    async def _append_segments(
        self, ctx: ReviewerContext, session: VoiceSession, segments: List[VoiceSegment], rejected: int, *,
        recording: Optional[str] = None, stream_reference_match: Optional[SttReferenceMatch] = None,
    ) -> VoiceSession:
        """Store final segments as one 'segments_added' event. Refuses (and ends the session) rather than exceed the transcript limits."""

        if not segments:
            return session

        key = (ctx.tenant_id, session.session_id)
        characters = sum(len(s.text) for s in session.segments) + sum(len(s.text) for s in segments)

        if len(session.segments) + len(segments) > MAX_SEGMENTS or characters > MAX_TRANSCRIPT_CHARS:
            await self._record_failure(ctx, session, "transcript_too_long")

            raise WorkflowError(ErrorCode.TRANSCRIPT_TOO_LONG, "The transcript is longer than the limit. The session was ended with what it has.")

        for _ in range(RECORD_ATTEMPTS):
            new_segments = [*session.segments, *self._renumbered(session, segments)]
            reference_match = self._reference_match_from_stream(new_segments, session, stream_reference_match)
            changes: Dict[str, Any] = {"segments": new_segments}

            if reference_match is not None:
                changes["reference_match"] = reference_match

            after = self._next(
                session, VoiceAction.SEGMENTS_ADDED, Author(kind="ai"), stt_event_id(ctx.tenant_id, session.session_id, "segments", session.revision),
                reference=f"n={len(segments)}:rejected={rejected}" + (f"{RECORDING_MARK}{recording[:16]}" if recording else ""),
                **changes,
            )

            try:
                await self._repository.replace(after, expected_revision=session.revision)

                return after
            except WorkflowError as exc:
                if exc.code is not ErrorCode.VERSION_CONFLICT:
                    raise

            latest = await self._repository.get(ctx.tenant_id, session.session_id)

            if latest is None or latest.status is not VoiceStatus.OPEN:
                await self._abort(key)

                raise WorkflowError(ErrorCode.INVALID_TRANSITION, "The voice session is no longer open.")

            session = latest

        raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The voice session keeps changing. Reload it and try again.")

    @staticmethod
    def _renumbered(session: VoiceSession, segments: List[VoiceSegment]) -> List[VoiceSegment]:
        """Segments numbered after the ones the session has NOW (it may have moved on since they were numbered)."""

        base = len(session.segments)

        return [s if s.seq == base + i else VoiceSegment.model_validate({**s.model_dump(), "seq": base + i}) for i, s in enumerate(segments, start=1)]

    async def append_audio(self, ctx: ReviewerContext, session_id: str, chunk_seq: int, data: bytes) -> AudioAck:
        """Pass one chunk of audio (numbered from 1, in order) to the provider and store the final segments it has ready.

        The audio is never kept. A chunk number already handled returns the answer already given and sends nothing again."""

        self._authorize(ctx, PERM_VOICE_RECORD)

        if not isinstance(chunk_seq, int) or isinstance(chunk_seq, bool) or chunk_seq < 1:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The chunk number must be a positive integer.")

        if not isinstance(data, (bytes, bytearray)) or not data:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An audio chunk is not empty.")

        if len(data) > MAX_AUDIO_CHUNK_BYTES:
            raise WorkflowError(ErrorCode.PAYLOAD_TOO_LARGE, f"An audio chunk is at most {MAX_AUDIO_CHUNK_BYTES} bytes.")

        if len(data) % 2:  # the audio is signed 16-bit samples: a chunk that cuts one in half is not audio in the agreed format
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An audio chunk holds whole 16-bit samples (an even number of bytes).")

        key = (ctx.tenant_id, session_id)

        async with self._lock_for(key):
            await self._reap_idle()
            session = await self._load(ctx, session_id)
            live = self._live.get(key)

            if live is not None and live.last_ack is not None and chunk_seq == live.last_seq:
                return live.last_ack

            if session.status is not VoiceStatus.OPEN:
                raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"A voice session that is {session.status.value} takes no more audio.")

            if live is None:
                if session.segments:  # it had a stream, and the stream is gone: never resumed silently
                    await self._record_failure(ctx, session, "stream_lost")

                    raise WorkflowError(ErrorCode.INTEGRATION_FAILED, "The audio stream of this session was lost. The session was ended with what it has.")

                if chunk_seq != 1:
                    raise WorkflowError(ErrorCode.INVALID_INPUT, "Audio starts at chunk 1.")

                await self._require_consent(ctx, session.patient_ref)
                live = await self._open(ctx, session)
                self._live[key] = live

            if chunk_seq != live.last_seq + 1:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "Audio chunks must arrive in order, each numbered one after the last.")

            try:
                await asyncio.wait_for(live.stream.send(AudioChunk(seq=chunk_seq, data=bytes(data))), timeout=self._call_timeout)
                results = await asyncio.wait_for(live.stream.poll(), timeout=self._call_timeout)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - any failure of the provider ends the stream; the message of the exception is never shown
                code = exc.code if isinstance(exc, SttFailure) else ("stt_timeout" if isinstance(exc, asyncio.TimeoutError) else "stt_failure")
                await self._record_failure(ctx, session, code)

                raise WorkflowError(ErrorCode.INTEGRATION_FAILED, "The speech-to-text provider failed. The session was ended with what it has.") from None

            segments, partials, rejected = self._accept(session, list(results), getattr(live.stream, "voice_evidence", None))
            stored = await self._append_segments(ctx, session, segments, rejected, stream_reference_match=getattr(live.stream, "reference_match", None))
            live.received_bytes += len(data)
            live.fingerprint.update(data)
            ack = AudioAck(
                chunk_seq=chunk_seq, session_revision=stored.revision, new_segments=stored.segments[len(session.segments):],
                partials=partials, rejected=rejected, received_bytes=live.received_bytes, received_sha256=live.fingerprint.hexdigest(),
            )
            live.last_seq, live.last_ack, live.last_used = chunk_seq, ack, self._monotonic()

            return ack

    async def _reference_for(self, ctx: ReviewerContext) -> Tuple[Optional[Tuple[float, ...]], Optional[str]]:
        """The doctor's OWN active voiceprint (Phase 1, item 3), if one is enrolled and a place to look it up was
        given at all -- ``ctx.doctor_ref`` is always the doctor this stream is being opened for (see ``_load``),
        never anyone else's. A missing or inactive profile, or any failure of the lookup itself, simply means no
        reference is offered: it never blocks or delays opening the stream, and every adapter already treats
        'no reference given' as its normal, unexceptional case (see ``StreamConfig``)."""

        if self._reference_repository is None:
            return None, None

        try:
            profile = await self._reference_repository.get(ctx.tenant_id, ctx.doctor_ref)
        except Exception:  # noqa: BLE001 - best effort: a lookup failure here must never block recording
            return None, None

        if profile is None or not profile.is_active:
            return None, None

        return profile.embedding, profile.model_name

    async def _open(self, ctx: ReviewerContext, session: VoiceSession) -> _Live:
        reference_embedding, reference_model_name = await self._reference_for(ctx)
        config = StreamConfig(
            session_ref=session.session_id, language=session.language, dialect_hint=session.dialect_hint,
            reference_embedding=reference_embedding, reference_model_name=reference_model_name,
        )

        try:
            stream = await asyncio.wait_for(self._stt.open_stream(config), timeout=self._stt_timeout)
        except SttUnavailable:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, "Speech-to-text is not available. Nothing was recorded.") from None
        except Exception:  # noqa: BLE001
            raise WorkflowError(ErrorCode.INTEGRATION_FAILED, "The speech-to-text provider could not be reached. Nothing was recorded.") from None

        return _Live(stream=stream, last_used=self._monotonic())

    # --- decisions -------------------------------------------------------------------------------------------------------------

    async def _decide(
        self,
        ctx: ReviewerContext,
        session_id: str,
        action: VoiceAction,
        base_revision: int,
        idempotency_key: str,
        permissions: Tuple[str, ...],
        build: Callable[[VoiceSession, Author], Dict[str, Any]],
        *,
        prepare: Callable[[VoiceSession], Any] | None = None,
    ) -> VoiceSession:
        """The common path of every doctor action: permission, key, load, repeat?, revision, allowed?, build, validate, store."""

        self._authorize(ctx, *permissions)

        key = self._check_key(idempotency_key)
        current = await self._load(ctx, session_id)
        event_id = decision_event_id(ctx.tenant_id, current.session_id, ctx.doctor_ref, key)
        replay = self._replayed(current, event_id, action)

        if replay is not None:
            return replay

        if base_revision != current.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The voice session has changed. Reload it and try again.")

        if action not in ALLOWED_ACTIONS[current.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"A voice session that is {current.status.value} cannot be {_PAST[action]}.")

        if prepare is not None:
            current = await prepare(current)

        parts = build(current, Author(kind="clinician", ref=ctx.doctor_ref))
        updated = self._next(current, action, Author(kind="clinician", ref=ctx.doctor_ref), event_id, **parts)

        return await self._store(ctx, current, updated, lambda latest: self._replayed(latest, event_id, action))

    async def correct(self, ctx: ReviewerContext, session_id: str, request: CorrectSegmentRequest, *, idempotency_key: str) -> VoiceSession:
        """Change the text of one segment. The original wording is kept with it. With ``not_speech`` the doctor says the segment is not
        speech (noise the recogniser turned into words): it is kept, with the recognised wording, but left out of the transcript and the
        note; sending the recognised wording back without ``not_speech`` undoes that. Recorded as a correction, like any change of text."""

        def build(session: VoiceSession, doctor: Author) -> Dict[str, Any]:
            if not 1 <= request.seq <= len(session.segments):
                raise WorkflowError(ErrorCode.INVALID_INPUT, "There is no such segment.")

            segment = session.segments[request.seq - 1]

            if request.not_speech:
                if not segment.is_speech:
                    raise WorkflowError(ErrorCode.INVALID_INPUT, "The segment is already marked as not speech.")

                segments = list(session.segments)
                segments[request.seq - 1] = VoiceSegment.model_validate({
                    **segment.model_dump(), "text": segment.original_text, "language": segment.language if segment.text == segment.original_text
                    else detect_language(segment.original_text), "resolution": SegmentResolution.NOT_SPEECH, "resolved_by_ref": doctor.ref,
                    "resolved_at": self._clock(session),
                })

                return {"segments": segments, "reason": _note(request.reason)}

            if request.text == segment.text and segment.is_resolved and segment.is_speech:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "The correction contains no changes.")

            # putting the recognised wording back is acknowledging it, not correcting it
            back = request.text == segment.original_text
            changed = VoiceSegment.model_validate({
                **segment.model_dump(),
                "text": request.text,
                "language": detect_language(request.text) if not back else segment.language,
                "resolution": SegmentResolution.ACKNOWLEDGED if back else SegmentResolution.CORRECTED,
                "resolved_by_ref": doctor.ref,
                "resolved_at": self._clock(session),
            })
            segments = list(session.segments)
            segments[request.seq - 1] = changed

            return {"segments": segments, "reason": _note(request.reason)}

        return await self._decide(ctx, session_id, VoiceAction.CORRECTED, request.base_revision, idempotency_key, (PERM_VOICE_REVIEW,), build)

    async def acknowledge(self, ctx: ReviewerContext, session_id: str, request: AcknowledgeSegmentsRequest, *, idempotency_key: str) -> VoiceSession:
        """Say that the doctor looked at segments the recogniser was unsure about and kept them as recognised."""

        def build(session: VoiceSession, doctor: Author) -> Dict[str, Any]:
            segments = list(session.segments)
            now = self._clock(session)

            for seq in request.seqs:
                if not 1 <= seq <= len(segments):
                    raise WorkflowError(ErrorCode.INVALID_INPUT, "There is no such segment.")

                segment = segments[seq - 1]

                if segment.is_resolved or (not segment.needs_review and segment.asr_confidence is not None):
                    raise WorkflowError(ErrorCode.INVALID_INPUT, "Only a segment the recogniser was unsure about, and nobody has resolved, is acknowledged.")

                segments[seq - 1] = VoiceSegment.model_validate({
                    **segment.model_dump(), "resolution": SegmentResolution.ACKNOWLEDGED, "resolved_by_ref": doctor.ref, "resolved_at": now,
                })

            return {"segments": segments}

        return await self._decide(ctx, session_id, VoiceAction.ACKNOWLEDGED, request.base_revision, idempotency_key, (PERM_VOICE_REVIEW,), build)

    async def confirm_speakers(self, ctx: ReviewerContext, session_id: str, request: ConfirmSpeakersRequest, *, idempotency_key: str) -> VoiceSession:
        """Record who each diarization label is. ``unknown`` is allowed: it says the doctor could not tell. Nothing is ever guessed."""

        def build(session: VoiceSession, doctor: Author) -> Dict[str, Any]:
            present = set(session.labels())

            if not set(request.roles) <= present:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "A role was given for a speaker who is not in the transcript.")

            if not all(1 <= seq <= len(session.segments) for seq in request.segments):
                raise WorkflowError(ErrorCode.INVALID_INPUT, "There is no such segment.")

            now = self._clock(session)
            assigned = {a.label: a for a in session.speakers}
            changed = False
            segments = list(session.segments)

            for seq, role in request.segments.items():
                segment = segments[seq - 1]

                if segment.role_override is role:
                    continue

                segments[seq - 1] = VoiceSegment.model_validate({**segment.model_dump(), "role_override": role, "role_override_by_ref": doctor.ref, "role_override_at": now})
                changed = True

            for label, role in request.roles.items():
                if label in assigned and assigned[label].role is role:
                    continue

                assigned[label] = SpeakerAssignment(label=label, role=role, confirmed_by_ref=doctor.ref, confirmed_at=now)
                changed = True

            if not changed:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "The confirmation contains no changes.")

            return {"speakers": [assigned[label] for label in session.labels() if label in assigned], "segments": segments}

        return await self._decide(ctx, session_id, VoiceAction.SPEAKERS_CONFIRMED, request.base_revision, idempotency_key, (PERM_VOICE_REVIEW,), build)

    async def suggest_speaker_roles(self, ctx: ReviewerContext, session_id: str) -> Optional[RoleSuggestionSet]:
        """A hint for confirm_speakers, never a role: see medscribe.core.role_suggester for what this does and does
        not decide. Read-only -- it changes nothing and appends no event, so it needs no Idempotency-Key and no
        base_revision. ``None`` when there is nothing left to suggest about. Raises INTEGRATION_UNAVAILABLE when no
        suggester is wired, the same way creating a note does when self._notes is None."""

        self._authorize(ctx, PERM_VOICE_REVIEW)
        session = await self._load(ctx, session_id)

        if self._role_suggester is None:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, "Role suggestion is not configured.")

        language = session.detected_language()

        return await self._role_suggester.suggest(session, language=(language.value if language is not None else "en"))

    async def close(self, ctx: ReviewerContext, session_id: str, request: VoiceDecisionRequest, *, idempotency_key: str) -> VoiceSession:
        """End the recording. Everything the provider still has is stored first. A failed session is closed to keep what it has."""

        self._authorize(ctx, PERM_VOICE_RECORD)

        key = self._check_key(idempotency_key)
        current = await self._load(ctx, session_id)
        event_id = decision_event_id(ctx.tenant_id, current.session_id, ctx.doctor_ref, key)
        replay = self._replayed(current, event_id, VoiceAction.CLOSED)

        if replay is not None:
            return replay

        if request.base_revision != current.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The voice session has changed. Reload it and try again.")

        if VoiceAction.CLOSED not in ALLOWED_ACTIONS[current.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"A voice session that is {current.status.value} cannot be {_PAST[VoiceAction.CLOSED]}.")

        async def finish(session: VoiceSession) -> VoiceSession:
            return await self._finish_stream(ctx, session)

        return await self._decide(
            ctx, session_id, VoiceAction.CLOSED, current.revision, idempotency_key, (PERM_VOICE_RECORD,),
            lambda session, doctor: {"reason": _note(request.reason)} if request.reason else {}, prepare=finish,
        )

    async def _finish_stream(self, ctx: ReviewerContext, session: VoiceSession) -> VoiceSession:
        """Store what the provider still holds. A session that had a stream and lost it is ended as failed first, so the transcript says
        it may be incomplete."""

        if session.status is not VoiceStatus.OPEN:
            return session

        key = (ctx.tenant_id, session.session_id)

        async with self._lock_for(key):
            live = self._live.pop(key, None)

            if live is None:
                if self._from_recording(session):               # the transcript was made from one complete recording: there is no stream to lose
                    self._drop_recording(key)

                    return session

                self._drop_recording(key)

                if session.segments:
                    failed = await self._record_failure(ctx, session, "stream_lost")

                    return failed

                return session

            try:
                results = await asyncio.wait_for(live.stream.finish(), timeout=self._call_timeout)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - the provider's own message is never shown or stored
                self._live[key] = live
                await self._record_failure(ctx, session, exc.code if isinstance(exc, SttFailure) else "stt_failure")

                return await self._load(ctx, session.session_id)

            segments, _partials, rejected = self._accept(session, list(results), getattr(live.stream, "voice_evidence", None))

            return await self._append_segments(
                ctx, session, segments, rejected, stream_reference_match=getattr(live.stream, "reference_match", None)
            )

    async def review(self, ctx: ReviewerContext, session_id: str, request: VoiceDecisionRequest, *, idempotency_key: str) -> VoiceSession:
        """The doctor says this transcript, with these speaker roles, is what was said. Refused while anything is left to resolve."""

        async def consent(session: VoiceSession) -> VoiceSession:
            await self._require_consent(ctx, session.patient_ref)

            return session

        def build(session: VoiceSession, doctor: Author) -> Dict[str, Any]:
            if (_note(request.reason) or "").lower().startswith(AUTOMATIC_REVIEW):
                raise WorkflowError(ErrorCode.INVALID_INPUT, "That reason is reserved for automatic drafts.")

            issues = session.blocking_issues()

            if issues:
                raise WorkflowError(
                    ErrorCode.BLOCKING_FLAGS_UNACKNOWLEDGED,
                    f"{len(issues)} thing(s) are left to resolve before the transcript can be reviewed.",
                )

            return {"reference": session.transcript_digest(), "reason": _note(request.reason) if request.reason else None}

        return await self._decide(ctx, session_id, VoiceAction.REVIEWED, request.base_revision, idempotency_key, (PERM_VOICE_REVIEW,), build, prepare=consent)

    async def reopen(self, ctx: ReviewerContext, session_id: str, request: VoiceDecisionRequest, *, idempotency_key: str) -> VoiceSession:
        """End the review so the transcript can be changed again."""

        return await self._decide(
            ctx, session_id, VoiceAction.REOPENED, request.base_revision, idempotency_key, (PERM_VOICE_REVIEW,),
            lambda session, doctor: {"reason": _note(request.reason)} if request.reason else {},
        )

    async def cancel(self, ctx: ReviewerContext, session_id: str, request: VoiceDecisionRequest, *, idempotency_key: str) -> VoiceSession:
        """Drop the session. The stream, if any, is aborted. The transcript received so far stays in the record."""

        reason = _note(request.reason)

        if reason is None or len(reason) < 3:
            self._authorize(ctx, PERM_VOICE_RECORD)

            raise WorkflowError(ErrorCode.INVALID_INPUT, "A reason is required for this action.")

        async def abort(session: VoiceSession) -> VoiceSession:
            await self._abort((ctx.tenant_id, session.session_id))

            return session

        return await self._decide(
            ctx, session_id, VoiceAction.CANCELLED, request.base_revision, idempotency_key, (PERM_VOICE_RECORD,),
            lambda session, doctor: {"reason": reason}, prepare=abort,
        )

    # --- note ------------------------------------------------------------------------------------------------------------------

    def consultation_of(self, session: VoiceSession, request: CreateNoteFromVoiceRequest | None = None) -> ConsultationInput:
        """The consultation the note workflow receives: the reviewed transcript, with the doctor-confirmed role of each speaker. A corrected
        segment carries no recognition score (the doctor wrote it); every other segment keeps its score so low confidence still shows up."""

        ordered = sorted((s for s in session.segments if s.is_speech), key=lambda s: (s.start_ms, s.seq))     # never what the doctor marked as not speech
        roles: Dict[str, Speaker] = {a.label: a.role for a in session.speakers}

        def speaker_id(s: VoiceSegment) -> Optional[str]:
            """The voice label, or for a segment whose role the doctor chose for that segment alone, a label that stands for that choice."""

            if s.role_override is None:
                return s.speaker_label

            roles.setdefault(f"chosen_{s.role_override.value}", s.role_override)

            return f"chosen_{s.role_override.value}"

        transcript = FinalSTTTranscript(
            utterances=[
                STTUtterance(
                    text=s.text, speaker_id=speaker_id(s), start_ms=s.start_ms, end_ms=s.end_ms,
                    asr_confidence=None if s.resolution is SegmentResolution.CORRECTED else s.asr_confidence,
                )
                for s in ordered
            ],
            language=session.language if session.language is not Language.AUTO else (session.detected_language() or Language.AUTO),
        )
        built = build_consultation_from_stt(
            transcript, tenant_id=session.tenant_id, doctor_ref=session.doctor_ref, patient_ref=session.patient_ref,
            encounter_ref=session.encounter_ref, verified_speaker_roles=roles,
        )
        changes: Dict[str, Any] = {"dialect_hint": session.dialect_hint}

        if session.automatic:
            changes["segments"] = self._with_automatic_roles(session, ordered, built.segments)
        else:
            changes["segments"] = self._without_two_voice_lines(session, ordered, built.segments)

        if request is not None:
            changes.update(output_language=request.output_language, clinical_context=request.clinical_context)

        return ConsultationInput.model_validate({**built.model_dump(), **changes})

    @staticmethod
    def _without_two_voice_lines(session: VoiceSession, ordered: List[VoiceSegment], built: List[TranscriptSegmentIn]) -> List[TranscriptSegmentIn]:
        """For a MANUAL draft: a role confirmed for a VOICE (its label) is not a confirmation of a LINE that holds two voices (its own voice
        evidence: the start or the end sounds like the other person, speaker_resolution.two_voices). Such a line reaches the note as unknown,
        so what rests on it is unclear there and, when it matters clinically, a review item; a role the clinician chose for the line itself
        is kept. Without voice evidence nothing changes (nothing is decided from the words)."""

        out: List[TranscriptSegmentIn] = []

        for segment, part in zip(ordered, built):
            if segment.role_override is None and part.speaker in (Speaker.DOCTOR, Speaker.PATIENT) and speaker_resolution.two_voices(segment) is not None:
                out.append(TranscriptSegmentIn.model_validate({**part.model_dump(), "speaker": Speaker.UNKNOWN, "speaker_inferred": False,
                                                               "speaker_confidence": None}))
                continue

            out.append(part)

        return out

    @staticmethod
    def _with_automatic_roles(session: VoiceSession, ordered: List[VoiceSegment], built: List[TranscriptSegmentIn]) -> List[TranscriptSegmentIn]:
        """For an AUTOMATIC draft: a segment the clinician did not decide takes its automatic role, marked as inferred with its confidence, when
        that confidence is at least ``NOTE_MIN_CONFIDENCE``; an uncertain or weaker one stays unknown in the note (its automatic resolution is kept
        on the recording's own segment, for the record). A clinician's decision is never replaced."""

        out: List[TranscriptSegmentIn] = []

        for segment, part in zip(ordered, built):
            auto = segment.auto_speaker
            decided = segment.role_override is not None or any(a.label == segment.speaker_label for a in session.speakers if segment.speaker_label)

            if decided and segment.role_override is None and auto is not None and "two_voices_in_segment" in auto.evidence:
                # the clinician confirmed the VOICE, but this line holds two voices: neither person's in the note
                out.append(TranscriptSegmentIn.model_validate({**part.model_dump(), "speaker": Speaker.UNKNOWN, "speaker_inferred": False,
                                                               "speaker_confidence": None}))
                continue

            if decided or auto is None or auto.role is AutoRole.UNCERTAIN or auto.method == "clinician" or auto.confidence < speaker_resolution.NOTE_MIN_CONFIDENCE:
                out.append(part)                      # a weaker resolution reaches the note as unknown: what rests on it is unclear there, never relied on
                continue

            out.append(TranscriptSegmentIn.model_validate({
                **part.model_dump(), "speaker": Speaker.DOCTOR if auto.role is AutoRole.DOCTOR else Speaker.PATIENT,
                "speaker_inferred": True, "speaker_confidence": auto.confidence,
            }))

        return out

    async def create_automatic_note(
        self, ctx: ReviewerContext, session_id: str, request: CreateNoteFromVoiceRequest, *, idempotency_key: str
    ) -> NoteResult:
        """Record -> automatic processing -> SOAP draft, with no review of every segment: the automatic speaker resolution of every segment is stored
        with a ``reviewed`` event whose reason says it was AUTOMATIC (and whose SHA-256 covers the automatic roles), then the note DRAFT is made exactly
        as ``create_note`` makes it. The doctor still reviews and approves the note, where uncertain attribution that matters clinically is a review
        item. Repeating the call with the same key returns the same note."""

        self._authorize(ctx, PERM_VOICE_REVIEW, PERM_GENERATE)

        if self._notes is None:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, "Note generation is not available.")

        key = self._check_key(idempotency_key)
        review_key, note_key = "auto-review:" + _digest("auto-review", key), "auto-note:" + _digest("auto-note", key)
        current = await self._load(ctx, session_id)

        if current.status is VoiceStatus.NOTE_CREATED:
            replay = self._replayed(current, decision_event_id(ctx.tenant_id, current.session_id, ctx.doctor_ref, note_key), VoiceAction.NOTE_CREATED)

            if replay is not None:
                return NoteResult(replay, await self._notes.get(ctx, replay.note_id), False)

        if current.status is not VoiceStatus.REVIEWED or not current.automatic:
            if request.base_revision != current.revision:
                raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The voice session has changed. Reload it and try again.")

            def build(session: VoiceSession, doctor: Author) -> Dict[str, Any]:
                if session.blocking_issues(automatic=True):
                    raise WorkflowError(ErrorCode.BLOCKING_FLAGS_UNACKNOWLEDGED,
                                        "The transcript is empty or a low-confidence segment is left to resolve before a draft can be made.")

                found = speaker_resolution.resolve(session)
                resolutions = {r.seq: r.speaker for r in found}
                segments = [s if s.seq not in resolutions else VoiceSegment.model_validate({**s.model_dump(), "auto_speaker": resolutions[s.seq]})
                            for s in session.segments]

                return {"segments": segments, "reference": self._evolve(session, segments=segments).automatic_digest(),
                        "reason": speaker_resolution.review_reason(found)}

            async def consent(session: VoiceSession) -> VoiceSession:
                await self._require_consent(ctx, session.patient_ref)

                return session

            current = await self._decide(ctx, session_id, VoiceAction.REVIEWED, current.revision, review_key, (PERM_VOICE_REVIEW,), build, prepare=consent)

        return await self.create_note(ctx, session_id, CreateNoteFromVoiceRequest.model_validate({**request.model_dump(), "base_revision": current.revision}),
                                      idempotency_key=note_key)

    async def create_note(
        self, ctx: ReviewerContext, session_id: str, request: CreateNoteFromVoiceRequest, *, idempotency_key: str
    ) -> NoteResult:
        """Make a note DRAFT from a reviewed session through the existing note workflow. The note is not approved; the doctor reviews it there."""

        self._authorize(ctx, PERM_VOICE_REVIEW, PERM_GENERATE)

        if self._notes is None:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, "Note generation is not available.")

        key = self._check_key(idempotency_key)
        current = await self._load(ctx, session_id)
        event_id = decision_event_id(ctx.tenant_id, current.session_id, ctx.doctor_ref, key)
        replay = self._replayed(current, event_id, VoiceAction.NOTE_CREATED)

        if replay is not None:
            return NoteResult(replay, await self._notes.get(ctx, replay.note_id), False)

        if request.base_revision != current.revision:
            raise WorkflowError(ErrorCode.VERSION_CONFLICT, "The voice session has changed. Reload it and try again.")

        if VoiceAction.NOTE_CREATED not in ALLOWED_ACTIONS[current.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "A note can only be made from a reviewed voice session.")

        await self._require_consent(ctx, current.patient_ref)

        reviewed = current.last_review()

        if reviewed is None or reviewed.reference != (current.automatic_digest() if current.automatic else current.transcript_digest()):
            raise ClinicalNotesError(ErrorCode.INTERNAL_ERROR, "The transcript is not the one that was reviewed.")

        result = await self._notes.create_draft(ctx, self.consultation_of(current, request))
        note_id = result.draft.note_id
        updated = self._next(current, VoiceAction.NOTE_CREATED, Author(kind="clinician", ref=ctx.doctor_ref), event_id, reference=note_id, note_id=note_id)
        stored = await self._store(ctx, current, updated, lambda latest: self._replayed(latest, event_id, VoiceAction.NOTE_CREATED))

        if stored.note_id != note_id:  # lost a race with the same request: the winner's note is the one linked
            return NoteResult(stored, await self._notes.get(ctx, stored.note_id), False)

        return NoteResult(stored, result.draft, True)


_PAST = {
    VoiceAction.CORRECTED: "corrected",
    VoiceAction.ACKNOWLEDGED: "acknowledged",
    VoiceAction.SPEAKERS_CONFIRMED: "confirmed",
    VoiceAction.CLOSED: "closed",
    VoiceAction.REVIEWED: "reviewed",
    VoiceAction.REOPENED: "reopened",
    VoiceAction.CANCELLED: "cancelled",
    VoiceAction.NOTE_CREATED: "turned into a note",
}


def _note(reason: str | None) -> str | None:
    if reason is None:
        return None

    reason = reason.strip()[:MAX_REASON_CHARS]

    return reason or None
