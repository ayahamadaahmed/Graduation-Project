"""The verified-patient credential of the CURRENT MCP request (F2, decision D-V4).

The agent sends the credential of the patient it is talking to in the ``X-Patient-Credential`` header of one MCP request. The tool
code reads it here and ``backend_credentials`` forwards it to the backend for the patient-bound operations only. It lives in a
ContextVar: every tool call runs in its own task, and every call binds it again (to ``None`` when the header is absent), so one
patient's credential can never be seen by another request. It is never logged, never returned by a tool and never stored.
"""
import re
from contextvars import ContextVar

PATIENT_CREDENTIAL_HEADER = "x-patient-credential"
_SHAPE = re.compile(r"^[A-Za-z0-9._-]{20,2048}$")      # a JWT: three base64url parts joined by dots

_current: ContextVar[str | None] = ContextVar("mcp_patient_credential", default=None)


def bind_patient_credential(raw: str | None) -> None:
    """Remember the credential of this request (or clear it). A malformed value is treated as absent, never forwarded."""
    value = (raw or "").strip()
    _current.set(value if value and _SHAPE.fullmatch(value) else None)


def current_patient_credential() -> str | None:
    return _current.get()