"""One consultation's Clinical Notes agent.

It composes the tested engine (consent gate -> LiveKit intake -> speech-to-text bridge -> utterance assembler -> commit pipeline) around PORTS the Backend
supplies (consent state, grants, transcript sink). It never decides consent, identity or access: MedMind's database does, and this agent only reads that.

* It joins the room as a visible AI participant (``MedMind Clinical Notes AI``), subscribe-only. Joining authorizes nothing.
* It subscribes to audio, buffers it, hands it to speech-to-text and commits a line ONLY while the consent gate says both parties consent (the gate's
  watermark, guard and epoch rules are the tested engine's, unchanged).
* Committed lines wait in an in-memory outbox and are written to SQL by a worker thread, AFTER the gate's lock (no SQL I/O is ever done inside the gate).
* Disconnects, a failing speech-to-text and a failing database mark the transcript ``potentially_incomplete``; they never invent text and never keep
  capturing without consent.
"""
from __future__ import annotations

import asyncio
import secrets
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from medscribe_livekit.engine.consent_gate import InMemoryConsentGate, StopNotice
from medscribe_livekit.engine.contracts import ResolvedOwner
from medscribe_livekit.engine.directory import InMemoryParticipantDirectory
from medscribe_livekit.engine.intake import LiveKitIntake
from medscribe_livekit.engine.live_wiring import LivePipeline
from medscribe_livekit.engine.pipeline import CommitPipeline
from medscribe_livekit.engine.room_control import RoomControl
from medscribe_livekit.engine.room_tokens import INTAKE_PREFIX, LiveKitTokenIssuer
from medscribe_livekit.engine.safe_log import get_logger, log_event
from medscribe_livekit.engine.store import InMemoryClinicalStore
from medscribe_livekit.engine.stt_bridge import SpeechToTextBridge
from medscribe_livekit.engine.utterances import UtteranceAssembler
from medscribe_livekit.engine.voice_evidence import VoiceFeatureTap
from medscribe_livekit.runtime.attribution_modes import engine_for
from medscribe_livekit.runtime.caching import CachedConsentSource, GrantCache
from medscribe_livekit.runtime.clock import OriginClock
from medscribe_livekit.runtime.ports import CompletenessReport, SessionBinding, TranscriptLine, TranscriptSink
from medscribe_livekit.runtime.tokens import notes_agent_token

_log = get_logger("medscribe_livekit.runtime.agent")
PERSIST_INTERVAL_S = 0.5


class AgentRefused(RuntimeError):
    """A short code only."""


