"""The only code that can send audio to ElevenLabs. Nothing reaches it while the privacy gate of ``medscribe.adapters.elevenlabs_stt`` is closed (the adapter
refuses before it calls this).

It is the transport half of the ElevenLabs adapter: the adapter decides what to send and what a reply means; this module owns the address, the credential and the
connection. Standard library only.

What it does, and refuses to do:

* one HTTPS POST of ``multipart/form-data`` (the form fields and one WAV file) to the documented batch route ``/v1/speech-to-text``, on one host (``ALLOWED_HOST``,
  or this computer's own loopback for a test server). A redirect is never followed (a redirect could carry the credential to another host);
* the credential is obtained from a function the caller supplies, at the moment of the request, sent in the ``xi-api-key`` header only, never in the address, and
  never stored on this object, logged or put into an error message. This module reads no environment variable and no file;
* the reply is read up to ``MAX_REPLY_BYTES`` and returned as a status and a parsed JSON object (or None). Neither the request body nor the reply is logged or kept.
  A timeout becomes ``TimeoutError("timeout")`` and any other failure to reach the host ``ConnectionError("unreachable")``: no text from the provider, the network
  library or the request ever reaches the message;
* ``last_attempt`` holds numbers and short words about the last request (how it ended, how long it waited, how many bytes went out), for a failure report. Never text.

Synthetic audio only until the verification in ``REQUIRED_BEFORE_LIVE_USE`` (``medscribe.adapters.elevenlabs_stt``) is complete; see ``scripts/check_elevenlabs_synthetic.py``.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping, Optional
from urllib.parse import urlsplit

from medscribe.adapters.elevenlabs_stt import ElevenLabsReply

ALLOWED_HOST = "api.elevenlabs.io"
URL = f"https://{ALLOWED_HOST}/v1/speech-to-text"
MAX_REPLY_BYTES = 16 << 20                       # a long consultation with word timings is a few MB of JSON at most
DEFAULT_WAIT_SECONDS = 120.0
_KEY_SHAPE = re.compile(r"^[A-Za-z0-9._~+/=-]{8,512}$")
_FIELD_NAME = re.compile(r"^[a-z_]{1,40}$")


def _allowed_url(url: str) -> bool:
    """The real host over TLS, or this computer's own loopback (a test server). Nothing else, so a mistake cannot send audio to another host."""

    parts = urlsplit(url)

    if parts.username or parts.password or parts.query or parts.fragment:
        return False

    if parts.scheme == "https" and parts.hostname == ALLOWED_HOST and parts.port in (None, 443) and parts.path == "/v1/speech-to-text":
        return True

    return parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost") and parts.path.startswith("/")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any):      # a redirect is an error, never a second request
        return None


REPEATABLE = {"keyterms": 100}        # the only field that may be given more than once (one per term), and how many times at most


def multipart_body(fields: Mapping[str, Any], wav: bytes, boundary: str) -> bytes:
    """The ``multipart/form-data`` body: each field, then the file under the name ``file``. A list or tuple value is the same field repeated once per
    item (``keyterms``), in order."""

    parts = []

    for name, value in fields.items():
        values = list(value) if isinstance(value, (list, tuple)) else [value]

        if len(values) > REPEATABLE.get(name, 1) or not values:
            raise ValueError("only keyterms may be repeated")

        for one in values:
            if not isinstance(name, str) or not _FIELD_NAME.match(name) or not isinstance(one, str) or "\r" in one or "\n" in one or '"' in one:
                raise ValueError("a form field is a short lower-case name with a one-line value")

            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{one}\r\n'.encode("utf-8"))

    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="recording.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode("ascii"))
    parts.append(wav)
    parts.append(f"\r\n--{boundary}--\r\n".encode("ascii"))

    return b"".join(parts)


