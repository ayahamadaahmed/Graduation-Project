"""ParticipantDirectory: which participant a track belongs to, decided only from MedMind's grant (design sections 5 and 7).

It never guesses. An identity with no grant, a grant for another appointment, an expired or revoked grant, or a second live track for the same
grant is an ``UnresolvedSource``, and nothing here or downstream turns it into a person: not by role, not by elimination ("the other one must be
the patient"), not by voice.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable, Dict, Optional, Tuple

from .contracts import JoinGrant, ResolvedOwner, SourceRef, TrackOwnership, UnresolvedSource

GrantLookup = Callable[[str], Optional[JoinGrant]]


@dataclass
class _Track:
    participant_seq: int
    track_seq: int
    grant_id: str
    published_ms: int
    unpublished_ms: Optional[int] = None


class InMemoryParticipantDirectory:
    """One directory per clinical session. ``session_start`` maps the session timeline (ms) to wall-clock time for grant expiry."""

    def __init__(self, appointment_ref: str, session_start: datetime, lookup: GrantLookup) -> None:
        if session_start.tzinfo is None:
            raise ValueError("session_start must be timezone-aware")
        self._appointment_ref = appointment_ref
        self._start = session_start
        self._lookup = lookup
        self._lock = threading.Lock()
        self._participants: Dict[str, int] = {}          # grant_id -> participant_seq (stable across reconnects)
        self._tracks: Dict[Tuple[str, str, str], _Track] = {}  # (channel, identity, track_ref) -> track
        self._next_track: Dict[int, int] = {}
        self._revoked: Dict[str, int] = {}               # grant_id -> revoked at (session ms)
        self._second: set[Tuple[str, str, str]] = set()  # tracks that opened while another track of the same grant was live

    # --- events from the audio source ---
    def track_published(self, source: SourceRef, at_ms: int) -> None:
        key = (source.channel, source.external_identity, source.track_ref)
        with self._lock:
            if key in self._tracks or key in self._second:
                return
            grant_id = source.external_identity
            grant = self._lookup(grant_id) if grant_id else None
            if grant is None or grant.grant_id != grant_id or grant.appointment_ref != self._appointment_ref:
                return                      # no participant row for an identity MedMind did not grant; resolve() answers unresolved
            live =[t for t in self._tracks.values() if t.grant_id == grant_id and t.unpublished_ms is None]
            if live:
                self._second.add(key)       # a second device: never captured as the person
                return
            seq = self._participants.setdefault(grant_id, len(self._participants) + 1)
            track_seq = self._next_track.get(seq, 0) + 1
            self._next_track[seq] = track_seq
            self._tracks[key] = _Track(seq, track_seq, grant_id, at_ms)

    def track_unpublished(self, source: SourceRef, at_ms: int) -> None:
        key = (source.channel, source.external_identity, source.track_ref)
        with self._lock:
            track = self._tracks.get(key)
            if track is not None and track.unpublished_ms is None:
                track.unpublished_ms = at_ms

    def revoke(self, grant_id: str, at_ms: int) -> None:
        """MedMind revoked this grant (for example the appointment was cancelled). Audio from ``at_ms`` on is unresolved."""
        with self._lock:
            self._revoked[grant_id] = min(at_ms, self._revoked.get(grant_id, at_ms))

    # --- the one question ---
    def resolve(self, source: SourceRef, at_ms: int) -> TrackOwnership:
        key = (source.channel, source.external_identity, source.track_ref)
        with self._lock:
            if not source.external_identity:
                return UnresolvedSource(source, "no_grant")
            if key in self._second:
                return UnresolvedSource(source, "second_device")
            revoked_at = self._revoked.get(source.external_identity)
            if revoked_at is not None and at_ms >= revoked_at:
                return UnresolvedSource(source, "grant_revoked")     # checked first: MedMind no longer returns a revoked grant at all
            grant = self._lookup(source.external_identity)
            if grant is None:
                return UnresolvedSource(source, "no_grant")
            if grant.grant_id != source.external_identity or grant.appointment_ref != self._appointment_ref:
                return UnresolvedSource(source, "unknown_identity")
            if self._start + timedelta(milliseconds=at_ms) >= grant.expires_at:
                return UnresolvedSource(source, "grant_expired")
            track = self._tracks.get(key)
            if track is None or at_ms < track.published_ms or (track.unpublished_ms is not None and at_ms >= track.unpublished_ms):
                return UnresolvedSource(source, "unknown_identity")
            return ResolvedOwner(track.participant_seq, track.track_seq, grant.role, grant.medmind_ref)