class ConsultationAgent:
    def __init__(self, binding: SessionBinding, *, consent_load: Callable[[str], Any], grants_all: Callable[[], Dict[str, Any]],
                 grant_one: Callable[[str], Any], sink: TranscriptSink, stt_port: Any, control: RoomControl, issuer: LiveKitTokenIssuer, ws_url: str,
                 attribution_mode: str = "track_owner", allow_external_stt: bool = False, poll_interval_s: float = 0.2,
                 bridge_options: Optional[Dict[str, Any]] = None,
                 wall_clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.binding, self._sink, self._ws_url = binding, sink, ws_url
        self._control, self._issuer, self._wall = control, issuer, wall_clock
        self._poll_s = poll_interval_s
        self.clock = OriginClock(binding.timeline_origin, wall=wall_clock)
        self._consent = CachedConsentSource(consent_load, binding.session_ref)
        self._grants = GrantCache(grants_all, grant_one)
        self.gate = InMemoryConsentGate(binding.session_ref, self._consent)
        self.directory = InMemoryParticipantDirectory(binding.appointment_ref, binding.timeline_origin, self._grants)
        self.intake = LiveKitIntake(room_name=binding.room, identity=INTAKE_PREFIX + secrets.token_hex(8), session_ref=binding.session_ref,
                                    directory=self.directory, gate=self.gate, grant_lookup=self._grants, control=control, clock=self.clock,
                                    wall_clock=wall_clock)
        self.store = InMemoryClinicalStore()
        self.store.open_session(binding.tenant_id, binding.session_ref, binding.patient_ref, binding.appointment_ref)
        self.pipeline = CommitPipeline(binding.tenant_id, binding.session_ref, binding.patient_ref, self.gate, engine_for(attribution_mode), self.store)
        self.bridge = SpeechToTextBridge(port=stt_port, gate=self.gate, session_ref=binding.session_ref, sink=lambda batch: None,
                                         allow_external=allow_external_stt, **(bridge_options or {}))
        self.tap = VoiceFeatureTap(gate=self.gate, session_ref=binding.session_ref)
        self.assembler = UtteranceAssembler(session_ref=binding.session_ref, gate=self.gate, directory=self.directory, pipeline=self.pipeline,
                                            now_ms=self.clock.now_ms)
        self.assembler.attach(self.bridge)
        self.live = LivePipeline(gate=self.gate, session_ref=binding.session_ref, bridge=self.bridge, tap=self.tap, assembler=self.assembler,
                                 pipeline=self.pipeline, clock_ms=self.clock.now_ms, intake=self.intake)
        self._seen: Set[Tuple[int, int]] = set()
        self._stops: List[Tuple[str, int]] = []
        self.gate.on_stop(self._on_stop)
        self._persisted: Set[int] = set()
        self._persist_failures = 0
        self._lock = threading.Lock()
        self._persist_stop = threading.Event()
        self._persist_thread: Optional[threading.Thread] = None
        self._started = False
        self._closed = False

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._consent.start)       # first reads happen off the event loop; a failure here ends the start
        await loop.run_in_executor(None, self._grants.start)
        token = notes_agent_token(self._issuer, self.binding.room, self.intake.identity)
        await self.intake.connect(self._ws_url, token)
        await self.live.start(poll_interval_s=self._poll_s, before_poll=self._register_sources)
        self._persist_thread = threading.Thread(target=self._persist_loop, name="medmind-transcript-persist", daemon=True)
        self._persist_thread.start()
        log_event(_log, "agent_started")

    async def stop(self, finish_timeout_s: float = 20.0) -> CompletenessReport:
        """Normal end: finish what was heard while consent held, persist it, close everything. Safe to call twice."""
        if self._closed:
            return self.report()
        self._closed = True
        try:
            if self._started:
                try:
                    await self.live.finish(finish_timeout_s)
                except Exception:  # noqa: BLE001
                    self.live.recorder.note("finish_error", None)
        finally:
            if self._started:
                await self.live.close()
                await self.intake.close()
            self._persist_stop.set()
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, self._shutdown_threads)
        report = self.report()
        try:
            await loop.run_in_executor(None, self._sink.completeness, self.binding, report)
        except Exception:  # noqa: BLE001
            log_event(_log, "completeness_not_stored", code="sink_error")
        log_event(_log, "agent_stopped", incomplete=report.potentially_incomplete)
        return report

    def _shutdown_threads(self) -> None:
        if self._persist_thread is not None:
            self._persist_thread.join(timeout=10.0)
        self._flush_to_sink()                                        # the last lines, after the worker ended
        self._consent.stop()
        self._grants.stop()

    # ------------------------------------------------------------------ events from MedMind
    def notify_withdrawal(self, at_ms: Optional[int] = None, reason: str = "withdrawn") -> None:
        """The Backend recorded a withdrawal: stop capturing now (the cached database poll would find it within ~100 ms anyway)."""
        self.gate.withdraw(self.clock.now_ms() if at_ms is None else at_ms, reason)

    def notify_grant_revoked(self, grant_id: str) -> None:
        self._grants.refresh()
        self.intake.on_grant_revoked(grant_id, None)

    # ------------------------------------------------------------------ inside the loop
    def _register_sources(self) -> None:
        """The store needs a participant and a track row before a line of that track can commit (the engine's session setup)."""
        now = self.clock.now_ms()
        for src in self.intake.sources():
            o = self.directory.resolve(src, now)
            if not isinstance(o, ResolvedOwner) or (o.participant_seq, o.track_seq) in self._seen:
                continue
            try:
                if not any(p == o.participant_seq for p, _ in self._seen):
                    self.store.add_participant(self.binding.tenant_id, self.binding.session_ref, o.participant_seq, o.role, self.binding.patient_ref)
                self.store.add_track(self.binding.tenant_id, self.binding.session_ref, o.participant_seq, o.track_seq, self.binding.patient_ref, now)
                self._seen.add((o.participant_seq, o.track_seq))
            except Exception:  # noqa: BLE001
                self.live.recorder.note("track_registration_failed", None)

    def _on_stop(self, notice: StopNotice) -> None:
        with self._lock:
            self._stops.append((notice.reason if isinstance(notice.reason, str) else "stopped", notice.cut_ms))

    # ------------------------------------------------------------------ persistence (outside every lock of the engine)
    def _persist_loop(self) -> None:
        while not self._persist_stop.wait(PERSIST_INTERVAL_S):
            self._flush_to_sink()

    def _new_lines(self) -> List[TranscriptLine]:
        lines: List[TranscriptLine] = []
        t, s = self.binding.tenant_id, self.binding.session_ref
        for (tid, sid, seq), u in sorted(list(self.store.utterances.items()), key=lambda kv: kv[0][2]):
            if tid != t or sid != s or seq in self._persisted:
                continue
            history = self.store.attribution_history(t, s, seq)
            first = history[0] if history else None
            lines.append(TranscriptLine(seq, u.start_ms, u.end_ms, u.epoch, self.store.current_text(t, s, seq),
                                        first.status if first else "unknown", first.role if first else None, first.method if first else None,
                                        first.reason if first else None, tuple(first.evidence_codes) if first else ()))
        return lines

    def _flush_to_sink(self) -> None:
        lines = self._new_lines()
        if not lines:
            return
        try:
            self._sink.append(self.binding, lines)
        except Exception:  # noqa: BLE001 - kept in memory and retried next round; the report says it happened
            self._persist_failures += 1
            self.live.recorder.note("transcript_store_failed", None)
            return
        with self._lock:
            self._persisted.update(l.utterance_seq for l in lines)

    # ------------------------------------------------------------------ what the host reads (codes and counts only)
    def report(self) -> CompletenessReport:
        c = self.live.completeness()
        reasons = tuple(code for code, _ in c.reasons)
        with self._lock:
            stops = tuple(self._stops)
            unsent = len(self.store.utterances) - len(self._persisted)
        if unsent:
            reasons = reasons + ("transcript_not_stored",)
        return CompletenessReport(bool(reasons), reasons, len(c.epochs), stops)

    def health(self) -> dict:
        h = self.live.health()
        h.update({"consent_state": self.gate.snapshot(self.binding.session_ref).state, "lines": len(self.store.utterances),
                  "persisted": len(self._persisted), "persist_failures": self._persist_failures,
                  "participants_in_room": len(self.intake.room.remote_participants)})
        return h
