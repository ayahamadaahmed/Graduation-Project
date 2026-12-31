"""The ONE knowledge base: ``<Backend>/agent/rag_agent/knowledge_base``, next to the code that reads it.

There is no environment variable for it, so no second knowledge base can become active by configuration. Tests and the operator commands
may pass a root explicitly. The place is derived from this file, so it is the same whatever the working directory is, on Windows and
Linux; every document id is the POSIX form of the path relative to the root, so ids are identical on both.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

KB_MANIFEST_NAME = "kb.json"
KNOWLEDGE_BASE = Path(__file__).resolve().parents[1] / "knowledge_base"


class KnowledgeBaseNotFound(RuntimeError):
    """The configured root does not exist or is not a MedMind knowledge base (no kb.json)."""


def backend_root() -> Path:
    return Path(__file__).resolve().parents[3]          # <Backend>/agent/rag_agent/knowledge/paths.py


def kb_root(explicit: str | os.PathLike[str] | None = None) -> Path:
    return Path(explicit).expanduser().resolve() if explicit is not None else KNOWLEDGE_BASE


@dataclass(frozen=True)
class KnowledgeBaseInfo:
    root: Path
    manifest: dict

    @property
    def version(self) -> str:
        return str(self.manifest.get("kb_version") or "")


def open_kb(explicit: str | os.PathLike[str] | None = None) -> KnowledgeBaseInfo:
    root = kb_root(explicit)
    manifest_path = root / KB_MANIFEST_NAME
    if not root.is_dir():
        raise KnowledgeBaseNotFound(f"knowledge base root does not exist: {root}")
    if not manifest_path.is_file():
        raise KnowledgeBaseNotFound(f"not a MedMind knowledge base (no {KB_MANIFEST_NAME}): {root}")
    with manifest_path.open(encoding="utf-8") as handle:
        manifest = json.load(handle)
    if not isinstance(manifest, dict) or not manifest.get("kb_version"):
        raise KnowledgeBaseNotFound(f"{manifest_path} has no kb_version")
    return KnowledgeBaseInfo(root=root, manifest=manifest)


def document_relpath(root: Path, file: Path) -> str:
    """``shared/medical_education/lab_tests/cbc.md`` on every OS; refuses files outside the root."""
    resolved = Path(file).resolve()
    try:
        relative = resolved.relative_to(Path(root).resolve())
    except ValueError as exc:
        raise ValueError(f"{file} is outside the knowledge base root {root}") from exc
    return relative.as_posix()


def iter_documents(root: Path) -> list[Path]:
    """Every Markdown document under the root, in a stable order; hidden folders and ``reference_only`` are never documents."""
    found = []
    for path in Path(root).rglob("*.md"):
        parts = path.relative_to(root).parts
        if any(part.startswith((".", "_")) or part == "reference_only" for part in parts[:-1]):
            continue
        if path.name.lower() == "readme.md":
            continue
        found.append(path)
    return sorted(found, key=lambda p: p.relative_to(root).as_posix())
