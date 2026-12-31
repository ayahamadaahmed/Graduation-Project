"""Local knowledge index backups. Never deletes anything. Run with the server stopped.

  python -m rag_agent backup --list
  python -m rag_agent backup --create
  python -m rag_agent backup --restore 20261219_101500     (the current index is moved aside to ..._replaced_<time>, not deleted)
"""
from __future__ import annotations

import argparse

from rag_agent.vector_store.backup import backup, list_backups, restore
from rag_agent.vector_store.qdrant import StorageBusy, describe
from rag_agent.settings import load_settings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true")
    group.add_argument("--create", action="store_true")
    group.add_argument("--restore")
    args = parser.parse_args(argv)
    settings = load_settings()
    print(f"index: {describe(settings)}")
    try:
        if args.list:
            for path in list_backups(settings):
                print(" ", path.name)
        elif args.create:
            made = backup(settings)
            print(f"backup: {made}" if made else "nothing to back up (no local index yet)")
        else:
            current, moved = restore(settings, args.restore)
            print(f"restored {args.restore} into {current}" + (f"; the previous index was moved to {moved}" if moved else ""))
    except (StorageBusy, FileNotFoundError, ValueError) as exc:
        print(f"REFUSED: {exc}")
        return 2
    return 0

