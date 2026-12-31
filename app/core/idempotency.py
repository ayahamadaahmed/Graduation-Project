import hashlib
import json
from typing import Any


def stable_caller_fields(payload: dict[str, Any], *, type_field: str, reference_field: str) -> None:
    """Make a retry by the AI agent comparable after a NEW verification code (in place).

    For ``ai_agent`` callers the audit reference is ``<service>:<verification challenge id>``. The challenge id changes with
    every code, so a retry of the SAME operation with the same Idempotency-Key was answered IDEMPOTENCY_CONFLICT. Only the
    service name stays in the hash. The full reference is still stored on the appointment; staff requests are unchanged; the
    credential, operation, phone and patient checks all run before a stored answer can be returned.
    """
    if payload.get(type_field) == "ai_agent" and payload.get(reference_field):
        payload[reference_field] = str(payload[reference_field]).partition(":")[0]


def build_request_hash(
    payload: dict[str, Any],
) -> str:
    """
    Create a deterministic SHA-256 hash.

    Sensitive raw payload values are not
    stored in the idempotency table.
    Only the resulting hash is stored.
    """

    canonical = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(
            ",",
            ":",
        ),
        default=str,
    )

    return hashlib.sha256(
        canonical.encode(
            "utf-8"
        )
    ).hexdigest()