"""The ONE way medkb opens Qdrant: runtime, ingestion, status, backup, inspection and evaluation all call ``open_client``.

  MEDMIND_KB_MODE=local   (default) embedded, persistent storage in MEDMIND_KB_LOCAL_PATH (default <Backend>/data/medkb_qdrant).
                          ONE process at a time: Qdrant's own file lock refuses a second process (and a second client in the same
                          process). The server therefore runs a single worker, and ingestion / backup run with the server stopped;
                          a refused open raises ``StorageBusy`` with that explanation. Inside one process every caller shares the
                          same client (``open_client`` returns it), and ``close_all`` releases the lock at shutdown.
  MEDMIND_KB_MODE=remote  a Qdrant server at QDRANT_URL (optional QDRANT_API_KEY, never printed) - kept for a later Azure deployment;
                          concurrent processes are fine there.

``create=False`` (runtime, status, evaluation) never creates the storage folder: a missing folder raises ``StorageMissing`` and the
runtime falls back to lexical retrieval, so starting the server never creates or indexes anything. Only ingestion ``--apply`` creates.
The legacy collection ``medmind_knowledge`` and its server settings are not touched by any of this.
"""
from __future__ import annotations

import atexit
import logging
import os
import threading
from pathlib import Path

from rag_agent.knowledge.paths import backend_root

logger = logging.getLogger("uvicorn.error")
_clients: dict[str, object] = {}
_lock = threading.Lock()


class StorageBusy(RuntimeError):
    pass


class StorageMissing(FileNotFoundError):
    pass


def local_path(settings) -> Path:
    path = Path(os.path.expandvars(settings.local_path)).expanduser()
    return (path if path.is_absolute() else backend_root() / path).resolve()


def describe(settings) -> str:
    return f"local storage {local_path(settings)}" if settings.mode == "local" else f"Qdrant server {settings.qdrant_url}"


def open_client(settings, *, create: bool = False, timeout: float | None = None):
    from qdrant_client import QdrantClient

    if settings.mode not in ("local", "remote"):
        raise ValueError(f"MEDMIND_KB_MODE must be local or remote, not {settings.mode!r}")
    if settings.mode == "remote":
        key = f"remote:{settings.qdrant_url}"
        with _lock:
            client = _clients.get(key)
            if client is None:
                client = _clients[key] = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key,
                                                      timeout=int(max(1, timeout or settings.retrieval_timeout_seconds)))
            return client
    path = local_path(settings)
    key = f"local:{path}"
    with _lock:
        client = _clients.get(key)
        if client is not None:
            return client
        if not path.exists() and not create:
            raise StorageMissing(f"no local knowledge index at {path} (run: python -m rag_agent ingest --apply)")
        path.mkdir(parents=True, exist_ok=True)
        try:
            client = QdrantClient(path=str(path))
        except RuntimeError as exc:
            if "already accessed" in str(exc):
                raise StorageBusy(f"{path} is open in another process (local mode allows one: stop the server or the other "
                                  f"tool first, or use MEDMIND_KB_MODE=remote)") from None
            raise
        _clients[key] = client
        return client


def close_all() -> None:
    with _lock:
        clients = list(_clients.values())
        _clients.clear()
    for client in clients:
        try:
            client.close()
        except Exception as exc:  # noqa: BLE001 - shutdown goes on
            logger.warning("medkb_qdrant_close_failed error_type=%s", type(exc).__name__)


atexit.register(close_all)        # a tool that forgets close_all still releases the local storage lock at exit


def storage_in_use(settings) -> bool:
    """True when another process holds the local storage (checked by opening and closing it)."""
    if settings.mode != "local" or not local_path(settings).exists():
        return False
    from qdrant_client import QdrantClient

    if f"local:{local_path(settings)}" in _clients:
        return False
    try:
        QdrantClient(path=str(local_path(settings))).close()
        return False
    except RuntimeError as exc:
        return "already accessed" in str(exc)
