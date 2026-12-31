"""Reading the few settings Clinical Notes needs from an ``.env`` file, without ever showing, copying or overwriting a secret.

Why this exists: the shared backend keeps the Hamsa key in ``Backend\\.env`` (one folder above Clinical Notes), and a Python process does not read ``.env`` files by
itself. This module is the one place that does, for the Clinical Notes scripts only (never for the library), under these rules:

* ONLY the names in ``ALLOWED`` (or starting with ``ALLOWED_PREFIX``) are taken. Everything else in the file (database passwords, other services' keys, the call
  centre's settings) is ignored without being kept: it is not stored, not reported and not passed on;
* a value already set in the process wins. The file only fills what is missing (or empty), so a window's own setting is never replaced;
* nothing is written: the file is opened for reading only, and the process environment of this run is the only thing that gains values;
* a report says, per name, WHERE it came from (the process, a file's path, or nowhere) and whether it is set: never the value, not even its length;
* a missing file is not an error unless it was named explicitly (``--env-file``), and then the message says so.

Standard library only. Pure functions over text and mappings, so it is tested without touching a real environment.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, MutableMapping, Optional, Sequence, Tuple

ALLOWED_PREFIX = "CLINICAL_NOTES_"                      # Clinical Notes' own names; a caller adds the few other exact names it needs (``names=``)
# Clinical Notes deliberately never reads the shared backend's bare provider names for the language models on its own (see medscribe_live/settings.py): they are not
# named in this module at all. A caller that has been told to (an explicit command-line option of a Clinical Notes script) passes ``aliases``: file name -> the
# Clinical Notes name it fills. The file's own name never enters the process; only the Clinical Notes name does, and the report says which file and which name.
REPORTED = ("CLINICAL_NOTES_ALLOW_CLOUD_LLM", "CLINICAL_NOTES_GROQ_API_KEY", "CLINICAL_NOTES_QWEN_MODEL", "CLINICAL_NOTES_LLM_FALLBACK_ENABLED",
            "CLINICAL_NOTES_OPENAI_API_KEY", "CLINICAL_NOTES_GPT_MODEL")
MAX_FILE_BYTES = 256 * 1024


class EnvFileError(ValueError):
    """A message for a person; it never contains a value from a file."""


def is_wanted(name: str, names: Iterable[str] = ()) -> bool:
    return name in names or name.startswith(ALLOWED_PREFIX)


def parse_env_text(text: str) -> Dict[str, str]:
    """``NAME=value`` lines: ``export`` prefix, single or double quotes, ``#`` comments (and `` # `` after an unquoted value), blank lines and a BOM are understood.
    A line that is not an assignment is ignored. Values are returned stripped; a quoted value keeps what is inside the quotes."""

    out: Dict[str, str] = {}

    for raw in text.lstrip("﻿").splitlines():
        line = raw.strip()

        if not line or line.startswith("#"):
            continue

        if line.startswith("export "):
            line = line[len("export "):].lstrip()

        name, sep, value = line.partition("=")
        name = name.strip()

        if not sep or not name.replace("_", "").isalnum() or name[0].isdigit():
            continue

        value = value.strip()

        if value[:1] in ("'", '"'):
            end = value.find(value[0], 1)
            value = value[1:end] if end != -1 else value[1:]
        else:
            cut = value.find(" #")
            value = (value[:cut] if cut != -1 else value).strip()

        out[name] = value

    return out


def candidate_files(root: Path, explicit: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> List[Tuple[Path, bool]]:
    """(path, must_exist) in order of precedence: the one named on the command line, the one named by ``CLINICAL_NOTES_ENV_FILE``, then ``<root>/.env`` (Clinical
    Notes' own) and ``<root>/../.env`` (the shared backend's). The first file that has a name wins that name."""

    files: List[Tuple[Path, bool]] = []

    if explicit:
        files.append((Path(explicit), True))
    elif env is not None and env.get("CLINICAL_NOTES_ENV_FILE"):
        files.append((Path(env["CLINICAL_NOTES_ENV_FILE"]), True))

    files.append((root / ".env", False))
    files.append((root.parent / ".env", False))

    return files


@dataclass
class EnvReport:
    """Where each reported name came from. Never a value."""

    sources: Dict[str, str] = field(default_factory=dict)          # name -> "process" | "<path>" | "reused from <GROQ...> in <path>" | "not set"
    files_read: List[str] = field(default_factory=list)
    files_missing: List[str] = field(default_factory=list)
    loaded: List[str] = field(default_factory=list)                # the names this run took from a file

    def lines(self) -> List[str]:
        out = []

        for name, source in self.sources.items():
            out.append(f"  {name}: {'SET' if source != 'not set' else 'NOT SET'}" + ("" if source == "not set" else f" (from {source})"))

        return out


def _read(path: Path) -> Dict[str, str]:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise EnvFileError(f"{path.name} is larger than {MAX_FILE_BYTES // 1024} KB: not read")

        return parse_env_text(path.read_text(encoding="utf-8-sig"))
    except EnvFileError:
        raise
    except OSError:
        raise EnvFileError(f"{path} could not be read") from None
    except UnicodeDecodeError:
        raise EnvFileError(f"{path} is not UTF-8 text") from None


def load(target: MutableMapping[str, str], files: Sequence[Tuple[Path, bool]], *, names: Iterable[str] = (), report_names: Iterable[str] = (),
         aliases: Optional[Mapping[str, str]] = None) -> EnvReport:
    """Fills ``target`` (the process environment) with the wanted names (``names`` and every ``CLINICAL_NOTES_*``) that are missing or empty in it. Returns what
    happened, without values. ``report_names`` are the names the report must say something about even when they are set nowhere."""

    names = tuple(names)

    report = EnvReport()
    contents: List[Tuple[str, Dict[str, str]]] = []

    for path, must_exist in files:
        if not path.is_file():
            if must_exist:
                raise EnvFileError(f"The environment file named for this run does not exist: {path}")

            report.files_missing.append(str(path))
            continue

        contents.append((str(path), _read(path)))
        report.files_read.append(str(path))

    def present(name: str) -> bool:
        return bool((target.get(name) or "").strip())

    for where, values in contents:
        for name, value in values.items():
            if is_wanted(name, names) and value.strip() and not present(name):
                target[name] = value.strip()
                report.loaded.append(name)
                report.sources[name] = where

    for source, destination in (aliases or {}).items():
        if not destination.startswith(ALLOWED_PREFIX):
            raise ValueError("an alias may only fill a Clinical Notes name")

        for where, values in contents:
            value = (values.get(source) or "").strip()

            if value and not present(destination):               # a window's own value, and a Clinical Notes name in a file, both win over an alias
                target[destination] = value
                report.loaded.append(destination)
                report.sources[destination] = f"{where}, from its name {source}"

    for name in (*names, *report_names, *REPORTED):
        if name not in report.sources:
            report.sources[name] = "the process" if present(name) else "not set"

    return report
