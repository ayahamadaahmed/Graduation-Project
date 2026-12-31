"""The searches patients make, run once when the Backend starts, one after the other.

The first time SQL Server sees a search it prepares a plan and may refresh its statistics; several copies of it, sent together for several doctors,
then wait for each other (measured on SQL Server: 2 to 22 seconds, against well under one second the next time). Here that happens before a
patient is waiting, and again every DB_KEEP_WARM_SECONDS (240; 0 = off) for the few searches every conversation needs: on a computer that is short of memory SQL Server
gives prepared searches up again within minutes, and the next patient would wait for them. Reads only, through the public catalog service itself, so the searches are the same ones; nothing is kept and no value is
logged. Nothing here stops the start, and DB_WARM_READS=off turns it off.

ONE LARGE THING AT A TIME, THE MODEL FIRST. The start also loads the medical RAG's embedding model (BGE-M3, more than 2 GB). Beside it SQL Server's searches
waited for memory (MEMORY_ALLOCATION_EXT); before it they held the start for as long as they took, and loading the model could make SQL Server give them up again.
So the searches wait until the model is loaded, and the start does not wait for them. The ones that nearly every conversation needs come first.

DB_WARM_READS_FIRST_SECONDS (0) gives them up to that many seconds BEFORE the model instead; the rest comes after it. In every case the gate below is what keeps
the two apart: once it is closed no search begins, whatever the timing.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta
from datetime import time as clock
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger("uvicorn.error")

DOCTOR_PLACES = ("clinic", "hospital", "medical_center")
WORD = "قلب"
STATE: dict[str, Any] = {"state": "not started"}
LOST_MS = 1000                      # a prepared search takes some tens of milliseconds


class Gate:
    """Between the start and the searches. A search begins only through ``begin``, and ``close`` is the same lock: after it nothing begins, and the search that was
    running has ended, so the model does not meet it either (a statement that hangs is not waited for longer than ``RUNNING_SECONDS``)."""

    def __init__(self) -> None:
        self._change, self._closed, self._running = threading.Condition(), False, False

    def begin(self) -> bool:
        with self._change:
            if self._closed:
                return False
            self._running = True
            return True

    def end(self) -> None:
        with self._change:
            self._running = False
            self._change.notify_all()

    def close(self, seconds: float) -> bool:
        """True when nothing runs any more."""
        with self._change:
            self._closed = True
            return self._change.wait_for(lambda: not self._running, timeout=seconds)


RUNNING_SECONDS = 10.0


def _doctor_search(service: Any, found: list) -> Iterator[Callable[[], Any]]:
    """One statement whatever it looks for (catalog_repository.search_public_doctor_services); what it finds names a real doctor for the other searches."""
    yield lambda: found.extend(service.search_public_doctor_services(specialty=WORD, limit=50))
    if not found:
        yield lambda: found.extend(service.search_public_doctor_services(doctor_name="ا", limit=1))


def _ids(found: list) -> dict[str, int]:
    one = dict(found[0])
    return {name: int(one[name]) for name in ("provider_id", "doctor_id", "branch_id", "service_id")}


def _searches(service: Any) -> Iterator[Callable[[], Any]]:
    """Every shape of the patient searches: which conditions are there, not their values, is what SQL Server prepares. The first ones are what nearly every
    conversation needs. EVERY search is given out as a step of its own and none is run in here: the gate is asked before each step."""
    found: list = []
    yield from _doctor_search(service, found)
    for kind in (*DOCTOR_PLACES, "diagnostic_lab"):
        yield lambda kind=kind: service.get_public_providers(org_type=kind)
    today = datetime.now(ZoneInfo("Africa/Cairo")).date()
    if found:
        ids = _ids(found)
        windows = ({}, {"start_from": clock(16)}, {"start_until": clock(12)}, {"start_from": clock(9), "start_until": clock(12)})
        for day in (today + timedelta(days=1), today):
            for mode in ("in_person", "online", None):
                for window in windows:
                    yield lambda day=day, mode=mode, window=window: service.get_public_doctor_available_slots(**ids, slot_date=day, consultation_mode=mode, **window)
        yield lambda: service.search_public_services(provider_id=ids["provider_id"])
        yield lambda: service.get_doctors(ids["provider_id"], None, None, None)
        yield lambda: service.get_services(provider_id=ids["provider_id"])
        yield lambda: service.get_services(provider_id=ids["provider_id"], doctor_id=ids["doctor_id"])
        yield lambda: service.get_specialties(ids["provider_id"])
        yield lambda: service.get_branches(ids["provider_id"])
    yield lambda: service.get_public_providers(org_type="hospital", sector_type="private")
    yield lambda: service.search_public_services(query=WORD)
    labs: list = []
    branches: list = []
    yield lambda: labs.extend(service.get_public_providers(org_type="diagnostic_lab")[:1])
    if labs:
        yield lambda: branches.extend(service.get_branches(labs[0].id)[:1])
    if branches:
        yield lambda: service.get_public_lab_available_slots(provider_id=labs[0].id, branch_id=branches[0].id, slot_date=today + timedelta(days=1))


def _every_conversations(service: Any) -> Iterator[Callable[[], Any]]:
    """What nearly every booking conversation reads: the doctor search, the places, one doctor's times."""
    found: list = []
    yield from _doctor_search(service, found)
    for kind in (*DOCTOR_PLACES, "diagnostic_lab"):
        yield lambda kind=kind: service.get_public_providers(org_type=kind)
    if found:
        ids, tomorrow = _ids(found), datetime.now(ZoneInfo("Africa/Cairo")).date() + timedelta(days=1)
        for window in ({}, {"start_from": clock(16)}):
            yield lambda window=window: service.get_public_doctor_available_slots(**ids, slot_date=tomorrow, consultation_mode="in_person", **window)


