"""Who may see which chunk - ONE rule, applied twice.

1. as the Qdrant filter, so the database only returns visible points;
2. in Python on every returned point (and on the lexical index), so a mis-built filter or a mis-labelled point raises
   ``LeakageError`` instead of reaching an answer.

Visible = review_status allowed AND environment allowed AND (scope=global OR (scope=tenant AND tenant_key = the conversation's tenant)).
The conversation's tenant comes from the server-side tenant context, never from the message or a model.
"""
from __future__ import annotations

from dataclasses import dataclass

from rag_agent.knowledge.schema import SCOPE_GLOBAL, SCOPE_TENANT


class LeakageError(RuntimeError):
    pass


@dataclass(frozen=True)
class Visibility:
    tenant_key: str | None
    allowed_review: tuple[str, ...]
    environments: tuple[str, ...]
    document_types: tuple[str, ...] | None = None

    @classmethod
    def from_settings(cls, settings, tenant_key: str | None, document_types: tuple[str, ...] | None = None) -> "Visibility":
        return cls(tenant_key=(tenant_key or "").strip() or None, allowed_review=tuple(settings.allowed_review_statuses),
                   environments=tuple(settings.environments), document_types=document_types)


def visible(payload: dict, view: Visibility) -> bool:
    if payload.get("review_status") not in view.allowed_review or payload.get("environment") not in view.environments:
        return False
    if view.document_types is not None and payload.get("document_type") not in view.document_types:
        return False
    scope = payload.get("scope")
    if scope == SCOPE_GLOBAL:
        return True
    return scope == SCOPE_TENANT and view.tenant_key is not None and payload.get("tenant_key") == view.tenant_key


def require_visible(payload: dict, view: Visibility) -> None:
    if not visible(payload, view):
        raise LeakageError(f"retrieved a chunk outside the conversation's scope: {payload.get('chunk_id')!r}")


def qdrant_filter(view: Visibility):
    from qdrant_client import models

    must = [models.FieldCondition(key="review_status", match=models.MatchAny(any=list(view.allowed_review))),
            models.FieldCondition(key="environment", match=models.MatchAny(any=list(view.environments)))]
    if view.document_types is not None:
        must.append(models.FieldCondition(key="document_type", match=models.MatchAny(any=list(view.document_types))))
    scopes = [models.FieldCondition(key="scope", match=models.MatchValue(value=SCOPE_GLOBAL))]
    if view.tenant_key:
        scopes.append(models.Filter(must=[models.FieldCondition(key="scope", match=models.MatchValue(value=SCOPE_TENANT)),
                                          models.FieldCondition(key="tenant_key", match=models.MatchValue(value=view.tenant_key))]))
    return models.Filter(must=must + [models.Filter(should=scopes)])
