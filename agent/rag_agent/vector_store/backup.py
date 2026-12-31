"""Backups of the LOCAL knowledge index. Files only; nothing is ever deleted.

  backup(settings)            copies <local path> to <local path>_backups/<YYYYmmdd_HHMMSS>/ (refused while another process holds it)
  restore(settings, name)     moves the current folder aside to <local path>_replaced_<YYYYmmdd_HHMMSS> and copies the backup in
  list_backups(settings)      the backups, newest first

Remote mode uses the server's snapshots instead (python -m rag_agent ingest --apply --snapshot).
"""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from rag_agent.vector_store.qdrant import StorageBusy, local_path, storage_in_use


def _root(settings) -> Path:
    return local_path(settings).with_name(local_path(settings).name + "_backups")


def list_backups(settings) -> list[Path]:
    root = _root(settings)
    return sorted((p for p in root.iterdir() if p.is_dir()), reverse=True) if root.is_dir() else []


def backup(settings) -> Path | None:
    if settings.mode != "local":
        raise ValueError("file backups are for MEDMIND_KB_MODE=local (remote: use --snapshot)")
    source = local_path(settings)
    if not source.exists():
        return None
    if storage_in_use(settings):
        raise StorageBusy(f"{source} is open in another process: stop the server first")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = next(p for p in (_root(settings) / (stamp + (f"_{n}" if n else "")) for n in range(100)) if not p.exists())
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)
    return target


def restore(settings, name: str) -> tuple[Path, Path | None]:
    if settings.mode != "local":
        raise ValueError("file restore is for MEDMIND_KB_MODE=local")
    chosen = _root(settings) / name
    if not chosen.is_dir():
        raise FileNotFoundError(f"no backup named {name} in {_root(settings)}")
    current = local_path(settings)
    if storage_in_use(settings):
        raise StorageBusy(f"{current} is open in another process: stop the server first")
    moved = None
    if current.exists():
        moved = current.with_name(f"{current.name}_replaced_{datetime.now():%Y%m%d_%H%M%S}")
        current.rename(moved)
    shutil.copytree(chosen, current)
    return current, moved
