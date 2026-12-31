"""LiveKitIntake: the Clinical Notes side of a real LiveKit room (design sections 4, 5 and 7) -- the LiveKit adapter of AudioSourcePort.

It joins the room as a visible, subscribe-only participant and:

* maps every audio track to a MedMind participant ONLY through ParticipantDirectory (the track's room identity is a grant id; MedMind
  confirms it). An unresolved track is never subscribed: its audio never reaches this process;
* subscribes to audio ONLY while the ConsentGate is capturing, and unsubscribes at once when it stops (consent withdrawn or unavailable,
  doctor stop). Joining the room needs no consent; capture does;
* re-checks every participant's grant on every tick and removes anyone MedMind no longer confirms (revoked grant, ended MedMind session,
  an identity that never had a grant). A token's expiry does not disconnect anyone, so this guard is what ends access;
* keeps audio only in bounded per-track memory buffers, stamped on one session clock; nothing is written to disk. At a stop the buffers are
  overwritten and released. M3 does not transcribe anything: speech-to-text comes in M4.

Subscription state: ``RemoteTrackPublication.subscribed`` only turns True or False when the server's track_subscribed /
track_unsubscribed event arrives; ``set_subscribed`` merely sends a request. So the intake never decides from that flag. It keeps, per
publication, what it last REQUESTED (and what the server has CONFIRMED), requests only on a change of the wanted state, and counts a
request exactly once. ``counts.subscriptions`` / ``counts.unsubscriptions`` are the number of such requests; a request still unconfirmed
after ``retry_after_s`` is re-sent and counted separately as a retry.

Timeline note: the Python SDK does not expose the server's receive time of each frame, so frames are stamped with this process's monotonic
session clock when they arrive (an integration gap to close before real use).
"""

from __future__ import annotations

import asyncio
import collections
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Deque, Dict, List, Optional, Protocol, Tuple

from livekit import rtc

from .consent_gate import InMemoryConsentGate, StopNotice
from .contracts import JoinGrant, ResolvedOwner, SourceRef
from .directory import InMemoryParticipantDirectory
from .room_control import RoomControl

SAMPLE_RATE = 16_000            # what the speech-to-text side will want (M4)
MAX_BUFFER_MS = 30_000          # per track, provisional (design: bounded buffers, 30 s)


class SessionClock:
    def __init__(self) -> None:
        self._t0 = time.monotonic()

    def now_ms(self) -> int:
        return int((time.monotonic() - self._t0) * 1000)


class TrackBuffer:
    """Bounded PCM buffer for one track (16 kHz mono 16-bit). Memory only."""

    def __init__(self, max_ms: int = MAX_BUFFER_MS) -> None:
        self._max_bytes = SAMPLE_RATE * 2 * max_ms // 1000
        self._chunks: Deque[Tuple[int, bytearray]] = collections.deque()
        self._bytes = 0
        self.peak_bytes = 0

    def append(self, t_ms: int, pcm: bytes) -> None:
        chunk = bytearray(pcm)
        self._chunks.append((t_ms, chunk))
        self._bytes += len(chunk)
        while self._bytes > self._max_bytes and self._chunks:
            _, old = self._chunks.popleft()
            self._bytes -= len(old)
            old[:] = b"\x00" * len(old)
        self.peak_bytes = max(self.peak_bytes, self._bytes)

    def purge(self) -> int:
        n = len(self._chunks)
        for _, chunk in self._chunks:
            chunk[:] = b"\x00" * len(chunk)
        self._chunks.clear()
        self._bytes = 0
        return n

    @property
    def size_bytes(self) -> int:
        return self._bytes

    def pcm(self) -> bytes:
        """A copy of the buffered audio (used by the tests to check WHOSE audio it is; M4 hands it to speech-to-text instead)."""
        return b"".join(bytes(c) for _, c in self._chunks)


