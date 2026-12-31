"""Reader for the MedMind knowledge Markdown format (the V2 format, kept for V3):

    # Title
    <!-- scope=shared; tenant_key=shared; source=...; review_status=demo_only; environment=graduation_demo; topic=cbc; aliases=a, b -->

    ## Section heading
    ### العربية (مصري)
    paragraphs ...
    ### English
    paragraphs ...

One (section, language) block is one passage. A block without a language heading is assigned by script (Arabic letters vs Latin).
Document type comes from the header or, when the header has none, from the first matching ``rules`` entry of ``kb.json`` - so the V2
documents stay byte-identical. A provider document must sit in ``providers/<tenant_key>/``: a file whose header names another tenant is
rejected, which stops a misplaced file from leaking into another provider's conversations.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from rag_agent.knowledge.ids import document_id_for, normalize_text
from rag_agent.knowledge.paths import document_relpath
from rag_agent.knowledge.schema import SCOPE_GLOBAL, SCOPE_TENANT, DocumentMeta, normalize_scope

_META = re.compile(r"<!--(.*?)-->", re.S)
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_LATIN = re.compile(r"[A-Za-z]")


class DocumentFormatError(ValueError):
    pass


@dataclass(frozen=True)
class Section:
    heading: str
    language: str
    text: str


def _language_of_heading(heading: str) -> str | None:
    lowered = heading.strip().lower()
    if "العربية" in heading or lowered.startswith("arabic") or lowered in {"ar", "عربي"}:
        return "ar"
    if lowered.startswith("english") or lowered == "en":
        return "en"
    return None


def detect_script_language(text: str) -> str:
    return "ar" if len(_ARABIC.findall(text)) >= len(_LATIN.findall(text)) else "en"


def parse_header(text: str) -> dict[str, str]:
    match = _META.search(text)
    if not match:
        return {}
    values: dict[str, str] = {}
    for item in match.group(1).split(";"):
        if "=" in item:
            key, value = item.split("=", 1)
            values[key.strip().lower()] = value.strip()
    return values


def parse_sections(text: str) -> tuple[str, list[Section]]:
    title, sections = "", []
    heading, language, buffer = None, None, []

    def flush():
        body = normalize_text("\n".join(buffer))
        if heading is not None and body:
            sections.append(Section(heading, language or detect_script_language(body), body))
        buffer.clear()

    for line in text.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if stripped.startswith("<!--") and not sections and heading is None:
            continue
        if stripped.startswith("# ") and not title:
            title = stripped[2:].strip()
            continue
        if stripped.startswith("## "):
            flush()
            heading, language = stripped[3:].strip(), None
            continue
        if stripped.startswith("### "):
            flush()
            language = _language_of_heading(stripped[4:]) or language
            continue
        if heading is not None:
            buffer.append(line)
    flush()
    return title, sections


def _rule_for(relpath: str, rules: list[dict]) -> dict:
    stem = relpath.rsplit("/", 1)[-1][:-3]
    for rule in rules:
        if relpath.startswith(rule.get("prefix", "")):
            resolved = dict(rule)
            by_name = rule.get("by_name") or {}
            if stem in by_name:
                resolved["document_type"] = by_name[stem]
            return resolved
    return {}


def read_document(root: Path, file: Path, kb_manifest: dict) -> tuple[DocumentMeta, list[Section]]:
    relpath = document_relpath(root, file)
    raw = Path(file).read_bytes().decode("utf-8-sig")
    header = parse_header(raw)
    title, sections = parse_sections(raw)
    if not title:
        raise DocumentFormatError(f"{relpath}: no '# Title' line")
    if not sections:
        raise DocumentFormatError(f"{relpath}: no '## Section' with text")
    rule = _rule_for(relpath, kb_manifest.get("rules") or [])
    scope = normalize_scope(header.get("scope") or rule.get("scope") or "shared")
    tenant_key = (header.get("tenant_key") or "").strip()
    if scope == SCOPE_GLOBAL:
        if tenant_key not in ("", "shared", "global"):
            raise DocumentFormatError(f"{relpath}: a shared document names tenant_key={tenant_key}")
        tenant_key = None
        if relpath.startswith("providers/"):
            raise DocumentFormatError(f"{relpath}: a document under providers/ must be scope=provider")
    else:
        parts = relpath.split("/")
        if len(parts) < 3 or parts[0] != "providers":
            raise DocumentFormatError(f"{relpath}: provider documents live in providers/<tenant_key>/")
        if tenant_key != parts[1]:
            raise DocumentFormatError(f"{relpath}: header tenant_key={tenant_key!r} does not match its folder {parts[1]!r}")
    document_type = header.get("document_type") or rule.get("document_type")
    if not document_type:
        raise DocumentFormatError(f"{relpath}: no document_type (header or kb.json rule)")
    aliases = tuple(a.strip() for a in (header.get("aliases") or "").split(",") if a.strip())
    try:
        meta = DocumentMeta(
            document_id=document_id_for(relpath), path=relpath, title=title, scope=scope, tenant_key=tenant_key or None,
            document_type=document_type, source=header.get("source") or rule.get("source") or "unknown",
            review_status=header.get("review_status") or kb_manifest.get("default_review_status") or "draft",
            environment=header.get("environment") or kb_manifest.get("environment") or "unspecified",
            content_version=header.get("content_version") or str(kb_manifest.get("kb_version")),
            updated_at=header.get("updated_at") or str(kb_manifest.get("updated_at") or ""),
            topic=header.get("topic") or None, aliases=aliases,
            related_service=header.get("related_service") or None, related_specialty=header.get("related_specialty") or None,
        )
    except ValueError as exc:
        raise DocumentFormatError(str(exc)) from exc
    if scope == SCOPE_TENANT and meta.tenant_key is None:
        raise DocumentFormatError(f"{relpath}: provider document without tenant_key")
    return meta, sections
