"""The two stages of the passive scribe, as methods of the voice service: RECORDING (upload and check the complete recording) and TRANSCRIPTION (hand the
complete recording to the recogniser, once, and store the transcript only if the whole recording was recognised).

    upload chunks ──▶ complete (checked) ──▶ READY_FOR_TRANSCRIPTION ──▶ transcribe ──▶ TRANSCRIPT_REVIEW (segments stored, audio released)
                                                       ▲                       │ failure
                                                       └───────────────────────┘  (nothing stored, the recording is kept: try again)

What this stage keeps honest:

* Uploading a chunk never reaches the provider. A provider that is down, slow or refusing cannot make an UPLOAD fail, and an upload failure is never a provider
  failure. They are different requests with different errors.
* A failed transcription does not end the session. It records WHICH LAYER failed (the audio, the speech finding, the connection to the provider, its
  authentication, its answer, a limit) and a few numbers (attempts, last status, request size, the stretch that failed, what the connection saw), never the audio, the
  text, an address or a credential. The recording stays READY and can be transcribed again.
* Nothing is stored until the recording has been recognised from start to end. So a failure leaves no half transcript, and a repeat after success is a
  repeat: the transcript that was stored is returned and the provider is not asked again. A retry after a failure does not ask the provider again for stretches it
  already answered (the recogniser keeps those answers in memory until the transcription succeeds or the recording is discarded).
* A transcription that finds no speech is reported as exactly that (``no_speech``), never as a transcript.
* The transcript is stored through the same ``segments_added`` event as before, marked with the recording's fingerprint, so the history shows that it was made from one
  complete recording and a closed session is never mistaken for a lost stream.
"""

from __future__ import annotations

import asyncio
import json
import logging
import traceback
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import ClinicalNotesError, WorkflowError
from medscribe.domain.review import ReviewerContext
from medscribe.domain.types import PERM_VOICE_RECORD, PERM_VOICE_VIEW
from medscribe.domain.voice import (
    CompleteRecordingRequest,
    RecordingState,
    RecordingStatus,
    TranscriptionFailure,
    TranscriptionPhase,
    TranscriptionProgress,
    VoiceEvent,
    VoiceAction,
    VoiceSession,
    VoiceStatus,
    pipeline_of,
)
from medscribe.ports.speech_to_text import MAX_AUDIO_CHUNK_BYTES, AudioChunk, SttFailure, SttUnavailable, layer_of, safe_detail
from medscribe.voice.recording import (
    MAX_HELD_RECORDINGS,
    MAX_RECORDING_BYTES,
    MIN_RECORDING_MS,
    RECORDING_TTL_SECONDS,
    SAMPLE_RATE_HZ,
    BYTES_PER_SAMPLE,
    Recording,
    RecordingError,
)

logger = logging.getLogger("medscribe.voice.transcription")

PIECE_BYTES = 64 * 1024                  # the recording is handed to the recogniser in pieces of this size, in order (about two seconds each)
# ONE PASS (medscribe/adapters/local_stt.py, recognise_once_at_end): a recogniser that offers it is asked to send NOTHING while the recording is
# handed over and to recognise each final piece of speech once, in ``finish``, after the speaker grouping. Each step of that ``finish`` (the
# speaker grouping, then each stretch) is held to the same per-call wait each piece of the recording had before; the whole ``finish`` may take
# as long as all of those calls together could have taken (one per piece, plus the finish itself), so a long consultation is never cut off.
RECORDING_MARK = ":rec="                 # in the reference of the ``segments_added`` event of a transcript that was made from one complete recording

_LAYER_TEXT = {
    "audio_validation": "The recogniser refused the audio (its format or order).",
    "segmentation": "Finding the speech in the recording failed on this computer (voice-activity detection).",
    "provider_authentication": "The speech-to-text provider refused the request: the key or the account was not accepted. Nothing was recognised.",
    "provider_rate_limit": "The provider answered that the rate limit was exceeded. Try again in a little while.",
    "provider_timeout": "The provider did not answer in time.",
    "provider_connection": "The connection to the provider could not be opened, or was closed while a request was waiting.",
    "provider_response": "The provider answered in a form this software does not read.",
    "provider_error": "The provider reported an error.",
    "provider_request_size": "The provider refused the size of a request.",
    "provider_request": "The provider refused a request as invalid.",
    "recogniser_internal": "The recogniser failed on this computer.",
    "service_timeout": "The recogniser took longer than this server waits.",
    "gate": "Speech recognition is not available right now (the privacy gate, the attestation or a missing setting), so nothing was sent.",
    "unclassified": "The recogniser failed for a reason it did not give.",
    "internal": "This server failed while transcribing.",
}
_RETRY_AS_IS = frozenset({"provider_timeout", "provider_rate_limit", "provider_connection", "provider_error", "service_timeout", "provider_request_size", "gate", "segmentation", "unclassified"})