@dataclass
class _SubscriptionState:
    """What the intake asked LiveKit for, per publication, independent of the SDK's lagging ``subscribed`` flag."""

    requested: bool = False        # the last value sent with set_subscribed
    requested_at: float = 0.0      # monotonic time of that request (or of its last retry)
    confirmed: bool = False        # the server's answer: track_subscribed -> True, track_unsubscribed -> False


class FrameSink(Protocol):
    """WP5: where consented frames go. ``on_frame`` runs on the LiveKit event loop for every frame the intake accepted; it must never block and
    never raise into the loop (the intake also guards it). ``on_track_end`` runs once when a track's consumer ends: the track ended, was
    unsubscribed, or consent stopped (in which case the sink has already been told by the gate)."""

    def on_frame(self, src: SourceRef, t_ms: int, pcm: bytes) -> None: ...

    def on_track_end(self, src: SourceRef) -> None: ...


@dataclass
class IntakeCounts:
    frames_accepted: int = 0
    frames_dropped: int = 0
    frames_forwarded: int = 0      # WP5: handed to the frame sink
    forward_errors: int = 0        # WP5: the frame sink raised (contained; the frame is not retried)
    subscriptions: int = 0         # subscribe requests issued (one per change of the wanted state, never repeated)
    unsubscriptions: int = 0       # unsubscribe requests issued (same rule)
    subscription_retries: int = 0  # requests re-sent because the server had not confirmed within retry_after_s
    confirmed_subscriptions: int = 0
    removals: int = 0
    purged_chunks: int = 0
    events: List[dict] = field(default_factory=list)      # codes and opaque ids only


