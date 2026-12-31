"""The only code that can send audio to Deepgram. Nothing reaches it while the privacy gate of ``medscribe.adapters.deepgram_stt`` is closed (the adapter
refuses before it calls this).

It is the transport half of the Deepgram adapter: the adapter decides what to send and what a reply means; this module owns the address, the credential and the
connection. Standard library only (no Deepgram SDK: the project's phone gateway has its own, separate integration, which Clinical Notes does not use).

What it does, and refuses to do:

* one HTTPS POST of one WAV (``Content-Type: audio/wav``) to the documented pre-recorded route ``/v1/listen`` on one host (``ALLOWED_HOST``, or this
  computer's own loopback for a test server), with the adapter's query parameters only (short names and plain values, checked). Only ``language_hint`` and
  ``keyterm`` may be repeated (one per hint, one per term); a keyterm is plain text (``medscribe.adapters.medical_keyterms``), percent-encoded. A redirect
  is never followed (a redirect could carry the credential to another host);
* the credential is obtained from a function the caller supplies, at the moment of the request, sent in the ``Authorization: Token ...`` header only, never in
  the address, and never stored on this object, logged or put into an error message. This module reads no environment variable and no file;
* the reply is read up to ``MAX_REPLY_BYTES`` and returned as a status and a parsed JSON object (or None). Neither the request body nor the reply is logged or
  kept. A timeout becomes ``TimeoutError("timeout")`` and any other failure to reach the host ``ConnectionError("unreachable")``: no text from the provider,
  the network library or the request ever reaches the message;
* ``last_attempt`` holds numbers and short words about the last request (how it ended, how long it waited, how many bytes went out). Never text.
"""

from __future__ import annotations

import asyncio
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, List, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit

from medscribe.adapters.deepgram_stt import DeepgramReply
from medscribe.adapters.medical_keyterms import MAX_KEYTERMS, valid_keyterm

ALLOWED_HOST = "api.deepgram.com"
URL = f"https://{ALLOWED_HOST}/v1/listen"
MAX_REPLY_BYTES = 4 << 20                        # one piece of speech: a few kB of JSON
DEFAULT_WAIT_SECONDS = 30.0
_KEY_SHAPE = re.compile(r"^[A-Za-z0-9._~+/=-]{8,512}$")
_PARAM_NAME = re.compile(r"^[a-z_]{1,32}$")
_PARAM_VALUE = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
REPEATABLE = {"language_hint": 5, "keyterm": MAX_KEYTERMS}      # the only parameters that may be given more than once, and how many times at most


def _allowed_url(url: str) -> bool:
    """The real host over TLS, or this computer's own loopback (a test server). Nothing else, so a mistake cannot send audio to another host."""

    parts = urlsplit(url)

    if parts.username or parts.password or parts.query or parts.fragment:
        return False

    if parts.scheme == "https" and parts.hostname == ALLOWED_HOST and parts.port in (None, 443) and parts.path == "/v1/listen":
        return True

    return parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost") and parts.path.startswith("/")


QueryInput = Union[Mapping[str, Union[str, Sequence[str]]], Sequence[Tuple[str, str]]]


def query_pairs(query: QueryInput) -> List[Tuple[str, str]]:
    """``(name, value)`` pairs, sorted by name (a repeated parameter keeps the order of its values), each one checked. A mapping value that is a list or a
    tuple is a parameter repeated once per item; so is a name given twice in a sequence of pairs."""

    items = list(query.items()) if isinstance(query, Mapping) else list(query)
    pairs: List[Tuple[str, str]] = []

    for item in items:
        if not isinstance(item, tuple) or len(item) != 2:
            raise ValueError("a query parameter is a name and a value")

        name, value = item
        values = list(value) if isinstance(value, (list, tuple)) else [value]
        pairs.extend((name, v) for v in values)

    counts: dict = {}

    for name, value in pairs:
        if not isinstance(name, str) or not _PARAM_NAME.match(name) or not isinstance(value, str):
            raise ValueError("a query parameter is a short lower-case name with a short plain value")

        if name == "keyterm":
            if not valid_keyterm(value):
                raise ValueError("a keyterm is plain text (no comma, semicolon, colon or line break)")
        elif not _PARAM_VALUE.match(value):
            raise ValueError("a query parameter is a short lower-case name with a short plain value")

        counts[name] = counts.get(name, 0) + 1

    for name, count in counts.items():
        if count > REPEATABLE.get(name, 1):
            raise ValueError("only language_hint and keyterm may be repeated, and only a few times")

    return sorted(pairs, key=lambda pair: pair[0])


def query_string(query: QueryInput) -> str:
    return urllib.parse.urlencode(query_pairs(query), quote_via=urllib.parse.quote)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any):      # a redirect is an error, never a second request
        return None