@dataclass(frozen=True)
class TranscribeResult:
    session: VoiceSession
    recording: RecordingStatus
    created: bool                        # False: this recording had already been transcribed and that transcript is returned (nothing was asked of the provider)


class RecordingMixin:
    """Methods of ``VoiceService``. They use its repository, recogniser, clock, locks and the helpers named below."""

    _recordings: Dict[Tuple[str, str], Recording]

    # --- helpers ---------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _from_recording(session: VoiceSession) -> bool:
        return any(e.action is VoiceAction.SEGMENTS_ADDED and RECORDING_MARK in (e.reference or "") for e in session.events)

    @staticmethod
    def _recording_error(error: RecordingError) -> WorkflowError:
        code = {
            "recording_too_long": ErrorCode.PAYLOAD_TOO_LARGE,
            "chunk_conflict": ErrorCode.IDEMPOTENCY_CONFLICT,
            "recording_complete": ErrorCode.INVALID_TRANSITION,
            "audio_released": ErrorCode.INVALID_TRANSITION,
        }.get(error.code, ErrorCode.INVALID_INPUT)

        return WorkflowError(code, error.message, details=[{"layer": "recording_upload", "code": error.code}])

    def _drop_recording(self, key: Tuple[str, str]) -> None:
        held = self._recordings.pop(key, None)

        if held is not None:
            held.release_audio()
            forget = getattr(self._stt, "forget", None)

            if callable(forget):
                forget(key[1])

    def _reap_recordings(self) -> None:
        now = self._monotonic()

        for key in [k for k, held in self._recordings.items() if held.run.phase != "running" and now - held.last_used > RECORDING_TTL_SECONDS]:
            self._drop_recording(key)

    def _check_recording_chunk(self, chunk_seq: int, data: Any) -> None:
        if not isinstance(chunk_seq, int) or isinstance(chunk_seq, bool) or chunk_seq < 1:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "The chunk number must be a positive integer.")

        if not isinstance(data, (bytes, bytearray)) or not data:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An audio chunk is not empty.")

        if len(data) > MAX_AUDIO_CHUNK_BYTES:
            raise WorkflowError(ErrorCode.PAYLOAD_TOO_LARGE, f"An audio chunk is at most {MAX_AUDIO_CHUNK_BYTES} bytes.")

        if len(data) % BYTES_PER_SAMPLE:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An audio chunk holds whole 16-bit samples (an even number of bytes).")

    def _status_of(self, session_id: str, held: Optional[Recording], session: Optional[VoiceSession] = None) -> RecordingStatus:
        base = dict(session_id=session_id, max_bytes=MAX_RECORDING_BYTES, max_duration_ms=MAX_RECORDING_BYTES * 1000 // (SAMPLE_RATE_HZ * BYTES_PER_SAMPLE),
                    min_duration_ms=MIN_RECORDING_MS)

        if held is None:
            if session is not None and self._from_recording(session):          # the server was restarted since: only the history remains
                return RecordingStatus(**base, state=RecordingState.TRANSCRIBED, pipeline=pipeline_of(RecordingState.TRANSCRIBED),
                                       transcription=TranscriptionProgress(phase=TranscriptionPhase.DONE, segments_added=len(session.segments)))

            return RecordingStatus(**base)

        now = self._monotonic()
        run = held.run
        counts = dict(run.counts)
        progress = getattr(run.stream, "progress", None) if run.phase == "running" else None

        if callable(progress):
            try:
                counts = {k: int(v) for k, v in progress().items()}
            except Exception:  # noqa: BLE001 - a progress report is never worth failing a status read
                pass

        if run.phase == "running":
            state = RecordingState.TRANSCRIBING
        elif run.phase == "done":
            state = RecordingState.TRANSCRIBED
        elif held.ready:
            state = RecordingState.READY
        else:
            state = RecordingState.RECEIVING

        failure = None if run.failure is None else TranscriptionFailure.model_validate(run.failure)
        recognised = run.phase != "idle"

        return RecordingStatus(
            **base,
            state=state,
            pipeline=pipeline_of(state),
            chunks=held.chunks,
            bytes=held.bytes_total,
            duration_ms=held.duration_ms,
            sha256=held.sha256,
            peak_percent=min(100, round(held.peak * 100 / 32768)) if held.ready else None,
            audio_held=held.audio_held,
            expires_in_seconds=max(0, int(RECORDING_TTL_SECONDS - (now - held.last_used))) if held.audio_held else None,
            transcription=TranscriptionProgress(
                phase=TranscriptionPhase(run.phase),
                attempts=run.attempts,
                stage=run.stage if run.phase == "running" else None,
                counts=counts,
                elapsed_ms=run.elapsed_ms(now),
                segments_added=run.segments_added,
                failure=failure,
                provider=self._stt.provider_name if recognised else None,
                model=getattr(self._stt, "model_name", None) if recognised else None,
            ),
        )

    # --- the recording stage ---------------------------------------------------------------------------------------------------

    async def recording_chunk(self, ctx: ReviewerContext, session_id: str, chunk_seq: int, data: bytes) -> RecordingStatus:
        """Store one chunk of the complete recording (numbered from 1, in order). Nothing is sent to any provider."""

        self._authorize(ctx, PERM_VOICE_RECORD)
        self._check_recording_chunk(chunk_seq, data)
        key = (ctx.tenant_id, session_id)

        async with self._lock_for(key):
            self._reap_recordings()
            session = await self._load(ctx, session_id)

            if session.status is not VoiceStatus.OPEN:
                raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"A voice session that is {session.status.value} takes no more audio.")

            if session.segments:
                raise WorkflowError(ErrorCode.INVALID_TRANSITION, "This session already has a transcript. Open a new session to record again.")

            held = self._recordings.get(key)

            if held is None:
                if chunk_seq != 1:
                    raise WorkflowError(ErrorCode.INVALID_INPUT, "Audio starts at chunk 1.", details=[{"layer": "recording_upload", "code": "chunk_out_of_order"}])

                await self._require_consent(ctx, session.patient_ref)

                if len(self._recordings) >= MAX_HELD_RECORDINGS:
                    raise WorkflowError(ErrorCode.PAYLOAD_TOO_LARGE, "The server is holding as many recordings as it can. Try again in a moment.")

                held = self._recordings[key] = Recording(clock=self._monotonic)

            if held.run.phase == "running":
                raise WorkflowError(ErrorCode.INVALID_TRANSITION, "This recording is being transcribed.")

            try:
                held.accept(chunk_seq, bytes(data))
            except RecordingError as error:
                raise self._recording_error(error) from None

            return self._status_of(session_id, held)

    async def complete_recording(self, ctx: ReviewerContext, session_id: str, request: CompleteRecordingRequest) -> RecordingStatus:
        """The browser says it has sent everything. Check that the server holds exactly that, in the right format, and mark the recording READY."""

        self._authorize(ctx, PERM_VOICE_RECORD)
        key = (ctx.tenant_id, session_id)

        async with self._lock_for(key):
            session = await self._load(ctx, session_id)

            if session.status is not VoiceStatus.OPEN:
                raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"A voice session that is {session.status.value} takes no more audio.")

            held = self._recordings.get(key)

            if held is None:
                raise WorkflowError(ErrorCode.INVALID_INPUT, "The server holds no recording for this session. Upload the recording first.",
                                    details=[{"layer": "recording_upload", "code": "no_recording"}])

            if held.run.phase == "running":
                raise WorkflowError(ErrorCode.INVALID_TRANSITION, "This recording is being transcribed.")

            try:
                held.complete(request.chunks, request.bytes, request.sha256)
            except RecordingError as error:
                raise self._recording_error(error) from None

            return self._status_of(session_id, held)

    async def get_recording(self, ctx: ReviewerContext, session_id: str) -> RecordingStatus:
        """Facts about the recording the server holds, and how far its transcription is. Safe to call while a transcription runs (it waits for nothing)."""

        self._authorize(ctx, PERM_VOICE_VIEW)
        session = await self._load(ctx, session_id)
        self._reap_recordings()

        return self._status_of(session_id, self._recordings.get((ctx.tenant_id, session_id)), session)

    async def discard_recording(self, ctx: ReviewerContext, session_id: str) -> RecordingStatus:
        """Throw the held recording away so the doctor can record again. Refused while it is being transcribed."""

        self._authorize(ctx, PERM_VOICE_RECORD)
        key = (ctx.tenant_id, session_id)

        async with self._lock_for(key):
            session = await self._load(ctx, session_id)
            held = self._recordings.get(key)

            if held is not None and held.run.phase == "running":
                raise WorkflowError(ErrorCode.INVALID_TRANSITION, "This recording is being transcribed. Wait for it to finish.")

            self._drop_recording(key)

            return self._status_of(session_id, None, session)

    # --- the transcription stage -----------------------------------------------------------------------------------------------

    def _describe_failure(self, error: BaseException) -> Tuple[Dict[str, Any], ErrorCode]:
        """(what the page shows, the API error code). Only layers, short codes and numbers: never the exception's own text."""

        if isinstance(error, SttUnavailable):
            layer, code, detail, api = "gate", "provider_unavailable", {}, ErrorCode.INTEGRATION_UNAVAILABLE
        elif isinstance(error, SttFailure):
            layer, code, detail, api = error.layer, error.code, safe_detail(error.detail), ErrorCode.INTEGRATION_FAILED
        elif isinstance(error, (asyncio.TimeoutError, TimeoutError)):
            layer, code, detail, api = "service_timeout", "stt_timeout", {}, ErrorCode.INTEGRATION_FAILED
        elif isinstance(error, RecordingError):
            layer, code, detail, api = "audio_validation", error.code, {}, ErrorCode.INTEGRATION_FAILED
        else:
            layer, code, detail, api = "internal", "transcription_failed", {}, ErrorCode.INTERNAL_ERROR

        return {"layer": layer, "code": code, "detail": detail, "retryable": layer in _RETRY_AS_IS or layer == "provider_authentication"}, api

    async def transcribe_recording(self, ctx: ReviewerContext, session_id: str) -> TranscribeResult:
        """Recognise the complete recording and store the transcript. See the module text for what fails, what is kept and what is repeated safely."""

        self._authorize(ctx, PERM_VOICE_RECORD)
        key = (ctx.tenant_id, session_id)
        session = await self._load(ctx, session_id)

        if self._from_recording(session):                                        # this recording was already transcribed: that transcript is the answer
            return TranscribeResult(session, self._status_of(session_id, self._recordings.get(key), session), False)

        if session.status is not VoiceStatus.OPEN:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, f"A voice session that is {session.status.value} cannot be transcribed.")

        if session.segments:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "This session already has a transcript that was not made from a complete recording.")

        held = self._recordings.get(key)

        if held is None or not held.audio_held:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "The server holds no recording for this session (it may have been restarted). Upload the recording again.",
                                details=[{"layer": "recording_upload", "code": "no_recording"}])

        if not held.ready:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "The recording is not complete yet. Finish uploading it first.",
                                details=[{"layer": "recording_upload", "code": "not_ready"}])

        run = held.run

        if run.phase == "running":
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "This recording is already being transcribed.")

        # nothing is awaited between the check above and this line: two presses of Transcribe cannot both start
        run.phase, run.stage, run.failure, run.counts = "running", "starting", None, {}
        run.attempts += 1
        run.started_at, run.finished_at = self._monotonic(), None
        held.touch()
        stream = None

        try:
            await self._require_consent(ctx, session.patient_ref)
            live = await self._open(ctx, session)
            stream = live.stream
            run.stream = stream
            one_pass = getattr(stream, "recognise_once_at_end", None)

            if callable(one_pass):                                                # nothing is sent until the speakers are known; each piece once
                one_pass(step_seconds=self._call_timeout)
            run.stage = "recognising"
            pcm = held.pcm()

            results: list = []

            for seq, start in enumerate(range(0, len(pcm), PIECE_BYTES), start=1):
                await asyncio.wait_for(stream.send(AudioChunk(seq=seq, data=pcm[start:start + PIECE_BYTES])), timeout=self._call_timeout)
                results.extend(await asyncio.wait_for(stream.poll(), timeout=self._call_timeout))          # an adapter that streams has results ready as it goes

            run.stage = "speakers"
            results.extend(await asyncio.wait_for(stream.finish(), timeout=self._finish_timeout(len(pcm)) if callable(one_pass) else self._call_timeout))
            self._keep_counts(run)
            run.stage = "saving"
            segments, _partials, rejected = self._accept(session, results, getattr(stream, "voice_evidence", None))

            if not segments:
                run.phase, run.stage, run.finished_at = "no_speech", None, self._monotonic()
                await self._close_stream(stream)

                return TranscribeResult(session, self._status_of(session_id, held, session), False)

            # Phase 1, item 4: the comparison with the doctor's enrolled voice (if one was loaded when the stream opened) is carried onto
            # the session from here too -- this complete-recording path is the one the consultation page uses.
            stored = await self._append_segments(ctx, session, segments, rejected, recording=held.sha256,
                                                 stream_reference_match=getattr(stream, "reference_match", None))
        except asyncio.CancelledError:
            self._keep_counts(run)
            self._mark_failed(run, session_id, {"layer": "service_timeout", "code": "request_cancelled", "detail": {}, "retryable": True})
            await self._close_stream(stream)
            raise
        except ClinicalNotesError as error:
            # a refusal made before anything was sent (consent, the privacy gate, a missing setting) or a limit hit while storing: the recording is kept either way
            self._keep_counts(run)
            gate = error.code in (ErrorCode.INTEGRATION_UNAVAILABLE, ErrorCode.CONSENT_REQUIRED, ErrorCode.CONSENT_UNAVAILABLE)
            fail = {"layer": "gate" if gate else ("provider_connection" if error.code is ErrorCode.INTEGRATION_FAILED else "storage"),
                    "code": error.code.value, "detail": {}, "retryable": True}
            self._mark_failed(run, session_id, fail)
            await self._close_stream(stream)
            error.details = [self._public_failure(run)]

            raise
        except Exception as error:  # noqa: BLE001 - the exception's own text is never shown or stored: only its layer, a code and numbers
            self._keep_counts(run)
            fail, api = self._describe_failure(error)

            if fail["layer"] == "internal":                                          # a bug here: where it was raised and what kind it was, never its message
                frames = traceback.extract_tb(error.__traceback__)
                where = f"{frames[-1].filename.replace(chr(92), '/').rsplit('/', 1)[-1]}:{frames[-1].lineno}" if frames else "unknown"
                logger.error("voice_transcription_internal_error session=%s exc_type=%s frame=%s", session_id, type(error).__name__, where)

            self._mark_failed(run, session_id, fail)
            await self._close_stream(stream)

            raise WorkflowError(api, self._failure_sentence(fail), details=[self._public_failure(run)]) from None

        run.phase, run.stage, run.finished_at, run.segments_added = "done", None, self._monotonic(), len(segments)
        await self._close_stream(stream)
        held.release_audio()                                                      # the transcript is stored; the audio is no longer needed here
        forget = getattr(self._stt, "forget", None)

        if callable(forget):
            forget(session_id)

        return TranscribeResult(stored, self._status_of(session_id, held, stored), True)

    def _finish_timeout(self, audio_bytes: int) -> float:
        """How long a one-pass ``finish`` may take for a recording of ``audio_bytes``: the per-call wait once for every piece the recording is handed
        over in and once for the finish itself -- what all the calls of the two-pass recognition together could take. Each step inside keeps the
        per-call wait of its own."""

        return self._call_timeout * (1 + -(-max(0, audio_bytes) // PIECE_BYTES))

    @staticmethod
    def _keep_counts(run: Any) -> None:
        progress = getattr(run.stream, "progress", None)

        if callable(progress):
            try:
                run.counts = {k: int(v) for k, v in progress().items()}
            except Exception:  # noqa: BLE001
                pass

    @staticmethod
    async def _close_stream(stream: Any) -> None:
        if stream is not None:
            try:
                await asyncio.wait_for(stream.abort(), timeout=5.0)
            except Exception:  # noqa: BLE001 - the stream is finished with either way
                pass

    @staticmethod
    def _failure_sentence(fail: Dict[str, Any]) -> str:
        return (f"Transcription failed ({fail['layer']}). {_LAYER_TEXT.get(fail['layer'], _LAYER_TEXT['unclassified'])} "
                "The recording is kept and nothing was added to the transcript: it can be transcribed again.")

    def _mark_failed(self, run: Any, session_id: str, fail: Dict[str, Any]) -> None:
        run.phase, run.stage, run.finished_at = "failed", None, self._monotonic()
        run.stream = None
        run.failure = {
            "layer": fail["layer"], "code": fail["code"], "message": self._failure_sentence(fail)[:400],
            "retryable": bool(fail["retryable"]), "detail": dict(fail.get("detail") or {}), "attempt": run.attempts,
        }
        # one line for whoever runs the server: layers, codes and numbers only (the session id is an opaque hash, never a patient or a doctor)
        logger.warning("voice_transcription_failed session=%s attempt=%d layer=%s code=%s detail=%s counts=%s", session_id, run.attempts, fail["layer"], fail["code"],
                       json.dumps(run.failure["detail"], sort_keys=True), json.dumps(run.counts, sort_keys=True))

    @staticmethod
    def _public_failure(run: Any) -> Dict[str, Any]:
        return {**(run.failure or {}), "counts": dict(run.counts)}
