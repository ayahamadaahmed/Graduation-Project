"""What an MCP tool error looks like, told apart from a result, without ever keeping its text (Phase 1, Global AI).

An MCP tool that fails does not always raise in the agent: the error can come back as ONE text block that begins with "Error ..." and
the transport itself was fine. That is a failed tool execution, not a successful call, and it has to be logged and handled as one.

Only a short fixed vocabulary leaves this module: the HTTP status the MCP server reports, an error CODE of the backend (upper-case words
such as NOT_FOUND) and a reason class. The message text is never returned, logged or put in an exception: it can carry identifiers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_HTTP = re.compile(r"\(HTTP\s+(\d{3})\)|\bHTTP\s+(\d{3})\b")
_CODE = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\s*:")


@dataclass(frozen=True, slots=True)
class ToolErrorInfo:
    reason: str
    http_status: int | None = None
    code: str | None = None

    @property
    def retryable(self) -> bool:
        """A failure that may be gone a moment later. A rejected request (4xx other than 408/429) will not change by asking again."""
        if self.http_status is None:
            return self.reason not in ("invalid_request", "invalid_backend_data")
        return self.http_status >= 500 or self.http_status in (408, 429)


class MCPToolError(RuntimeError):
    """A tool that was reached and answered with an error. Carries only the fixed classification, never the message."""

    def __init__(self, info: ToolErrorInfo) -> None:
        self.info = info
        self.reason = info.reason
        self.http_status = info.http_status
        self.code = info.code
        super().__init__(f"MCP tool error: {info.reason}")


def classify_tool_error_text(text: object) -> ToolErrorInfo | None:
    """None when ``text`` is not an error text; otherwise its fixed classification."""
    if not isinstance(text, str) or not text.lstrip().lower().startswith("error"):
        return None

    status = None
    match = _HTTP.search(text)
    if match:
        status = int(match.group(1) or match.group(2))

    code_match = _CODE.search(text)
    code = code_match.group(1) if code_match and len(code_match.group(1)) <= 40 else None

    lowered = text.casefold()

    if status is not None:
        reason = f"http_{status}"
    elif "timed out" in lowered or "timeout" in lowered:
        reason = "timeout"
    elif "unavailable" in lowered or "connect" in lowered:
        reason = "backend_unreachable"
    elif "invalid" in lowered or "expected" in lowered or "malformed" in lowered:
        reason = "invalid_backend_data"
    elif "validation" in lowered or "input should" in lowered or "field required" in lowered:
        reason = "invalid_request"
    else:
        reason = "other"

    return ToolErrorInfo(reason=reason, http_status=status, code=code)