def warm_patient_reads(session_factory: Any = None, service_of: Any = None, *, again: bool = False, gate: Gate | None = None) -> dict[str, Any]:
    """Runs them; what it took is returned and logged (counts and times only). ``gate``: asked before every single search; once it is closed none begins."""
    if session_factory is None or service_of is None:
        from app.db.session import SessionLocal
        from app.repositories.catalog_repository import CatalogRepository
        from app.services.catalog_service import CatalogService

        session_factory, service_of = SessionLocal, lambda session: CatalogService(CatalogRepository(session))
    started, done, failed, slowest, paused = time.perf_counter(), 0, 0, 0.0, False
    if not again:
        STATE.update(state="running")
    try:
        with session_factory() as session:
            searches = (_every_conversations if again else _searches)(service_of(session))
            while True:
                search = next(searches, None)
                if search is None:
                    break
                if gate is not None and not gate.begin():
                    paused = True
                    break
                at = time.perf_counter()
                try:
                    search()
                    done += 1
                except Exception as exc:  # noqa: BLE001 - one search less is prepared; a patient's own search is not affected
                    failed += 1
                    session.rollback()
                    logger.warning("warm_reads_skipped error_type=%s", type(exc).__name__)
                    if failed >= 3:                                            # the database cannot be read now: patients' searches will say so
                        break
                finally:
                    slowest = max(slowest, time.perf_counter() - at)
                    if gate is not None:
                        gate.end()
    except Exception as exc:  # noqa: BLE001
        failed += 1
        logger.warning("warm_reads_stopped error_type=%s", type(exc).__name__)
    if again:
        took = {"searches": done, "failed": failed, "total_ms": round((time.perf_counter() - started) * 1000), "slowest_ms": round(slowest * 1000)}
        STATE.update(again={**took, "rounds": STATE.get("again", {}).get("rounds", 0) + 1})
        if took["slowest_ms"] >= LOST_MS:                       # SQL Server had given the searches up: a patient would have waited this long
            logger.warning("warm_reads_again searches=%d failed=%d total_ms=%d slowest_ms=%d", *took.values())
        return took
    STATE.update(state="paused" if paused else "done", searches=done, failed=failed, total_ms=round((time.perf_counter() - started) * 1000), slowest_ms=round(slowest * 1000))
    logger.info("warm_reads searches=%d failed=%d total_ms=%d slowest_ms=%d paused=%s free_mb=%s", done, failed, STATE["total_ms"], STATE["slowest_ms"], "yes" if paused else "no", free_mb())
    return dict(STATE)


