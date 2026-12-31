"""ConsentGate: recording authorization with a consent watermark and a compare-and-set commit (design section 4, revision 2).

Rule: nothing reaches a transcript unless consent was already confirmed for the utterance's whole duration.

* W (watermark): the START time of the last consent check that returned active, minus G (and 1 ms, so W < T_cut strictly). Only moves forward, only on a successful check.
* T_cut = T_w - G for a withdrawal at T_w (the time MedMind committed the withdrawal row, on the session timeline).
* Epoch: +1 on every start, stop or re-consent. A commit names the epoch its utterance started in.
* ``try_commit`` runs the commit callable under the same lock that ``withdraw`` takes, so a commit and a withdrawal can never interleave.

Assumption to confirm in Phase 1: a consent check that STARTS after MedMind committed a withdrawal sees that withdrawal (one database, read
committed). That is what makes "check start minus G" a safe watermark.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, List, Optional, Protocol

from .contracts import ConsentSnapshot

GUARD_MS = 500            # G, provisional
STALE_MS = 5_000          # no successful check for this long: stopped (consent_unavailable), provisional


class ConsentUnavailable(Exception):
    """The consent source could not be read. Never a reason to keep capturing."""


@dataclass(frozen=True)
class ConsentCheck:
    active: bool                      # every required consent is active right now
    granted_at_ms: Optional[int]      # when the latest required consent was committed (T_c), on the session timeline
    withdrawn_at_ms: Optional[int]    # T_w of a withdrawal, if one is recorded


class ConsentSource(Protocol):
    def check(self, session_ref: str) -> ConsentCheck: ...


@dataclass(frozen=True)
class StopNotice:
    old_epoch: int
    new_epoch: int
    cut_ms: int
    reason: str


@dataclass(frozen=True)
class Gap:
    cut_ms: int
    resume_ms: Optional[int]
    reason: str


StopListener = Callable[[StopNotice], None]
TestHook = Callable[[str], None]


class InMemoryConsentGate:
    def __init__(self, session_ref: str, source: ConsentSource, guard_ms: int = GUARD_MS, stale_ms: int = STALE_MS) -> None:
        self._session = session_ref
        self._source = source
        self._g = guard_ms
        self._stale = stale_ms
        self._lock = threading.RLock()
        self._state = "not_authorized"
        self._epoch = 0
        self._w = -1                      # nothing is confirmed yet
        self._capture_from: Optional[int] = None
        self._cut: Optional[int] = None
        self._reason: Optional[str] = None
        self._last_ok_ms: Optional[int] = None
        self._listeners: List[StopListener] = []
        self._gaps: List[Gap] = []
        self._events: List[dict] = []     # counts and codes only, never text
        self.test_hook: Optional[TestHook] = None

    # --- reading ---
    def snapshot(self, session_ref: str) -> ConsentSnapshot:
        self._own(session_ref)
        with self._lock:
            return ConsentSnapshot(self._state, self._epoch, self._w, self._capture_from, self._cut, self._reason)  # type: ignore[arg-type]

    @property
    def gaps(self) -> List[Gap]:
        with self._lock:
            return list(self._gaps)

    @property
    def events(self) -> List[dict]:
        with self._lock:
            return [dict(e) for e in self._events]

    def on_stop(self, listener: StopListener) -> None:
        with self._lock:
            self._listeners.append(listener)

    def accepts_frame(self, server_time_ms: int) -> bool:
        """The intake asks this for every frame BEFORE buffering it. Judged by the frame's own server time, never by when it arrived."""
        with self._lock:
            return (
                self._state == "capturing"
                and self._capture_from is not None
                and server_time_ms >= self._capture_from
            )

    # --- driving ---
    def poll(self, now_ms: int) -> ConsentSnapshot:
        """One consent check, started at ``now_ms`` on the session timeline."""
        check_start = now_ms
        try:
            result = self._source.check(self._session)
        except ConsentUnavailable:
            with self._lock:
                # W does not move. After STALE_MS without a successful check: stopped, and everything not yet confirmed is cut.
                if self._state == "capturing" and self._last_ok_ms is not None and now_ms - self._last_ok_ms >= self._stale:
                    self._stop_locked(self._w + 1, "consent_unavailable")
            return self.snapshot(self._session)

        with self._lock:
            if self._state == "capturing":
                current = self._capture_from if self._capture_from is not None else 0
                if result.withdrawn_at_ms is not None and result.withdrawn_at_ms >= current:
                    self._stop_locked(result.withdrawn_at_ms - self._g, "withdrawn")
                elif not result.active:
                    self._stop_locked(self._w + 1, "consent_inactive")   # no withdrawal time: cut everything not yet confirmed
            if not result.active or result.withdrawn_at_ms is not None:
                return self.snapshot(self._session)
            if self._state != "capturing":
                granted = result.granted_at_ms
                if granted is None:
                    return self.snapshot(self._session)
                if self._cut is not None and granted <= self._cut + self._g:
                    return self.snapshot(self._session)   # not a NEW consent: capture after a stop needs a new consent row
                self._start_locked(granted)
            self._last_ok_ms = now_ms
            self._w = max(self._w, check_start - self._g - 1)   # strictly before any cut a later withdrawal can set
        return self.snapshot(self._session)

    def withdraw(self, withdrawn_at_ms: int, reason: str = "withdrawn") -> None:
        """A MedMind consent event (or the doctor's stop). Idempotent; a later stop never moves an earlier cut."""
        hook = self.test_hook
        if hook:
            hook("withdraw:before_lock")
        with self._lock:
            if self._state == "capturing":
                self._stop_locked(withdrawn_at_ms - self._g, reason)

    def try_commit(self, session_ref: str, epoch: int, start_ms: int, end_ms: int, commit: Callable[[], None]) -> bool:
        """Compare-and-set: runs ``commit()`` only if the state is capturing, ``epoch`` is current, the utterance starts at or after this epoch's
        capture start and ends at or before W (and before any cut). Otherwise returns False and the caller drops the utterance."""
        self._own(session_ref)
        hook = self.test_hook
        if hook:
            hook("commit:before_lock")
        with self._lock:
            ok = (
                self._state == "capturing"
                and epoch == self._epoch
                and self._capture_from is not None
                and start_ms >= self._capture_from
                and end_ms <= self._w
                and (self._cut is None or end_ms < self._cut)
            )
            if hook:
                hook("commit:checked:" + ("ok" if ok else "refused"))
            if not ok:
                return False
            commit()
            return True

    # --- internals (lock held) ---
    def _start_locked(self, granted_at_ms: int) -> None:
        resumed = bool(self._gaps) and self._gaps[-1].resume_ms is None
        self._state = "capturing"
        self._epoch += 1
        self._capture_from = granted_at_ms
        if resumed:
            last = self._gaps[-1]
            self._gaps[-1] = Gap(last.cut_ms, granted_at_ms, last.reason)
        self._cut = None
        self._reason = None
        self._events.append({"event": "capture_started", "epoch": self._epoch, "at_ms": granted_at_ms, "after_gap": resumed})

    def _stop_locked(self, cut: int, reason: str) -> None:
        old = self._epoch
        if self._capture_from is not None:
            cut = max(cut, self._capture_from)
        if self._w >= cut:
            # only possible if the consent source broke its contract (a check that started after T_w still read "active"): say so loudly
            self._events.append({"event": "watermark_past_cut", "epoch": old})
        self._state = "stopped"
        self._epoch += 1
        self._cut = cut
        self._reason = reason
        self._w = min(self._w, cut - 1)            # the watermark can never stand at or past a cut
        self._gaps.append(Gap(cut, None, reason))
        notice = StopNotice(old, self._epoch, cut, reason)
        dropped = 0
        for listener in list(self._listeners):
            try:
                result = listener(notice)
                dropped += int(result or 0)
            except Exception:                        # a failing listener must not leave capture running: the state is already stopped
                self._events.append({"event": "stop_listener_failed", "epoch": self._epoch})
        self._events.append({"event": "capture_stopped", "reason": reason, "cut_ms": cut, "old_epoch": old, "new_epoch": self._epoch, "dropped": dropped})

    def _own(self, session_ref: str) -> None:
        if session_ref != self._session:
            raise ValueError("this gate belongs to another session")
