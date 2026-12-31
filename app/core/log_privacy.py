"""Every log line of a MedMind process is cleaned before any handler sees it.

* Exception MESSAGES are never written (database and HTTP errors carry the values they failed on). A traceback keeps the files,
  lines and exception types.
* Identifiers and secrets in a message or its arguments (national ID, phone, long codes, booking references, e-mail, tokens,
  keys, passwords) are replaced.

Limit, stated: a person's name or free text written into a message by the code itself cannot be recognised here; such log calls
have to be fixed where they are.
"""
from __future__ import annotations

import logging
import re
import traceback

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_KEEP = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
                   r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

_SECRETS = (
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=\-]{8,}"), "Bearer [secret]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), "[secret]"),
    (re.compile(r"\b(?:sk|gsk)[-_][A-Za-z0-9_\-]{16,}"), "[secret]"),
    (re.compile(r"(?i)\b(pwd|password|passwd|secret|api[_-]?key|access_token|patient_credential|credential|otp)"
                r"(['\"]?\s*[=:]\s*['\"]?)(?!\[)[^\s,;'\"}&]+"), r"\1\2[secret]"),
    (re.compile(r"(://)[^/\s:@]+:[^/\s@]+@"), r"\1[secret]@"),
)
_NAMED_VALUE = re.compile(r"(?i)\b(national_id|phone|mobile|patient_name|full_name|display_name)(['\"]?\s*[=:]\s*)"
                          r"(?:'[^']*'|\"[^\"]*\"|[^\s,;}&]+)")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_REFERENCE = re.compile(r"(?i)(?<![A-Za-z0-9])APT-\d{6}-[0-9A-Z]{6,12}(?![A-Za-z0-9])")
_NUMBER = re.compile(r"(?<![A-Za-z0-9_.])(?:\+|00)?\d(?:[ \-]?\d){5,}(?![A-Za-z0-9_])(?!\.\d)")


def scrub(text: str) -> str:
    """``text`` with secrets and identifiers replaced. Dates, times and record ids (UUIDs) stay."""
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    text = _NAMED_VALUE.sub(r"\1\2[hidden]", text)
    text = _EMAIL.sub("[email]", text)
    text = _REFERENCE.sub("[booking reference]", text)

    western = text.translate(_DIGITS)                       # one character for one, so positions match
    kept = [m.span() for m in _KEEP.finditer(western)]
    spans = [m.span() for m in _NUMBER.finditer(western) if not any(m.start() < e and s < m.end() for s, e in kept)]
    for start, end in reversed(spans):
        text = text[:start] + "[number]" + text[end:]
    return text


def safe_traceback(value: BaseException) -> str:
    """Files, lines and exception types of ``value`` and its causes; no exception message."""
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = value
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    parts: list[str] = []
    for error in reversed(chain):
        parts.append("Traceback (most recent call last):\n")
        parts.extend(traceback.format_list(traceback.extract_tb(error.__traceback__)))
        parts.append(type(error).__name__ + "\n")
        inner = getattr(error, "exceptions", None)
        if isinstance(inner, tuple):
            parts.append("  contains: " + ", ".join(type(x).__name__ for x in inner) + "\n")
    return "".join(parts).rstrip("\n")


def _argument(value):
    if isinstance(value, BaseException):
        return type(value).__name__
    if isinstance(value, str):
        return scrub(value)
    return value


def _clean(record: logging.LogRecord) -> None:
    if isinstance(record.msg, BaseException):
        record.msg = type(record.msg).__name__
    if isinstance(record.args, tuple):
        record.args = tuple(_argument(a) for a in record.args)          # the shape is kept (uvicorn's access line needs it)
    elif isinstance(record.args, dict):
        record.args = {k: _argument(v) for k, v in record.args.items()}
    if record.name != "uvicorn.access":
        message = record.getMessage()
        cleaned = scrub(message)
        if cleaned != message:
            record.msg, record.args = cleaned, None
    if record.exc_info and record.exc_info[1] is not None:
        record.exc_text = safe_traceback(record.exc_info[1])
    record.exc_info = None


def install() -> None:
    """Idempotent. Covers every logger and handler of the process, third-party ones included."""
    previous = logging.getLogRecordFactory()
    if getattr(previous, "medmind_scrubs", False):
        return

    def factory(*args, **kwargs):
        record = previous(*args, **kwargs)
        try:
            _clean(record)
        except Exception:  # noqa: BLE001 - a line that cannot be cleaned is not written
            record.msg, record.args, record.exc_info, record.exc_text = "log_line_withheld", None, None, None
        return record

    factory.medmind_scrubs = True
    logging.setLogRecordFactory(factory)