class DeepgramHttpTransport:
    def __init__(self, key_provider: Callable[[], str], *, url: str = URL, timeout_seconds: float = DEFAULT_WAIT_SECONDS,
                 ready: Optional[Callable[[], Optional[str]]] = None) -> None:
        if not callable(key_provider) or not _allowed_url(url) or not 1.0 <= timeout_seconds <= 120.0:
            raise ValueError("a key provider function, the Deepgram address and a timeout of 1 to 120 seconds are required")

        self._key_provider = key_provider
        self._url = url
        self._timeout = timeout_seconds
        self._ready = ready                      # says, as a sentence without any value, why a request could not be made yet (None when it can)
        handlers: list = [_NoRedirect]

        if url.startswith("http://"):
            handlers.append(urllib.request.ProxyHandler({}))      # a test server on this computer is never reached through a proxy

        self._opener = urllib.request.build_opener(*handlers)
        self._diag: dict[str, Any] = {}

    @property
    def last_attempt(self) -> dict[str, Any]:
        return dict(self._diag)

    def not_ready_because(self) -> Optional[str]:
        try:
            return self._ready() if self._ready is not None else None
        except Exception:  # noqa: BLE001
            return "The Deepgram transport could not check its configuration."

    def _post(self, wav: bytes, query: QueryInput) -> DeepgramReply:
        """One request. Every failure leaves as ``TimeoutError("timeout")`` or ``ConnectionError("unreachable")`` raised AFTER the handler that caught the
        library's error has ended, so the exception carries no ``__context__`` (a library message can hold a header, and so the key). ``stage`` says how
        far it got: ``connect`` (the key was refused by its shape, or no connection was made: a shorter piece cannot help), ``send`` or ``reply``."""

        started = time.monotonic()
        deadline = started + self._timeout
        self._diag = {"stage": "connect", "outcome": "not_sent", "request_bytes": len(wav)}
        address = self._url + "?" + query_string(query)
        failure: Optional[str] = None
        status, raw = 0, b""
        key: Any = None
        request: Any = None

        try:
            try:
                key = self._key_provider()
            except Exception:  # noqa: BLE001 - a provider's own message may name the variable; nothing of it is kept
                key = None

            if not isinstance(key, str) or not _KEY_SHAPE.fullmatch(key):     # whole value: no space, no line break, no quote; says nothing about the value
                failure = "unreachable"
            else:
                request = urllib.request.Request(address, data=wav, method="POST",
                                                 headers={"Authorization": "Token " + key, "Content-Type": "audio/wav", "Accept": "application/json"})
                key = None
                self._diag.update(stage="send", outcome="no_answer")

                try:
                    with self._opener.open(request, timeout=self._timeout) as response:
                        request = None                                         # the key header is not kept a moment longer than needed
                        self._diag["stage"] = "reply"
                        status, raw = response.status, self._read(response, deadline)
                except urllib.error.HTTPError as error:
                    self._diag["stage"] = "reply"

                    try:
                        status, raw = error.code, self._read(error, deadline)
                    except Exception:  # noqa: BLE001 - an unreadable error body is an error status with no body
                        status, raw = error.code, b""
                except (TimeoutError, socket.timeout):
                    failure = "timeout"
                except urllib.error.URLError as error:
                    self._diag["stage"] = "connect"
                    failure = "timeout" if isinstance(error.reason, (TimeoutError, socket.timeout)) else "unreachable"
                except Exception:  # noqa: BLE001 - OSError, http.client errors (BadStatusLine ...), a refused header: only a code leaves
                    failure = "unreachable"
        finally:
            key = None
            request = None

        if failure is not None:
            self._diag.update(outcome="timeout" if failure == "timeout" else "not_connected", waited_ms=int((time.monotonic() - started) * 1000))

            if failure == "timeout":
                raise TimeoutError("timeout")

            raise ConnectionError("unreachable")

        self._diag.update(stage="reply", outcome="answered", last_status=status, waited_ms=int((time.monotonic() - started) * 1000))

        if len(raw) > MAX_REPLY_BYTES:
            return DeepgramReply(status, None)

        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return DeepgramReply(status, None)

        return DeepgramReply(status, parsed if isinstance(parsed, dict) else None)

    @staticmethod
    def _read(response: Any, deadline: float) -> bytes:
        """The reply, up to MAX_REPLY_BYTES + 1, within the request's own time limit as a WHOLE (a server that sends a byte now and then cannot hold a
        request longer than that)."""

        parts: list = []
        size = 0
        read = getattr(response, "read1", None) or response.read

        while size <= MAX_REPLY_BYTES:
            if time.monotonic() > deadline:
                raise TimeoutError("timeout")

            chunk = read(min(65536, MAX_REPLY_BYTES + 1 - size))

            if not chunk:
                break

            parts.append(chunk)
            size += len(chunk)

        return b"".join(parts)

    async def listen(self, wav: bytes, query: QueryInput) -> DeepgramReply:
        return await asyncio.to_thread(self._post, wav, query)
