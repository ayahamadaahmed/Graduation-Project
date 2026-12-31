"""Storage interface for voice sessions (the SQL store over ``voice.session`` and ``voice.event``).

It follows the outreach store in everything that matters:

* sessions are looked up by ``(tenant_id, session_id)``, so one tenant never reads another tenant's session;
* ``replace`` is a compare-and-set on the session's revision (its number of events): a stale revision raises
  ``WorkflowError(VERSION_CONFLICT)`` and changes nothing;
* history is only appended: a replacement is the stored session plus exactly one new event, with the fields that cannot change untouched, and
  with the transcript changing only the way that one event allows. ``check_replacement`` states that rule once, for every store.
"""

from __future__ import annotations

from typing import List, Protocol

from medscribe.domain.enums import ErrorCode
from medscribe.domain.errors import WorkflowError
from medscribe.domain.voice import VoiceAction, VoiceSegment, VoiceSession, VoiceStatus

MAX_LIST = 200

_IMMUTABLE = ("session_id", "tenant_id", "patient_ref", "doctor_ref", "encounter_ref", "language", "dialect_hint", "created_at")
_SEGMENT_FIXED = ("seq", "original_text", "speaker_label", "start_ms", "end_ms", "language", "asr_confidence", "provenance", "voice_evidence")


def _changed(old: List[VoiceSegment], new: List[VoiceSegment]) -> List[int]:
    return [i for i, (a, b) in enumerate(zip(old, new)) if a != b]


_ROLE_FIELDS = ("role_override", "role_override_by_ref", "role_override_at")


def _fixed_parts_kept(old: VoiceSegment, new: VoiceSegment, *, language_may_change: bool = False) -> bool:
    return all(getattr(old, name) == getattr(new, name) for name in _SEGMENT_FIXED if not (language_may_change and name == "language"))


def _reference_match_ok(action: VoiceAction, stored: VoiceSession, new: VoiceSession) -> bool:
    """reference_match is set at most once (None -> a value, never the reverse and never changed once set), and
    only as a side effect of the speech-to-text side adding segments -- never by anything the doctor does."""

    if stored.reference_match is not None:
        return new.reference_match == stored.reference_match

    return new.reference_match is None or action is VoiceAction.SEGMENTS_ADDED


def _transcript_change_ok(action: VoiceAction, stored: VoiceSession, new: VoiceSession) -> bool:
    old_segments, new_segments = stored.segments, new.segments

    if not _reference_match_ok(action, stored, new):
        return False

    if action is VoiceAction.SEGMENTS_ADDED:
        return len(new_segments) > len(old_segments) and new_segments[: len(old_segments)] == old_segments and new.speakers == stored.speakers

    if len(new_segments) != len(old_segments):
        return False

    changed = _changed(old_segments, new_segments)

    if action is VoiceAction.CORRECTED:
        return len(changed) == 1 and new.speakers == stored.speakers and _fixed_parts_kept(old_segments[changed[0]], new_segments[changed[0]], language_may_change=True)

    if action is VoiceAction.ACKNOWLEDGED:
        def acknowledged(old: VoiceSegment, new: VoiceSegment) -> bool:
            return (
                _fixed_parts_kept(old, new) and old.text == new.text and old.resolution is None
                and new.resolution is not None and new.resolution.value == "acknowledged"
            )

        return bool(changed) and new.speakers == stored.speakers and all(acknowledged(old_segments[i], new_segments[i]) for i in changed)

    if action is VoiceAction.SPEAKERS_CONFIRMED:
        # the doctor's choice of roles: of the voice labels, of single segments, or both. A segment may change ONLY in its own role fields (text, times,
        # confidence, provenance and resolution stay as they were), and something must have changed.
        def only_role_changed(old: VoiceSegment, new: VoiceSegment) -> bool:
            return old.model_copy(update={name: getattr(new, name) for name in _ROLE_FIELDS}) == new

        return (bool(changed) or new.speakers != stored.speakers) and all(only_role_changed(old_segments[i], new_segments[i]) for i in changed)

    if action is VoiceAction.REVIEWED and new.automatic:
        # the doctor's request for an AUTOMATIC draft: each segment gains its automatic resolution and nothing else changes (no text, no time, no
        # evidence, no doctor's decision)
        def only_resolution_added(old: VoiceSegment, new: VoiceSegment) -> bool:
            return old.model_copy(update={"auto_speaker": new.auto_speaker}) == new

        return new.speakers == stored.speakers and all(only_resolution_added(old_segments[i], new_segments[i]) for i in changed)

    return not changed and new.speakers == stored.speakers  # every other event leaves the transcript and the roles alone


def check_replacement(stored: VoiceSession, new: VoiceSession, *, expected_revision: int) -> None:
    """Raise ``INVALID_INPUT`` unless ``new`` is ``stored`` plus exactly one more event (the caller has already checked that ``stored``
    is at ``expected_revision``) and the transcript changed only the way that event allows."""

    ok = (
        new.revision == expected_revision + 1
        and new.events[:expected_revision] == stored.events
        and all(getattr(new, name) == getattr(stored, name) for name in _IMMUTABLE)
        and new.updated_at >= stored.updated_at
    )

    if ok:
        last = new.events[-1].action
        ok = _transcript_change_ok(last, stored, new) and (new.note_id != stored.note_id) == (last is VoiceAction.NOTE_CREATED)

    if not ok:
        raise WorkflowError(ErrorCode.INVALID_INPUT, "The new state does not extend the stored voice session.")


class VoiceRepository(Protocol):

    async def get(self, tenant_id: str, session_id: str) -> VoiceSession | None:
        ...

    async def add(self, session: VoiceSession) -> None:
        """Store a new session (with exactly one event, 'created') in ONE transaction. An id or event id that already exists raises
        ``INVALID_INPUT`` or ``VERSION_CONFLICT`` and changes nothing."""
        ...

    async def replace(self, session: VoiceSession, *, expected_revision: int) -> None:
        ...

    async def list_for_doctor(
        self, tenant_id: str, doctor_ref: str, *, status: VoiceStatus | None = None, limit: int = 100
    ) -> List[VoiceSession]:
        """The doctor's sessions, newest first, at most ``limit`` (1..MAX_LIST), optionally only one status."""
        ...
