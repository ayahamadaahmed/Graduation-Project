"""Patient identifiers never leave this process inside a language-model request.

Every client that talks to a model provider is built with ``PrivateAsyncClient`` / ``PrivateClient``. Just before a request is
sent, each identifier in it (national ID, phone, one-time code, booking reference, e-mail, a known or announced patient name,
record numbers and credentials from tool results) is swapped for a stand-in of the same shape; the answer is swapped back after
it arrives. The provider sees only stand-ins; the deterministic workflows keep working with the real values. This covers the
current message, the history, tool results, the fallback model and reply writing, because it sits under all of them.

``mask`` is the one-way form, used for anything that is kept (conversation memory).

Limits (stated, not hidden): health content is not an identifier and is sent; a name that was never announced ("my name is",
"اسمي", "esmy", "I'm Omar Hassan"), is not yet in the session and is typed inside a longer sentence cannot be recognised; a number spoken
as words is not recognised; a birth date is recognised only after a word that says so ("مواليد", "born"), because the model needs the
other dates.
"""
from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import os
import re
from typing import Any, Iterable, Iterator

import httpx

from medmind import llm_trace

logger = logging.getLogger("uvicorn.error")

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")     # one character for one: positions are kept

# kept as they are: the model needs dates and times, and these are not patient identifiers
_KEEP = re.compile(r"(?<!\d)(?:\d{4}-\d{1,2}-\d{1,2}(?:[T ]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"
                   r"|\d{1,2}[/-]\d{1,2}[/-]\d{4})(?!\d)"
                   r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_REFERENCE = re.compile(r"(?i)(?<![A-Za-z0-9])APT-\d{6}-[0-9A-Z]{6,12}(?![A-Za-z0-9])")
# an identifier: a run of five digits or more, or digits written in groups (a phone, or a code typed digit by digit).
# Decimals (prices "350.00", coordinates) are not identifiers.
_NUMBER = re.compile(r"(?<![A-Za-z0-9_.])(?:\+|00)?"
                     r"(?:\d{5,}"                                  # 123456
                     r"|(?:\d[ \-]){4,}\d+"                         # 1 2 3 4 5 6
                     r"|\d{2,}(?:[ \-.]\d{2,}){0,2}(?:[ \-.]\d{3,})+)"   # 010 1234 5678, 0100-1234567
                     r"(?![A-Za-z0-9_])(?!\.\d)")
# Component 1: a phone or a national id whatever stands between its digits or beside it ("2 99 01 01 12 34567", "29901011234567x").
# A national id is read by its structure (century, year, month, day), so a list of fourteen other digits is left alone.
_WHOLE_ID = re.compile(r"(?<!\d)(?:[23](?:[ \-]?\d){2}[ \-]?(?:0[ \-]?[1-9]|1[ \-]?[0-2])[ \-]?(?:0[ \-]?[1-9]|[12][ \-]?\d|3[ \-]?[01])(?:[ \-]?\d){7}"
                       r"|(?:(?:\+|00)?20[ \-]?1|01)(?:[ \-]?\d){9})(?!\d)")
_BIRTH = re.compile(r"(?i)(?:مواليد|تاريخ (?:ال)?ميلاد(?:ي|ه|ها|ك)?|مولود(?:ة|ه)?|اتولدت|\bborn(?: on| in)?|\bdate of birth|\bbirth ?date|\bbirthday|\bdob|"
                    r"\b(?:tar[iy]+k[h]? )?m[iy]+lad[iy]?|\bmawal[iy]+d)\s*(?::|=|-|هو|يوم|سنة|في|is|on|was|youm|yom)?\s*"
                    r"(\d{1,4}[/\-.]\d{1,2}[/\-.]\d{1,4}|\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?[^\W\d_]{3,12},?\s+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{4})")
_NAMED = re.compile(r"(?i)(?:\bmy name is|\bname\s*:|(?<![^\W\d_])(?:[وفب]|[اأ]نا)?[اإأ]سمي+(?![^\W\d_])|الاسم\s*:|\b[ei]s[me]+[iy]\b)\s*((?:(?!\bو\b|\band\b)[^\W\d_]+[ \t]?){1,4})"
                    r"|(?-i:\b(?:I'?m|I’m|I am)\s+([A-Z][a-z]+(?:-[A-Z]?[a-z]+)?(?:[ \t]+(?:[A-Z][a-z]+|[Ee]l)(?:-[A-Z]?[a-z]+)?){1,3}))")
_NOT_A_NAME = {"and", "i", "want", "need", "عايز", "عايزة", "محتاج", "محتاجة", "و", "عاوز", "عاوزة",
               "we", "w", "ana", "ayez", "ayza", "awez", "eh", "بس", "انا", "أنا", "but"}

_KEY_KINDS = {
    "national_id": "number", "verified_national_id": "number", "phone": "number", "phone_number": "number", "mobile": "number",
    "patient_name": "name", "full_name": "name", "patient_full_name": "name", "first_name": "name", "last_name": "name",
    "email": "email", "patient_code": "secret", "mrn": "secret", "medical_record_number": "secret", "date_of_birth": "secret",
    "patient_credential": "secret", "access_token": "secret", "credential": "secret",
    "appointment_reference": "reference",
}
# a patient's own name is under these keys; "full_name_en" of a doctor or a provider name is public and is not listed
_LATIN = ("Patient Alpha", "Patient Bravo", "Patient Charlie", "Patient Delta", "Patient Echo", "Patient Foxtrot", "Patient Golf")
_ARABIC = ("المريض ألف", "المريض باء", "المريض جيم", "المريض دال", "المريض هاء", "المريض واو", "المريض زين")

_VALUES: contextvars.ContextVar[set | None] = contextvars.ContextVar("medmind_sensitive_values", default=None)


class PrivacyError(RuntimeError):
    """A model request that could not be checked is not sent."""


# ------------------------------------------------------------------ what this turn knows to be sensitive
@contextlib.contextmanager
def turn(values: Iterable[tuple[str, str]] = ()) -> Iterator[None]:
    token = _VALUES.set(set())
    try:
        for kind, value in values:
            remember(kind, value)
        yield
    finally:
        _VALUES.reset(token)


def remember(kind: str, value: Any) -> None:
    """``value`` must not reach a model for the rest of this turn. ``kind``: name, number, email, reference or secret."""
    known = _VALUES.get()
    if known is None or value is None:
        return
    text = str(value).strip()
    if len(text) < 3 or len(text) > 200:
        return
    known.add((kind, text))
    if kind == "name":
        parts = [p for p in text.split() if len(p) >= 3]
        if len(parts) > 1:
            known.add((kind, parts[0]))


def remember_fields(data: Any, _depth: int = 0) -> None:
    """Every sensitive field of a tool result or a session state (found by its key, at any depth)."""
    if _depth > 8 or _VALUES.get() is None:
        return
    if isinstance(data, dict):
        for key, value in data.items():
            kind = _KEY_KINDS.get(str(key).lower())
            if kind and isinstance(value, (str, int)) and not isinstance(value, bool):
                remember(kind, value)
            else:
                remember_fields(value, _depth + 1)
    elif isinstance(data, (list, tuple)):
        for item in data:
            remember_fields(item, _depth + 1)
    elif isinstance(data, str) and data[:1] in "{[" and len(data) < 200_000:
        try:
            remember_fields(json.loads(data), _depth + 1)
        except ValueError:
            pass


# ------------------------------------------------------------------ the swap
class Redactor:
    """One request: real value <-> stand-in. The same value always gets the same stand-in."""

    def __init__(self, known: Iterable[tuple[str, str]] | None = None) -> None:
        self.known = sorted(known if known is not None else (_VALUES.get() or ()), key=lambda kv: -len(kv[1]))
        self.by_value: dict[str, str] = {}
        self.originals: dict[str, str] = {}
        self.numbers: set[str] = set()
        self.count = 0

    def _stand_in(self, kind: str, value: str) -> str:
        if value in self.by_value:
            return self.by_value[value]
        self.count += 1
        n = self.count
        digits = re.sub(r"\D", "", value.translate(_DIGITS))
        if kind == "number" and len(digits) == 14:
            out = "2" + str(n).zfill(13)
        elif kind == "number" and len(digits) == 11 and digits.startswith("01"):
            out = "0100" + str(n).zfill(7)
        elif kind == "number":
            out = "9" + str(n).zfill(max(len(digits), 5) - 1)      # no leading zero: a model may echo it as a JSON integer
        elif kind == "name":
            names = _ARABIC if any("ء" <= c <= "ي" for c in value) else _LATIN
            out = names[(n - 1) % len(names)] + ("" if n <= len(names) else f" {n}")
        elif kind == "email":
            out = f"patient{n}@example.invalid"
        elif kind == "reference":
            out = f"APT-000000-{n:08d}"
        else:
            out = f"[protected-{n}]"
        self.by_value[value] = out
        self.originals[out] = value
        if kind == "number":
            self.numbers.add(out)
        return out

    def redact(self, text: str) -> str:
        if not isinstance(text, str) or not text:
            return text
        spans: list[tuple[int, int, str]] = []
        ascii_digits = text.translate(_DIGITS)
        births = [m.span(1) for m in _BIRTH.finditer(ascii_digits)]
        taken = [m.span() for m in _KEEP.finditer(ascii_digits) if not any(start < m.end() and m.start() < end for start, end in births)]

        def add(start: int, end: int, kind: str) -> None:
            if end > start and not any(start < e and s < end for s, e in taken):
                taken.append((start, end))
                spans.append((start, end, kind))

        for kind, value in self.known:
            flags = re.IGNORECASE if kind in ("name", "email", "reference") else 0
            pattern = re.escape(value.translate(_DIGITS))
            if kind == "name":
                pattern = rf"(?<![^\W\d_]){pattern}(?![^\W\d_])"
            for m in re.finditer(pattern, ascii_digits, flags):
                add(m.start(), m.end(), kind)
        for start, end in births:
            add(start, end, "secret")
        for m in _REFERENCE.finditer(ascii_digits):
            add(m.start(), m.end(), "reference")
        for m in _EMAIL.finditer(ascii_digits):
            add(m.start(), m.end(), "email")
        for m in _WHOLE_ID.finditer(ascii_digits):
            add(m.start(), m.end(), "number")
        for m in _NUMBER.finditer(ascii_digits):
            add(m.start(), m.end(), "number")
        for m in _NAMED.finditer(ascii_digits):
            words = []
            group = 1 if m.group(1) is not None else 2
            for word in m.group(group).split():
                if word.lower() in _NOT_A_NAME:
                    break
                words.append(word)
            if words:
                end = m.start(group)
                for word in words:
                    end = ascii_digits.index(word, end) + len(word)
                add(m.start(group), end, "name")
        if not spans:
            return text
        out, last = [], 0
        for start, end, kind in sorted(spans):
            out.append(text[last:start])
            out.append(self._stand_in(kind, text[start:end]))
            last = end
        out.append(text[last:])
        return "".join(out)

    def restore(self, text: str) -> str:
        if not isinstance(text, str) or not self.originals:
            return text
        for stand_in in sorted(self.originals, key=len, reverse=True):
            if stand_in in text:
                text = text.replace(stand_in, self.originals[stand_in])
        for stand_in in self.numbers:                       # a model may write a phone in groups: "0100 000 0001", "+20 100 000 0001"
            digits, original = stand_in, re.sub(r"\D", "", self.originals[stand_in].translate(_DIGITS))
            if len(digits) < 10 or not text or not any(c.isdigit() for c in text):
                continue
            text = re.sub(r"(?<!\d)" + r"[ \-]?".join(digits) + r"(?!\d)", original, text)
            if digits.startswith("0") and original.startswith("0"):
                text = re.sub(r"(\+?20[ \-]?)" + r"[ \-]?".join(digits[1:]) + r"(?!\d)", lambda m: m[1] + original[1:], text)
        return text

    def walk(self, data: Any, change) -> Any:
        if isinstance(data, str):
            return change(data)
        if isinstance(data, list):
            return [self.walk(item, change) for item in data]
        if isinstance(data, dict):
            # the request's own configuration (model name, tool and answer schemas) is code, not patient data
            return {k: (v if k in ("model", "tools", "tool_choice", "response_format") else self.walk(v, change)) for k, v in data.items()}
        return data


def mask(text: str) -> str:
    """One-way: for text that is kept (conversation memory). Identifiers become words that say what was there."""
    redactor = Redactor()
    redacted = redactor.redact(text)
    for stand_in in sorted(redactor.originals, key=len, reverse=True):
        value = redactor.originals[stand_in]
        kind = ("[booking reference]" if stand_in.startswith("APT-000000-") else
                "[email]" if stand_in.endswith("@example.invalid") else
                "[name]" if stand_in.startswith(_LATIN + _ARABIC) else
                "[number]" if value.translate(_DIGITS)[-1:].isdigit() else "[protected]")
        redacted = redacted.replace(stand_in, kind)
    return redacted


# ------------------------------------------------------------------ under every model client
def protect_body(body: bytes) -> tuple[bytes, Redactor]:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PrivacyError("A model request that is not JSON was not sent.") from exc
    token = _VALUES.set(set(_VALUES.get() or ()))
    try:
        # names and numbers that a tool result or a state inside this very request calls sensitive
        for part in ("messages", "input", "instructions"):
            if isinstance(data, dict):
                remember_fields(data.get(part))
        redactor = Redactor()
    finally:
        _VALUES.reset(token)
    data = redactor.walk(data, redactor.redact)
    return json.dumps(data, ensure_ascii=False).encode("utf-8"), redactor


def restore_body(body: bytes, redactor: Redactor) -> bytes:
    if not redactor.originals or not body:
        return body
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return redactor.restore(body.decode("utf-8", "replace")).encode("utf-8")

    def change(value: Any) -> Any:
        if isinstance(value, str):
            return redactor.restore(value)
        if isinstance(value, list):
            return [change(v) for v in value]
        if isinstance(value, dict):
            return {k: change(v) for k, v in value.items()}
        return value

    return json.dumps(change(data), ensure_ascii=False).encode("utf-8")


def _protected(request: "httpx.Request", body: bytes) -> tuple["httpx.Request", Redactor | None]:
    if request.method != "POST" or not body:
        return request, None
    new_body, redactor = protect_body(body)
    if redactor.originals:
        llm_trace.record("privacy", status="replaced_before_sending", count=len(redactor.originals))
    headers = request.headers.copy()
    headers.pop("content-length", None)
    return httpx.Request(request.method, request.url, headers=headers, content=new_body, extensions=request.extensions), redactor


class PrivateAsyncClient(httpx.AsyncClient):
    """The HTTP client of a model SDK: nothing with a patient identifier leaves through it."""

    async def send(self, request, **kwargs):
        body = await request.aread()
        request, redactor = _protected(request, body)
        response = await super().send(request, **kwargs)
        if redactor is not None and redactor.originals:
            content = await response.aread()
            response._content = restore_body(content, redactor)   # .content / .json() now give the real values back
        return response


class PrivateClient(httpx.Client):
    def send(self, request, **kwargs):
        body = request.read()
        request, redactor = _protected(request, body)
        response = super().send(request, **kwargs)
        if redactor is not None and redactor.originals:
            content = response.read()
            response._content = restore_body(content, redactor)
        return response


def disable_external_tracing() -> None:
    """LangSmith / LangChain tracing sends prompts to another service, outside the filter above: it stays off."""
    for name in ("LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING", "LANGCHAIN_TRACING"):
        if os.getenv(name, "").strip().lower() in ("true", "1", "yes"):
            logger.warning("model_tracing_disabled setting=%s", name)
        os.environ[name] = "false"