def keep_warm_seconds() -> float:
    try:
        seconds = float(os.getenv("DB_KEEP_WARM_SECONDS") or 240)
    except ValueError:
        return 240.0
    return 0.0 if seconds <= 0 else min(max(seconds, 60.0), 3600.0)


def first_seconds() -> float:
    """How long the searches may hold the start before the model is loaded. 0: they come after it."""
    try:
        return min(max(float(os.getenv("DB_WARM_READS_FIRST_SECONDS") or 0), 0.0), 120.0)
    except ValueError:
        return 0.0


def free_mb() -> int | None:
    """The computer's free memory, for the log: what the searches and the model had to share."""
    try:
        if os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("size", ctypes.c_ulong), ("load", ctypes.c_ulong), *((name, ctypes.c_ulonglong) for name in ("total", "free", "page_total", "page_free", "virtual_total", "virtual_free", "extended"))]

            status = Status()
            status.size = ctypes.sizeof(Status)
            return status.free // 2**20 if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None
        with open("/proc/meminfo", encoding="ascii") as lines:
            return next(int(line.split()[1]) // 1024 for line in lines if line.startswith("MemAvailable"))
    except Exception:  # noqa: BLE001 - only a number in the log
        return None


def model_is_loaded() -> bool:
    """The medical RAG finished its start in this process (rag_agent.lifecycle shares its runtime then, with or without the model). It is only looked at."""
    runtime = sys.modules.get("rag_agent.medical_information.runtime")
    return runtime is not None and runtime.shared() is not None


def model_is_loading() -> bool:
    """The model is being read from the disk right now, however long that takes (rag_agent.embeddings holds its lock meanwhile)."""
    lock = getattr(sys.modules.get("rag_agent.embeddings"), "_model_lock", None)
    return lock is not None and lock.locked()


def model_offline() -> str:
    """Whether the model's library asks the internet about the model's files at every start (HF_HUB_OFFLINE, read once when it is imported)."""
    constants = sys.modules.get("huggingface_hub.constants")
    return "unknown" if constants is None else "yes" if getattr(constants, "HF_HUB_OFFLINE", False) else "no"


MODEL_WAIT_SECONDS = 120.0          # without a valid knowledge base the RAG never says that it is ready; a model that is still loading is waited for


def _until_the_model_is_loaded(stop: threading.Event) -> bool:
    began = time.monotonic()
    while not model_is_loaded() and (model_is_loading() or time.monotonic() - began < MODEL_WAIT_SECONDS):
        if stop.wait(0.1):
            return False
    logger.info("warm_reads_after_model waited_ms=%d loaded=%s model_offline=%s free_mb=%s", (time.monotonic() - began) * 1000, "yes" if model_is_loaded() else "no", model_offline(), free_mb())
    return True


def _warm_and_keep(stop: threading.Event, first: threading.Event | None = None, gate: Gate | None = None) -> None:
    whole = False
    if first is not None:
        try:
            whole = warm_patient_reads(gate=gate).get("state") == "done"
        finally:
            first.set()                                     # the start goes on: from here the model may load
    if not _until_the_model_is_loaded(stop):
        return
    warm_patient_reads(again=whole)                          # whole: all were prepared before the model, only the few of every conversation again; else all of them
    seconds = keep_warm_seconds()
    while seconds and not stop.wait(seconds):
        warm_patient_reads(again=True)


STOP = threading.Event()


def start_warm_reads() -> threading.Thread | None:
    """Called when the Backend starts, before its models are loaded. Comes back at once; with DB_WARM_READS_FIRST_SECONDS after the searches, or when the seconds
    are over and no search runs any more. None when it is turned off."""
    if os.getenv("DB_WARM_READS", "on").strip().lower() in ("off", "0", "false", "no"):
        STATE.update(state="off")
        return None
    limit = first_seconds()
    first, gate = (threading.Event(), Gate()) if limit else (None, None)
    thread = threading.Thread(target=_warm_and_keep, args=(STOP, first, gate), name="warm-reads", daemon=True)
    thread.start()
    if first is not None and not first.wait(limit):
        ended = gate.close(RUNNING_SECONDS)
        logger.warning("warm_reads_first_limit seconds=%g running=%s", limit, "no" if ended else "yes")          # the others come after the model
    return thread
