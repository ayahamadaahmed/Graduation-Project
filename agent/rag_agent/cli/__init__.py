"""The operator commands of the Medical RAG. Run them from the Backend folder with its own Python; ``.env`` is read like the app does.

    python -m rag_agent check        the knowledge base: counts, format and content rules (files only)
    python -m rag_agent status       the index against the knowledge base; --verify also re-embeds samples and asks probe questions
    python -m rag_agent ingest       plan of an ingestion; --apply writes it into a versioned collection
    python -m rag_agent backup       --list | --create | --restore NAME  (local index)
    python -m rag_agent inspect      what every Qdrant collection holds (read-only)
    python -m rag_agent evaluate     retrieval and answer quality on the question set; --models uses Qwen and GPT
    python -m rag_agent benchmark    embedding benchmark in memory
    python -m rag_agent live         Qwen alone, then GPT alone, on three questions (paid calls)
    python -m rag_agent acceptance   the unified chat of a RUNNING server

In local mode one process may open the index: stop the server before status, ingest, backup, evaluate --collection and live.
"""
from __future__ import annotations

import importlib
import sys

COMMANDS = ("check", "status", "ingest", "backup", "inspect", "evaluate", "benchmark", "live", "acceptance")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")          # Arabic on a Windows console
    if not argv or argv[0] not in COMMANDS:
        print(__doc__)
        return 0 if argv and argv[0] in ("-h", "--help") else 2
    from rag_agent.settings import load_env_file

    load_env_file()
    return int(importlib.import_module(f"rag_agent.cli.{argv[0]}").main(argv[1:]) or 0)
