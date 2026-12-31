"""Knowledge metadata model. One record = one retrievable chunk, in one language, from one section of one document.

Every value that decides WHO may see a chunk (scope, tenant_key, review_status, environment) is metadata set at ingestion from the
document header and the knowledge base rules, never from a model; retrieval filters on it server-side.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

SCOPE_GLOBAL = "global"
SCOPE_TENANT = "tenant"
SCOPES = (SCOPE_GLOBAL, SCOPE_TENANT)
_SCOPE_ALIASES = {"global": SCOPE_GLOBAL, "shared": SCOPE_GLOBAL, "tenant": SCOPE_TENANT, "provider": SCOPE_TENANT}

DOCUMENT_TYPES = (
    "medical_education",     # what a condition / body system is, general education
    "lab_test_info",         # what a lab test measures and why it is ordered (general)
    "lab_preparation",       # general preparation guidance (provider-confirmed instructions always win)
    "specialty_info",        # what a specialty treats, when people usually see it
    "service_info",          # what a service category is (consultation, procedure, ...)
    "platform_guidance",     # how MedMind booking, verification, privacy work
    "provider_profile",      # a provider's dated profile snapshot
    "provider_faq",          # a provider's reception FAQ / policies (demo)
)
MEDICAL_DOCUMENT_TYPES = frozenset({"medical_education", "lab_test_info", "lab_preparation", "specialty_info"})

LANGUAGES = ("ar", "en")
REVIEW_STATUSES = ("draft", "demo_only", "reviewed", "retired")


def normalize_scope(value: str | None) -> str:
    scope = _SCOPE_ALIASES.get(str(value or "").strip().lower())
    if scope is None:
        raise ValueError(f"unknown scope {value!r} (expected one of {sorted(_SCOPE_ALIASES)})")
    return scope


@dataclass(frozen=True)
class DocumentMeta:
    document_id: str                 # POSIX path relative to the KB root, without .md
    path: str                        # POSIX path relative to the KB root
    title: str
    scope: str
    tenant_key: str | None
    document_type: str
    source: str
    review_status: str
    environment: str
    content_version: str
    updated_at: str                  # ISO date
    topic: str | None = None         # stable topic key, e.g. "cbc"; links medical information to the booking catalog
    aliases: tuple[str, ...] = ()    # names people use (English, Arabic, Franco), used by lexical retrieval
    related_service: str | None = None     # catalog service name a booking hand-off may SUGGEST (never a booking itself)
    related_specialty: str | None = None

    def __post_init__(self):
        if self.scope not in SCOPES:
            raise ValueError(f"{self.path}: scope {self.scope!r}")
        if (self.scope == SCOPE_TENANT) != bool(self.tenant_key):
            raise ValueError(f"{self.path}: a tenant document needs tenant_key and a global one must not have it")
        if self.document_type not in DOCUMENT_TYPES:
            raise ValueError(f"{self.path}: document_type {self.document_type!r}")
        if self.review_status not in REVIEW_STATUSES:
            raise ValueError(f"{self.path}: review_status {self.review_status!r}")
        if self.scope == SCOPE_TENANT and self.document_type in MEDICAL_DOCUMENT_TYPES:
            raise ValueError(f"{self.path}: medical education is global only (no per-provider copies)")


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    document_id: str
    section: str
    language: str
    chunk_index: int
    text: str
    content_hash: str
    meta: DocumentMeta = field(repr=False)

    def payload(self) -> dict:
        """The Qdrant payload: everything retrieval filters on or cites. No patient data exists in the knowledge base."""
        meta = asdict(self.meta)
        meta["aliases"] = list(self.meta.aliases)
        return {
            **meta,
            "chunk_id": self.chunk_id,
            "section": self.section,
            "language": self.language,
            "chunk_index": self.chunk_index,
            "text": self.text,
            "content_hash": self.content_hash,
            "tenant_key": self.meta.tenant_key or "",
        }