class LiveKitIntake:
    def __init__(self, *, room_name: str, identity: str, session_ref: str, directory: InMemoryParticipantDirectory, gate: InMemoryConsentGate,
                 grant_lookup: Callable[[str], Optional[JoinGrant]], control: RoomControl, clock: SessionClock,
                 wall_clock: Callable[[], datetime], retry_after_s: float = 5.0,
                 monotonic: Callable[[], float] = time.monotonic, room: Optional[rtc.Room] = None,
                 frame_sink: Optional[FrameSink] = None, buffer_audio: bool = True) -> None:
        self.room_name, self.identity, self.session_ref = room_name, identity, session_ref
        self.directory, self.gate, self.grant_lookup, self.control, self.clock = directory, gate, grant_lookup, control, clock
        self.wall_clock = wall_clock
        self.retry_after_s, self._monotonic = retry_after_s, monotonic
        self.room = room if room is not None else rtc.Room()
        self.buffers: Dict[SourceRef, TrackBuffer] = {}
        self.frame_sink = frame_sink        # WP5: None keeps the M3 behaviour exactly
        self.buffer_audio = buffer_audio    # WP5: False when a sink takes the audio: no second 30 s copy is kept here
        self.counts = IntakeCounts()
        self._pubs: Dict[str, Tuple[rtc.RemoteTrackPublication, rtc.RemoteParticipant, SourceRef]] = {}
        self._subs: Dict[str, _SubscriptionState] = {}
        self._consumers: Dict[str, asyncio.Task] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        gate.on_stop(self._on_stop)

    def sources(self) -> List[SourceRef]:
        """Every audio publication the room has shown this intake (subscribed or not): identities and track references only."""
        return [entry[2] for entry in self._pubs.values()]

    # ------------------------------------------------------------------ lifecycle
    async def connect(self, ws_url: str, token: str) -> None:
        self._loop = asyncio.get_running_loop()
        r = self.room
        r.on("participant_connected", self._participant_connected)
        r.on("track_published", self._track_published)
        r.on("track_unpublished", self._track_unpublished)
        r.on("participant_disconnected", self._participant_disconnected)
        r.on("track_subscribed", self._track_subscribed)
        r.on("track_unsubscribed", self._track_unsubscribed)
        await r.connect(ws_url, token, rtc.RoomOptions(auto_subscribe=False))
        for p in list(r.remote_participants.values()):
            for pub in list(p.track_publications.values()):
                self._track_published(pub, p)

    async def close(self) -> None:
        for task in list(self._consumers.values()):
            task.cancel()
        for task in list(self._consumers.values()):
            try:
                await task
            except BaseException:
                pass
        self._consumers.clear()
        self._purge_all()
        await self.room.disconnect()

    # ------------------------------------------------------------------ the tick: consent, guard, subscriptions
    async def tick(self) -> None:
        now = self.clock.now_ms()
        self.gate.poll(now)
        await self.enforce()
        self._sync_subscriptions(now)

    def _confirmed(self, identity: str) -> bool:
        grant = self.grant_lookup(identity)
        return grant is not None and grant.expires_at > self.wall_clock()

    async def enforce(self) -> None:
        """Remove every participant whose grant MedMind no longer confirms -- unknown, revoked, ended MedMind session, or past the grant's
        end. This, not the token's expiry, is what ends a connected participant's access."""
        for p in list(self.room.remote_participants.values()):
            if p.identity == self.identity:
                continue
            if not self._confirmed(p.identity):
                if await self.control.remove_participant(self.room_name, p.identity):
                    self.counts.removals += 1
                    self.counts.events.append({"event": "participant_removed", "code": "grant_not_confirmed"})

    def on_grant_revoked(self, grant_id: str, at_ms: Optional[int]) -> None:
        """Listener for ConsultationAccessService.on_revoke: unresolve the grant from that moment and remove the participant now."""
        self.directory.revoke(grant_id, at_ms if at_ms is not None else self.clock.now_ms())
        if self._loop is not None:
            self._loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._remove(grant_id)))

    async def _remove(self, identity: str) -> None:
        if await self.control.remove_participant(self.room_name, identity):
            self.counts.removals += 1
            self.counts.events.append({"event": "participant_removed", "code": "grant_revoked"})

    def _wanted(self, src: SourceRef, now: int) -> bool:
        return self.gate.snapshot(self.session_ref).state == "capturing" and isinstance(self.directory.resolve(src, now), ResolvedOwner)

    def _request(self, sid: str, want: bool) -> None:
        """Idempotent: sends set_subscribed only when the wanted state differs from what was last requested; counts it once."""
        entry, state = self._pubs.get(sid), self._subs.get(sid)
        if entry is None or state is None or state.requested == want:
            return
        entry[0].set_subscribed(want)
        state.requested, state.requested_at = want, self._monotonic()
        if want:
            self.counts.subscriptions += 1
        else:
            self.counts.unsubscriptions += 1

    def _sync_subscriptions(self, now: int) -> None:
        for sid, (pub, _, src) in list(self._pubs.items()):
            self._request(sid, self._wanted(src, now))
            state = self._subs[sid]
            if state.requested != state.confirmed and self._monotonic() - state.requested_at >= self.retry_after_s:
                pub.set_subscribed(state.requested)          # unanswered for too long: ask again (not a new subscription)
                state.requested_at = self._monotonic()
                self.counts.subscription_retries += 1

    # ------------------------------------------------------------------ room events
    def _participant_connected(self, p: rtc.RemoteParticipant) -> None:
        if not self._confirmed(p.identity):
            self.counts.events.append({"event": "unconfirmed_participant", "code": "alarm"})
            asyncio.ensure_future(self.enforce())

    def _track_published(self, pub: rtc.RemoteTrackPublication, p: rtc.RemoteParticipant) -> None:
        if pub.kind != rtc.TrackKind.KIND_AUDIO or pub.sid in self._pubs:
            return
        src = SourceRef("livekit", p.identity, pub.sid)
        self.directory.track_published(src, self.clock.now_ms())
        self._pubs[pub.sid] = (pub, p, src)
        self._subs[pub.sid] = _SubscriptionState(confirmed=bool(pub.subscribed))
        self._sync_subscriptions(self.clock.now_ms())

    def _forget(self, sid: str) -> None:
        """The publication is gone (unpublished, or its participant left): drop its state and stop its consumer."""
        entry = self._pubs.pop(sid, None)
        self._subs.pop(sid, None)
        self._cancel_consumer(sid)
        if entry is not None:
            self.directory.track_unpublished(entry[2], self.clock.now_ms())

    def _track_unpublished(self, pub: rtc.RemoteTrackPublication, p: rtc.RemoteParticipant) -> None:
        self._forget(pub.sid)

    def _participant_disconnected(self, p: rtc.RemoteParticipant) -> None:
        for sid, (_, owner, _) in list(self._pubs.items()):
            if owner.identity == p.identity:
                self._forget(sid)

    def _track_subscribed(self, track: rtc.Track, pub: rtc.RemoteTrackPublication, p: rtc.RemoteParticipant) -> None:
        entry, state = self._pubs.get(pub.sid), self._subs.get(pub.sid)
        if entry is None or state is None or track.kind != rtc.TrackKind.KIND_AUDIO:
            return
        state.confirmed = True
        self.counts.confirmed_subscriptions += 1
        if not state.requested or not self._wanted(entry[2], self.clock.now_ms()):
            # a late answer to a request already withdrawn (consent stopped meanwhile): no consumer. The unsubscribe request is
            # already on its way; if it is not, ask for it now.
            self._request(pub.sid, False)
            return
        self._cancel_consumer(pub.sid)                         # never two consumers for one track
        self._consumers[pub.sid] = asyncio.ensure_future(self._consume(track, entry[2]))

    def _track_unsubscribed(self, track: rtc.Track, pub: rtc.RemoteTrackPublication, p: rtc.RemoteParticipant) -> None:
        state = self._subs.get(pub.sid)
        if state is not None:
            state.confirmed = False
        self._cancel_consumer(pub.sid)

    def _cancel_consumer(self, sid: str) -> None:
        task = self._consumers.pop(sid, None)
        if task is None:
            return
        try:
            same_thread = asyncio.get_running_loop() is self._loop
        except RuntimeError:
            same_thread = False
        if same_thread or self._loop is None:
            task.cancel()
        else:                                                   # a stop raised from another thread (the gate's caller)
            self._loop.call_soon_threadsafe(task.cancel)

    async def _consume(self, track: rtc.Track, src: SourceRef) -> None:
        stream = rtc.AudioStream(track, sample_rate=SAMPLE_RATE, num_channels=1)
        try:
            async for ev in stream:
                t = self.clock.now_ms()
                if self.gate.accepts_frame(t) and isinstance(self.directory.resolve(src, t), ResolvedOwner):
                    pcm = bytearray(ev.frame.data)               # a bytearray so the frame can be overwritten once it has been handed on
                    if self.buffer_audio:
                        self.buffers.setdefault(src, TrackBuffer()).append(t, pcm)
                    self.counts.frames_accepted += 1
                    sink = self.frame_sink
                    if sink is not None:
                        try:
                            sink.on_frame(src, t, pcm)
                            self.counts.frames_forwarded += 1
                        except Exception:  # noqa: BLE001 - a sink fault never reaches the LiveKit loop; the frame is simply not forwarded
                            self.counts.forward_errors += 1
                    pcm[:] = b"\x00" * len(pcm)                  # every consumer copies what it keeps: nothing holds this buffer
                else:
                    self.counts.frames_dropped += 1
        finally:
            sink = self.frame_sink
            if sink is not None:
                try:
                    sink.on_track_end(src)
                except Exception:  # noqa: BLE001
                    self.counts.forward_errors += 1
            await stream.aclose()

    # ------------------------------------------------------------------ stop (called by the gate, under its lock)
    def _on_stop(self, notice: StopNotice) -> int:
        """Unsubscribe EVERY track requested or confirmed -- including a subscription still pending at the server -- stop every consumer
        at once (not when the server confirms), then purge."""
        for sid in list(self._pubs):
            self._request(sid, False)                            # idempotent; a pending subscribe is withdrawn too
            self._cancel_consumer(sid)
        n = self._purge_all()
        self.counts.events.append({"event": "intake_stopped", "reason": notice.reason, "dropped": n})
        return n

    def _purge_all(self) -> int:
        n = sum(b.purge() for b in self.buffers.values())
        self.counts.purged_chunks += n
        return n
