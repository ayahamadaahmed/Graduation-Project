"""Doctor voice-reference workflow: enroll once, recognise automatically. See medscribe/domain/voice_reference.py's
module docstring for the full design and the rules this keeps.

What this guarantees, mirroring voice_service.py's own discipline:

* **Self-service only.** Every operation acts on the CALLER's own profile (``ctx.doctor_ref``); there is no parameter
  to pass a different doctor in, so a doctor can never enroll, re-enroll, revoke, view or delete anyone else's voice
  reference -- by construction, not by a check that could be forgotten. Tenant isolation is the same: the repository
  is always addressed by ``(ctx.tenant_id, ctx.doctor_ref)``, never by an id read from elsewhere.
* **No raw audio survives this call.** The enrollment clip is handed to the embedding port as plain bytes, the port
  returns a vector, and the clip goes out of scope at the end of the method. Nothing here writes, logs or stores it.
* **Explicit consent, every capture.** ``enroll`` and ``re_enroll`` both require ``request.consent_acknowledged is
  True``; anything else is refused before the audio is even looked at.
* **Revoke over delete by default.** ``revoke`` clears the embedding but keeps the audit trail; ``delete`` is the
  stronger, rarer operation for when the doctor wants the record itself gone (see ``ports/voice_reference.py``'s
  ``purge``).
* **Exactly once, as far as this side can make it.** Every change needs an ``Idempotency-Key``; repeating a request
  returns the stored result rather than raising (``delete`` is naturally idempotent and needs none).
* **A broken or unconfigured embedder never corrupts a profile.** With no embedder wired, enroll/re-enroll raise
  ``INTEGRATION_UNAVAILABLE`` before touching the repository; a clip the embedder refuses (too short, silent, wrong
  sample rate) raises ``INVALID_INPUT`` with no audio in the message, and nothing is stored either way.

Tenant isolation at the transport layer, encryption at rest and backup/retention are the repository's and the
production database's job (a future SQL-backed implementation of this port never sees or decides any of that) --
the same convention the project already keeps for the note store.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from datetime import datetime
from typing import Optional, Tuple

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import AuthorizationError, WorkflowError
from medscribe.domain.review import Author, ReviewerContext
from medscribe.domain.types import PERM_VOICE_REFERENCE_MANAGE, utcnow
from medscribe.domain.voice_reference import (
    ALLOWED_ACTIONS,
    DoctorVoiceProfile,
    EnrollVoiceReferenceRequest,
    RevokeVoiceReferenceRequest,
    VoiceReferenceAction,
    VoiceReferenceEvent,
    VoiceReferenceStatus,
)
from medscribe.ports.voice_embedding import CLIPPED_AUDIO, MULTIPLE_VOICES, NOT_ENOUGH_SPEECH, VoiceEmbeddingFailure, VoiceEmbeddingPort
from medscribe.ports.voice_reference import VoiceReferenceRepository

MAX_ENROLLMENT_SECONDS = 30.0
ENROLLMENT_SAMPLE_RATE_HZ = 16_000
MAX_ENROLLMENT_AUDIO_BYTES = int(MAX_ENROLLMENT_SECONDS * ENROLLMENT_SAMPLE_RATE_HZ) * 2  # 16-bit samples

_DENIED = "The caller is not permitted to perform this action."
_NOT_FOUND = "No voice reference profile is enrolled for this doctor."
_KEY = re.compile(r"^[A-Za-z0-9_\-.:]{8,64}$")

# Why an enrollment recording was refused, in words for the doctor (the code itself is returned beside the message, in ``details``).
REFUSAL_MESSAGES = {
    NOT_ENOUGH_SPEECH: "The recording has too little clear speech. Read the passage aloud, alone, for about 15 seconds, and record again.",
    MULTIPLE_VOICES: "More than one voice was heard. Nobody else may speak while you enroll: record your own voice alone, and record again.",
    CLIPPED_AUDIO: "The recording is distorted because the microphone level is too high. Move a little further from the microphone and record again.",
    "clip_too_short_or_silent": "The recording has too little clear speech. Read the passage aloud, alone, for about 15 seconds, and record again.",
    "unsupported_sample_rate": "The recording is not 16 kHz mono audio, the only format accepted.",
}
_GENERIC_REFUSAL = "The enrollment recording could not be used. Record a short, clear sample of your own voice alone and try again."


def _denied() -> AuthorizationError:
    return AuthorizationError(ErrorCode.NOT_AUTHORIZED, _DENIED)


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:40]


def reference_event_id(tenant_id: str, doctor_ref: str, idempotency_key: str) -> str:
    """The event this exact (doctor, key) pair produces: the same key always gives the same id, so a retried
    enroll/re-enroll/revoke call is recognised as a repeat rather than a second action."""

    return "vre_" + _digest(tenant_id, doctor_ref, idempotency_key)


class VoiceReferenceService:

    def __init__(
        self, repository: VoiceReferenceRepository, embedder: Optional[VoiceEmbeddingPort] = None, *, now=utcnow, require_screening: bool = False,
    ) -> None:
        self._repository = repository
        self._embedder = embedder  # None: enrollment/re-enrollment are unavailable; get/revoke/delete still work
        self._now = now
        # True in every real composition (the application wiring): the embedder must also offer screen() (EnrollmentScreeningPort),
        # which refuses a recording with more than one voice, too little clear speech or distorted audio BEFORE anything is embedded.
        # An embedder without it then makes enrollment unavailable instead of silently skipping the check.
        self._require_screening = require_screening

    # --- helpers -------------------------------------------------------------------------------------------------

    @staticmethod
    def _authorize(ctx: ReviewerContext) -> None:
        if not isinstance(ctx, ReviewerContext) or PERM_VOICE_REFERENCE_MANAGE not in ctx.permissions:
            raise _denied()

    @staticmethod
    def _check_key(idempotency_key: str) -> str:
        if not isinstance(idempotency_key, str) or not _KEY.match(idempotency_key):
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An Idempotency-Key of 8 to 64 letters, digits or - _ . : is required.")

        return idempotency_key

    def _clock(self, profile: DoctorVoiceProfile) -> datetime:
        """The time of a new event: never before the profile's last change."""

        return max(self._now(), profile.updated_at)

    @staticmethod
    def _evolve(profile: DoctorVoiceProfile, **changes) -> DoctorVoiceProfile:
        """A new profile with ``changes``, validated again so its invariants hold."""

        data = {name: getattr(profile, name) for name in DoctorVoiceProfile.model_fields}
        data.update(changes)

        return DoctorVoiceProfile.model_validate(data)

    @staticmethod
    def _replayed(profile: DoctorVoiceProfile, event_id: str, action: VoiceReferenceAction) -> Optional[DoctorVoiceProfile]:
        """The profile as it is, when this exact request was already carried out; ``IDEMPOTENCY_CONFLICT`` when the
        key was used for something else."""

        for event in profile.events:
            if event.event_id == event_id:
                if event.action is not action:
                    raise WorkflowError(ErrorCode.IDEMPOTENCY_CONFLICT, "This Idempotency-Key was already used for a different action.")

                return profile

        return None

    @staticmethod
    def _check_audio(pcm_s16le: bytes) -> None:
        if not isinstance(pcm_s16le, (bytes, bytearray)) or not pcm_s16le:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An enrollment recording is not empty.")

        if len(pcm_s16le) % 2:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "An enrollment recording holds whole 16-bit samples (an even number of bytes).")

        if len(pcm_s16le) > MAX_ENROLLMENT_AUDIO_BYTES:
            raise WorkflowError(ErrorCode.PAYLOAD_TOO_LARGE, f"An enrollment recording is at most {MAX_ENROLLMENT_SECONDS:.0f} seconds.")

    async def _embed(self, pcm_s16le: bytes, sample_rate_hz: int) -> Tuple[Tuple[float, ...], str]:
        if self._embedder is None:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, "Voice enrollment is not available.")

        screen = getattr(self._embedder, "screen", None)

        if screen is None and self._require_screening:
            raise WorkflowError(ErrorCode.INTEGRATION_UNAVAILABLE, "Voice enrollment is not available: the recording quality check is not configured.")

        self._check_audio(pcm_s16le)

        try:
            if screen is not None:
                await asyncio.to_thread(screen, bytes(pcm_s16le), sample_rate_hz)

            vector = await asyncio.to_thread(self._embedder.embed, bytes(pcm_s16le), sample_rate_hz)
        except VoiceEmbeddingFailure as exc:
            raise WorkflowError(
                ErrorCode.INVALID_INPUT, REFUSAL_MESSAGES.get(exc.code, _GENERIC_REFUSAL), details=[{"layer": "enrollment_recording", "code": exc.code}],
            ) from None

        return tuple(float(x) for x in vector), self._embedder.model_name

    async def _store(
        self, ctx: ReviewerContext, before: DoctorVoiceProfile, after: DoctorVoiceProfile, event_id: str, action: VoiceReferenceAction,
    ) -> DoctorVoiceProfile:
        """Replace ``before`` by ``after``. If someone else got there first, look again: it may be this very
        request, already carried out."""

        try:
            await self._repository.replace(after, expected_revision=before.revision)
        except WorkflowError as exc:
            if exc.code is not ErrorCode.VERSION_CONFLICT:
                raise

            latest = await self._repository.get(ctx.tenant_id, ctx.doctor_ref)
            replay = None if latest is None else self._replayed(latest, event_id, action)

            if replay is None:
                raise

            return replay

        return after

    # --- read ------------------------------------------------------------------------------------------------------

    async def get(self, ctx: ReviewerContext) -> Optional[DoctorVoiceProfile]:
        """The caller's own profile, or ``None`` if they have never enrolled."""

        self._authorize(ctx)

        return await self._repository.get(ctx.tenant_id, ctx.doctor_ref)

    # --- write -----------------------------------------------------------------------------------------------------

    async def enroll(
        self, ctx: ReviewerContext, request: EnrollVoiceReferenceRequest, pcm_s16le: bytes, *,
        sample_rate_hz: int = ENROLLMENT_SAMPLE_RATE_HZ, idempotency_key: str,
    ) -> DoctorVoiceProfile:
        """The doctor's first enrollment. Repeating the call with the same key returns the same profile without
        embedding the audio again. If a profile already exists (active or revoked), use ``re_enroll`` instead."""

        self._authorize(ctx)

        if request.consent_acknowledged is not True:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "You must acknowledge recording a voice-only sample before enrolling.")

        key = self._check_key(idempotency_key)
        event_id = reference_event_id(ctx.tenant_id, ctx.doctor_ref, key)
        existing = await self._repository.get(ctx.tenant_id, ctx.doctor_ref)

        if existing is not None:
            replay = self._replayed(existing, event_id, VoiceReferenceAction.ENROLLED)

            if replay is not None:
                return replay

            raise WorkflowError(
                ErrorCode.INVALID_TRANSITION, "A voice reference profile already exists for this doctor. Use re-enrollment instead."
            )

        vector, model_name = await self._embed(pcm_s16le, sample_rate_hz)
        now = self._now()
        event = VoiceReferenceEvent(
            event_id=event_id, action=VoiceReferenceAction.ENROLLED, actor=Author(kind="clinician", ref=ctx.doctor_ref),
            at=now, to_status=VoiceReferenceStatus.ACTIVE, model_name=model_name, embedding_dim=len(vector), consent_acknowledged=True,
        )
        profile = DoctorVoiceProfile(
            tenant_id=ctx.tenant_id, doctor_ref=ctx.doctor_ref, status=VoiceReferenceStatus.ACTIVE,
            embedding=vector, model_name=model_name, events=[event], created_at=now, updated_at=now,
        )

        try:
            await self._repository.add(profile)
        except WorkflowError as exc:
            if exc.code is not ErrorCode.INVALID_INPUT:
                raise

            # lost a race with the same doctor enrolling at the same moment: look again for this very request
            latest = await self._repository.get(ctx.tenant_id, ctx.doctor_ref)
            replay = None if latest is None else self._replayed(latest, event_id, VoiceReferenceAction.ENROLLED)

            if replay is not None:
                return replay

            raise

        return profile

    async def re_enroll(
        self, ctx: ReviewerContext, request: EnrollVoiceReferenceRequest, pcm_s16le: bytes, *,
        sample_rate_hz: int = ENROLLMENT_SAMPLE_RATE_HZ, idempotency_key: str,
    ) -> DoctorVoiceProfile:
        """Replace whatever embedding is (or isn't) held with a fresh one, active either way afterwards. Works from
        both 'active' (refreshing it) and 'revoked' (bringing a lapsed profile back) -- never from no profile at all."""

        self._authorize(ctx)

        if request.consent_acknowledged is not True:
            raise WorkflowError(ErrorCode.INVALID_INPUT, "You must acknowledge recording a voice-only sample before re-enrolling.")

        key = self._check_key(idempotency_key)
        current = await self._repository.get(ctx.tenant_id, ctx.doctor_ref)

        if current is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND + " Enroll first.")

        event_id = reference_event_id(ctx.tenant_id, ctx.doctor_ref, key)
        replay = self._replayed(current, event_id, VoiceReferenceAction.REENROLLED)

        if replay is not None:
            return replay

        if VoiceReferenceAction.REENROLLED not in ALLOWED_ACTIONS[current.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "This voice reference profile cannot be re-enrolled right now.")

        vector, model_name = await self._embed(pcm_s16le, sample_rate_hz)
        now = self._clock(current)
        event = VoiceReferenceEvent(
            event_id=event_id, action=VoiceReferenceAction.REENROLLED, actor=Author(kind="clinician", ref=ctx.doctor_ref),
            at=now, from_status=current.status, to_status=VoiceReferenceStatus.ACTIVE,
            model_name=model_name, embedding_dim=len(vector), consent_acknowledged=True,
        )
        updated = self._evolve(
            current, status=VoiceReferenceStatus.ACTIVE, embedding=vector, model_name=model_name,
            events=[*current.events, event], updated_at=now,
        )

        return await self._store(ctx, current, updated, event_id, VoiceReferenceAction.REENROLLED)

    async def revoke(self, ctx: ReviewerContext, request: RevokeVoiceReferenceRequest, *, idempotency_key: str) -> DoctorVoiceProfile:
        """Clear the embedding; matching stops until the doctor re-enrolls. The history (including that this
        happened, when, and why) is kept, unlike ``delete``."""

        self._authorize(ctx)

        key = self._check_key(idempotency_key)
        current = await self._repository.get(ctx.tenant_id, ctx.doctor_ref)

        if current is None:
            raise WorkflowError(ErrorCode.NOT_FOUND, _NOT_FOUND)

        event_id = reference_event_id(ctx.tenant_id, ctx.doctor_ref, key)
        replay = self._replayed(current, event_id, VoiceReferenceAction.REVOKED)

        if replay is not None:
            return replay

        if VoiceReferenceAction.REVOKED not in ALLOWED_ACTIONS[current.status]:
            raise WorkflowError(ErrorCode.INVALID_TRANSITION, "This voice reference profile is already revoked.")

        now = self._clock(current)
        event = VoiceReferenceEvent(
            event_id=event_id, action=VoiceReferenceAction.REVOKED, actor=Author(kind="clinician", ref=ctx.doctor_ref),
            at=now, from_status=current.status, to_status=VoiceReferenceStatus.REVOKED, reason=request.reason,
        )
        updated = self._evolve(
            current, status=VoiceReferenceStatus.REVOKED, embedding=None, model_name=None, events=[*current.events, event], updated_at=now,
        )

        return await self._store(ctx, current, updated, event_id, VoiceReferenceAction.REVOKED)

    async def delete(self, ctx: ReviewerContext) -> bool:
        """Permanently erase the stored profile -- the doctor's right to have their voice data deleted outright, not
        merely revoked. Returns whether a profile existed to delete. Naturally idempotent (deleting twice is a no-op
        the second time), so this needs no Idempotency-Key."""

        self._authorize(ctx)

        return await self._repository.purge(ctx.tenant_id, ctx.doctor_ref)
