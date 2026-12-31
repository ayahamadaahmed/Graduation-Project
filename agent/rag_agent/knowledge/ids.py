"""Deterministic identifiers. They depend on WHERE a chunk is (document, section, language, position), not on its text, so editing a
paragraph updates the same point in place; ``content_hash`` is what detects the change."""
from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid

POINT_NAMESPACE = uuid.UUID("6f0d2a4e-3c1b-5d8e-9a7f-1b2c3d4e5f60")


def document_id_for(relpath: str) -> str:
    if not relpath.endswith(".md"):
        raise ValueError(f"not a Markdown document: {relpath}")
    return relpath[:-3].lower()


def slug(text: str) -> str:
    value = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")
    return value or "s-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def chunk_id_for(document_id: str, section: str, language: str, index: int) -> str:
    return f"{document_id}#{slug(section)}@{language}/{index}"


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip() for line in text.strip().split("\n"))


def content_hash(text: str, *extra: str) -> str:
    digest = hashlib.sha256(normalize_text(text).encode("utf-8"))
    for item in extra:
        digest.update(b"\x1f" + str(item).encode("utf-8"))
    return digest.hexdigest()


def point_id_for(chunk_id: str) -> str:
    return str(uuid.uuid5(POINT_NAMESPACE, chunk_id))
