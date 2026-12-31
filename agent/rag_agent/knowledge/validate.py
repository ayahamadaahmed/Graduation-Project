"""Knowledge base content rules. Run before any ingestion; ingestion refuses a knowledge base with errors.

errors (block ingestion)
  phi                 something shaped like personal data: Egyptian national id (14 digits), phone number, e-mail address
  changing_info       a price / currency amount, or a promise of availability or result time, inside a global or medical document
                      (SQL/MCP are the only source for these)
  dosage              a medicine dose inside a medical document (the agent never prescribes)
  duplicate           the same passage text in two documents that one conversation can see together (two global documents, a
                      global and a provider document, or two documents of one provider); two providers whose dated profiles state the
                      same fact (e.g. a shared building) are not duplicates, since no conversation sees both
  template_duplicate  one passage text repeated in the documents of 3 or more providers: general content copied per provider, which
                      belongs once in shared/
warnings
  provider_changing_info  a price or an availability promise in a provider document: SQL Server / MCP own these; review the text
  unpaired            a section with only one of the two languages
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from rag_agent.knowledge.ids import normalize_text
from rag_agent.knowledge.schema import MEDICAL_DOCUMENT_TYPES, SCOPE_GLOBAL, SCOPE_TENANT, DocumentMeta

_NATIONAL_ID = re.compile(r"(?<!\d)[23]\d{13}(?!\d)")
_PHONE = re.compile(r"(?<![\d+])(?:(?:\+20|0020|20)\s?|0)1[0125][\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PRICE = re.compile(
    r"(?:\d[\d,.]*\s*(?:egp|le|l\.e\.|جنيه|جنيها|جنيهات|ج\.م|\$|usd|dollars?|pounds?)\b)|(?:(?:egp|le|\$|usd)\s*\d)", re.I)
_AVAILABILITY = re.compile(
    r"\b(?:available (?:today|tomorrow|now|on)|slots? (?:at|on)|results? (?:ready|in) (?:within )?\d+)\b"
    r"|متاح(?:ة)? (?:النهارده|بكرة|بكره|دلوقتي)|النتيجة (?:بتطلع|هتطلع) (?:في|خلال) \d", re.I)
_DOSE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:mg|mcg|µg|ml|iu|units?|ملغ|مجم|ملي ?جرام|وحدة)\b", re.I)


@dataclass(frozen=True)
class Finding:
    level: str          # "error" | "warning"
    rule: str
    where: str          # document path [section@language]
    detail: str


TEMPLATE_MIN_PROVIDERS = 3


def validate(documents: list[tuple[DocumentMeta, list]]) -> list[Finding]:
    """``documents``: (meta, sections) pairs from ``rag_agent.knowledge.markdown.read_document``."""
    findings: list[Finding] = []
    seen_text: dict[str, list[tuple[str, str | None]]] = defaultdict(list)
    pairs: dict[tuple[str, str], set[str]] = defaultdict(set)
    per_tenant: dict[str, set[str]] = defaultdict(set)               # passage text -> providers that have it
    for meta, sections in documents:
        for section in sections:
            where = f"{meta.path} [{section.heading}@{section.language}]"
            text = section.text
            pairs[(meta.path, section.heading)].add(section.language)
            for pattern, what in ((_NATIONAL_ID, "national-id-shaped number"), (_PHONE, "phone number"), (_EMAIL, "e-mail address")):
                if pattern.search(text):
                    findings.append(Finding("error", "phi", where, what))
            if meta.scope == SCOPE_GLOBAL or meta.document_type in MEDICAL_DOCUMENT_TYPES:
                for pattern, what in ((_PRICE, "price"), (_AVAILABILITY, "availability or result-time promise")):
                    match = pattern.search(text)
                    if match:
                        findings.append(Finding("error", "changing_info", where, f"{what}: {match.group(0)!r}"))
            else:
                for pattern, what in ((_PRICE, "price"), (_AVAILABILITY, "availability or result-time promise")):
                    match = pattern.search(text)
                    if match:
                        findings.append(Finding("warning", "provider_changing_info", where, f"{what}: {match.group(0)!r}"))
            if meta.document_type in MEDICAL_DOCUMENT_TYPES:
                match = _DOSE.search(text)
                if match:
                    findings.append(Finding("error", "dosage", where, repr(match.group(0))))
            key = normalize_text(text).lower()
            if len(key) >= 40:
                for other_path, other_tenant in seen_text[key]:
                    if other_path != meta.path and (other_tenant is None or meta.tenant_key is None or other_tenant == meta.tenant_key):
                        findings.append(Finding("error", "duplicate", where, f"same text as {other_path}"))
                        break
                seen_text[key].append((meta.path, meta.tenant_key))
                if meta.scope == SCOPE_TENANT:
                    per_tenant[key].add(meta.tenant_key)
    for (path, heading), languages in sorted(pairs.items()):
        if languages != {"ar", "en"}:
            findings.append(Finding("warning", "unpaired", f"{path} [{heading}]", f"languages {sorted(languages)}"))
    for key, tenants in per_tenant.items():
        if len(tenants) >= TEMPLATE_MIN_PROVIDERS:
            findings.append(Finding("error", "template_duplicate", f"providers/{{{','.join(sorted(tenants)[:3])},...}}",
                                    f"{len(tenants)} providers carry the same passage: {key[:60]!r}"))
    return findings