class ElevenLabsHttpTransport:
    def __init__(self, key_provider: Callable[[], str], *, url: str = URL, timeout_seconds: float = DEFAULT_WAIT_SECONDS,
                 ready: Optional[Callable[[], Optional[str]]] = None) -> None:
        if not callable(key_provider) or not _allowed_url(url) or not 1.0 <= timeout_seconds <= 600.0:
            raise ValueError("a key provider function, the ElevenLabs address and a timeout of 1 to 600 seconds are required")

        self._key_provider = key_provider
        self._url = url
        self._timeout = timeout_seconds
        self._ready = ready                      # a function that says, as a sentence without any value, why a request could not be made yet (None when it can)
        handlers: list = [_NoRedirect]

        if url.startswith("http://"):
            handlers.append(urllib.request.ProxyHandler({}))      # a test server on this computer is never reached through a proxy

        self._opener = urllib.request.build_opener(*handlers)
        self._diag: dict[str, Any] = {}

    @property
    def last_attempt(self) -> dict[str, Any]:
        """What happened in the last request, as numbers and short words only (never audio, text, an address or the key): the stage it stopped at, how it ended, how
        long it waited and the size sent."""

        return dict(self._diag)

    def not_ready_because(self) -> Optional[str]:
        try:
            return self._ready() if self._ready is not None else None
        except Exception:  # noqa: BLE001
            return "The ElevenLabs transport could not check its configuration."

    def _post(self, wav: bytes, fields: Mapping[str, Any]) -> ElevenLabsReply:
        """One request. Every failure leaves as ``TimeoutError("timeout")`` or ``ConnectionError("unreachable")`` raised AFTER the handler that caught the
        library's error has ended, with the request (and so the key header) already dropped: the exception carries no ``__context__`` and its frame no
        request. ``stage`` says how far it got: ``connect`` (the key was refused by its shape, or no connection was made), ``send`` or ``reply``."""

        started = time.monotonic()
        self._diag = {"stage": "send", "outcome": "not_sent", "request_bytes": len(wav)}
        failure: Optional[str] = None
        status, raw = 0, b""
        key: Any = None
        request: Any = None

        try:
            try:
                key = self._key_provider()
            except Exception:  # noqa: BLE001 - a provider's own message may name the variable; nothing of it is kept
                key = None

            if not isinstance(key, str) or not _KEY_SHAPE.fullmatch(key):      # the whole value: no space, no line break, no quote; says nothing about it
                self._diag.update(stage="connect")
                failure = "unreachable"
            else:
                boundary = "----medscribe" + secrets.token_hex(12)
                request = urllib.request.Request(
                    self._url,
                    data=multipart_body(fields, wav, boundary),
                    method="POST",
                    headers={"xi-api-key": key, "Content-Type": f"multipart/form-data; boundary={boundary}", "Accept": "application/json"},
                )
                key = None
                self._diag["outcome"] = "no_answer"

                try:
                    with self._opener.open(request, timeout=self._timeout) as response:
                        request = None
                        status, raw = response.status, response.read(MAX_REPLY_BYTES + 1)
                except urllib.error.HTTPError as error:
                    try:
                        status, raw = error.code, error.read(MAX_REPLY_BYTES + 1)
                    except Exception:  # noqa: BLE001 - an unreadable error body is an error status with no body
                        status, raw = error.code, b""
                except (TimeoutError, socket.timeout):
                    failure = "timeout"
                except urllib.error.URLError as error:
                    if isinstance(error.reason, (TimeoutError, socket.timeout)):
                        failure = "timeout"
                    else:
                        self._diag["stage"] = "connect"                          # no connection: a shorter piece cannot help, so it is not split
                        failure = "unreachable"
                except Exception:  # noqa: BLE001 - OSError, an answer that is not HTTP (http.client errors), a refused header: only a code leaves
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
            return ElevenLabsReply(status, None)

        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return ElevenLabsReply(status, None)

        return ElevenLabsReply(status, parsed if isinstance(parsed, dict) else None)

    async def transcribe(self, wav: bytes, fields: Mapping[str, Any]) -> ElevenLabsReply:
        return await asyncio.to_thread(self._post, wav, fields)
