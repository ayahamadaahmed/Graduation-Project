"""Where the Clinical Notes runtime (``medscribe``, ``medscribe_livekit``) lives, so the Backend can import it.

The Backend and ``Backend/Clinical Notes`` are one deployment: the Backend's root contains the ``Clinical Notes`` folder. This puts that folder at the END of
``sys.path`` (it can never shadow the Backend's or the standard library's modules) unless the packages are already importable (for example through
PYTHONPATH). Nothing is written, no .env is read, and nothing outside the two folders is searched. ``CLINICAL_NOTES_PATH`` may name another folder.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

ENV_PATH = "CLINICAL_NOTES_PATH"


def clinical_notes_dir() -> Path | None:
    raw = os.environ.get(ENV_PATH, "").strip()
    candidates = [Path(raw)] if raw else [Path(__file__).resolve().parents[2] / "Clinical Notes", Path(__file__).resolve().parents[1] / "Clinical Notes"]
    for path in candidates:
        if (path / "medscribe" / "domain" / "voice.py").is_file() and (path / "medscribe_livekit" / "engine" / "consent_gate.py").is_file():
            return path
    return None


def ensure_clinical_notes_on_path() -> None:
    """Idempotent. Raises ImportError (a short, fixed message) when the Clinical Notes folder cannot be found."""
    sys.dont_write_bytecode = True if os.environ.get("MEDMIND_NO_BYTECODE") else sys.dont_write_bytecode
    if importlib.util.find_spec("medscribe") is not None and importlib.util.find_spec("medscribe_livekit") is not None:
        return
    path = clinical_notes_dir()
    if path is None:
        raise ImportError("the Clinical Notes folder was not found (put it in the Backend folder or set CLINICAL_NOTES_PATH)")
    if str(path) not in sys.path:
        sys.path.append(str(path))
    importlib.invalidate_caches()
