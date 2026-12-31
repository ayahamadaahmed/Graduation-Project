"""Non-blocking views of the database for the audio path.

The engine asks for the consent state every poll and for a participant's grant on EVERY audio frame (some 200 a second). Doing SQL on the LiveKit event loop
for each would starve the audio, and a database that hangs would stall everything. These wrappers keep the ENGINE's contract and make the staleness explicit
and bounded:

* ``CachedConsentSource``: a background thread reads the consent state every ``interval_s``. ``check`` returns the last answer only if it is younger than
  ``max_age_s`` and otherwise raises ``ConsentUnavailable`` (the gate then stops after its own stale limit: never a reason to keep capturing). The staleness
  (``max_age_s`` + one read) is far below the gate's withdrawal guard (500 ms) by configuration, which is what makes the guard's assumption hold.
  Every read, the first one included, and the loader's ``close`` (if it has one) run on that one thread: a loader may own a database connection.
* ``GrantCache``: the grants of ONE session, reloaded by the same kind of thread; a miss (an identity not seen yet) is looked up directly, once, and the
  answer (even "no grant") is kept for ``negative_ttl_s``. A grant revoked in the database disappears at the next reload.
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Callable, Dict, Optional

from medscribe_livekit.engine.consent_gate import ConsentCheck, ConsentUnavailable
from medscribe_livekit.engine.contracts import JoinGrant
from medscribe_livekit.engine.safe_log import get_logger, log_event

_log = get_logger("medscribe_livekit.runtime.caching")


class _Refresher:
    def __init__(self, name: str, interval_s: float, work: Callable[[], None], done: Optional[Callable[[], None]] = None) -> None:
        self._interval, self._work, self._done = interval_s, work, done
        self._first: "Optional[queue.SimpleQueue]" = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def start_after_first(self) -> None:
        """Start, and wait for the first read. When it fails the thread ends and the caller gets the error."""
        self._first = queue.SimpleQueue()
        self._thread.start()
        error = self._first.get()
        if error is not None:
            self._thread.join()
            raise error

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5.0)

    def _run(self) -> None:
        try:
            self._loop()
        finally:
            if self._done is not None:
                try:
                    self._done()
                except Exception:  # noqa: BLE001 - the thread ends either way
                    log_event(_log, "refresh_failed", code="close_error")

    def _loop(self) -> None:
        if self._first is not None:
            try:
                self._work()
            except BaseException as error:  # noqa: BLE001 - raised in start_after_first
                self._first.put(error)
                return
            self._first.put(None)
            self._stop.wait(self._interval)
        while not self._stop.is_set():
            try:
                self._work()
            except Exception:  # noqa: BLE001 - one failed read never ends the loop; the caller sees the age of the last good answer
                log_event(_log, "refresh_failed", code="read_error")
            self._stop.wait(self._interval)


class CachedConsentSource:
    def __init__(self, load: Callable[[str], ConsentCheck], session_ref: str, *, interval_s: float = 0.1, max_age_s: float = 0.25,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if not 0 < interval_s < max_age_s <= 0.4:
            raise ValueError("the consent cache must be fresher than the gate's withdrawal guard (500 ms)")
        self._load, self._session, self._max_age, self._clock = load, session_ref, max_age_s, clock
        self._lock = threading.Lock()
        self._value: Optional[ConsentCheck] = None
        self._at = float("-inf")
        self._refresher = _Refresher("medmind-consent-refresh", interval_s, self.refresh, done=getattr(load, "close", None))

    def refresh(self) -> None:
        started = self._clock()
        value = self._load(self._session)                    # raises: the last good answer ages out
        with self._lock:
            self._value, self._at = value, started            # aged from when the read STARTED: a slow read is not fresher than it began

    def start(self) -> None:
        self._refresher.start_after_first()

    def stop(self) -> None:
        self._refresher.stop()

    def check(self, session_ref: str) -> ConsentCheck:
        with self._lock:
            value, at = self._value, self._at
        if value is None or self._clock() - at > self._max_age:
            raise ConsentUnavailable()
        return value


class GrantCache:
    def __init__(self, load_all: Callable[[], Dict[str, JoinGrant]], load_one: Callable[[str], Optional[JoinGrant]], *, interval_s: float = 0.5,
                 negative_ttl_s: float = 1.0, clock: Callable[[], float] = time.monotonic) -> None:
        self._load_all, self._load_one, self._neg_ttl, self._clock = load_all, load_one, negative_ttl_s, clock
        self._lock = threading.Lock()
        self._grants: Dict[str, JoinGrant] = {}
        self._missing: Dict[str, float] = {}
        self._refresher = _Refresher("medmind-grant-refresh", interval_s, self.refresh)

    def refresh(self) -> None:
        fresh = self._load_all()
        with self._lock:
            self._grants = dict(fresh)                       # a revoked grant is simply absent now
            self._missing = {k: t for k, t in self._missing.items() if k not in fresh}

    def start(self) -> None:
        self.refresh()
        self._refresher.start()

    def stop(self) -> None:
        self._refresher.stop()

    def __call__(self, grant_id: str) -> Optional[JoinGrant]:
        with self._lock:
            grant = self._grants.get(grant_id)
            if grant is not None:
                return grant
            seen = self._missing.get(grant_id)
            if seen is not None and self._clock() - seen < self._neg_ttl:
                return None
        found = self._load_one(grant_id)                      # a participant MedMind just admitted: ask the database directly, once
        with self._lock:
            if found is None:
                self._missing[grant_id] = self._clock()
            else:
                self._grants[grant_id] = found
        return found
