"""The only code that can send audio to Hamsa. Nothing reaches it while the privacy gate of ``medscribe.adapters.hamsa_stt`` is closed.

It is the transport half of the Hamsa adapter: the adapter decides what to send and what a reply means; this module owns the address, the
credential and the connection. Standard library only.

What it does, and refuses to do:

* one HTTPS POST of a JSON body to the documented realtime route, on one host (``ALLOWED_HOST``). A path that is not a plain relative route is refused,
  and a redirect is never followed (a redirect could carry the credential to another host);
* the credential is obtained from a function the caller supplies, at the moment of the request, sent in the ``Authorization`` header only and never
  in the address, and never stored on this object, logged or put into an error message. This module reads no environment variable and no file;
* the reply is read up to ``MAX_REPLY_BYTES`` and returned as a status and a parsed JSON object (or None). Neither the request body nor the reply is
  logged or kept. A timeout becomes ``TimeoutError`` and any other failure to reach the host ``ConnectionError("unreachable")``: no text from the
  provider, the network library or the request ever reaches the message.

Two transports live here, both CLOSED unless the adapter's privacy gate is open (the adapter refuses before it calls either):

* ``HamsaHttpTransport``: the documented REST route ``POST /v1/realtime/stt`` (answer: a JSON object with ``text``);
* ``HamsaWebSocketTransport``: the documented WebSocket ``wss://api.tryhamsa.com/v1/realtime/ws`` (message ``{"type": "stt", "payload": {...}}``,
  answer: a plain string). The project's own phone gateway runs this route in production, which is where two facts come from that the public pages do
  not state: the server first sends one message when a connection opens, and it sends status strings such as ``[THINKING]`` before the text, which are
  never a transcript. The gateway puts the key in the address as ``?api_key=...``: that is the PROVEN form and the default here (``auth="query"``).
  Because an address can be written to logs, this transport keeps the address (and so the key) out of every log and error: the library's own logger is
  replaced by a silent one, and only a short code ever leaves. ``auth="header"`` (``X-Api-Key``, which the public page also documents) is available but has
  never been exercised against the service.

Synthetic audio only until the verification in ``REQUIRED_BEFORE_LIVE_USE`` is complete; see ``scripts/check_hamsa_synthetic.py``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Mapping, Optional

from medscribe.adapters.hamsa_stt import HamsaReply

ALLOWED_HOST = "api.tryhamsa.com"
BASE_URL = f"https://{ALLOWED_HOST}/v1/"
MAX_REPLY_BYTES = 1 << 20
DEFAULT_WAIT_SECONDS = 30.0
_ROUTE = re.compile(r"^[a-z][a-z0-9/_-]{0,63}$")
_KEY_SHAPE = re.compile(r"^[A-Za-z0-9._~+/=-]{8,512}$")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any):      # a redirect is an error, never a second request
        return None


class HamsaHttpTransport:
    def __init__(self, key_provider: Callable[[], str], *, timeout_seconds: float = DEFAULT_WAIT_SECONDS) -> None:
        if not callable(key_provider) or not 1.0 <= timeout_seconds <= 120.0:
            raise ValueError("a key provider function and a timeout of 1 to 120 seconds are required")

        self._key_provider = key_provider
        self._timeout = timeout_seconds
        self._opener = urllib.request.build_opener(_NoRedirect)

    def _request(self, route: str, body: Mapping[str, Any]) -> urllib.request.Request:
        if not _ROUTE.match(route) or ".." in route or "//" in route:
            raise ValueError("a route is a short relative path")

        key = self._key_provider()

        if not isinstance(key, str) or not _KEY_SHAPE.match(key):          # no spaces, no quotes, no "Token " prefix pasted in: the check says nothing about the value
            raise ConnectionError("unreachable")

        return urllib.request.Request(
            BASE_URL + route,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers={"Authorization": "Token " + key, "Content-Type": "application/json", "Accept": "application/json"},
        )

    def _post(self, route: str, body: Mapping[str, Any]) -> HamsaReply:
        request = self._request(route, body)

        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                status, raw = response.status, response.read(MAX_REPLY_BYTES + 1)
        except urllib.error.HTTPError as error:
            status, raw = error.code, error.read(MAX_REPLY_BYTES + 1)
        except (TimeoutError, socket.timeout):
            raise TimeoutError("timeout") from None
        except urllib.error.URLError as error:
            if isinstance(error.reason, (TimeoutError, socket.timeout)):
                raise TimeoutError("timeout") from None

            raise ConnectionError("unreachable") from None
        except OSError:
            raise ConnectionError("unreachable") from None

        if len(raw) > MAX_REPLY_BYTES:
            return HamsaReply(status, None)

        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return HamsaReply(status, None)

        return HamsaReply(status, parsed if isinstance(parsed, dict) else None)

    async def post_json(self, route: str, body: Mapping[str, Any]) -> HamsaReply:
        return await asyncio.to_thread(self._post, route, body)


WS_URL = f"wss://{ALLOWED_HOST}/v1/realtime/ws"
WS_STT_ROUTE = "realtime/stt"
CONTROL_STRING = re.compile(r"^\[[A-Za-z][A-Za-z0-9 _-]*\]$")        # [THINKING], [PROCESSING], [DONE] ...: provider status, never speech
RATE_LIMIT_TEXT = "rate limit exceeded"
CLOSE_STATUS = {4001: 401, 4003: 402, 4500: 500, 1009: 413, 1011: 500, 1013: 503}   # close codes (the public page's own, and the WebSocket standard's "message too big", "server error", "try again later") as the HTTP statuses the adapter knows
_TYPE_WORD = re.compile(r"^[a-z0-9_]{1,24}$")


def _type_word(value: Any) -> str:
    """The ``type`` of a provider message as a short lower-case word for a diagnostic, or ``other``: what the provider wrote is never copied."""

    word = str(value).strip().lower() if isinstance(value, (str, int)) else ""

    return word if _TYPE_WORD.match(word) else "other"


def is_control_message(text: str) -> bool:
    stripped = text.strip()

    return not stripped or bool(CONTROL_STRING.match(stripped))


def _allowed_url(url: str) -> bool:
    """The real host over TLS, or this computer's own loopback (a test server). Nothing else, so a mistake cannot send audio to another host."""

    return url.startswith(f"wss://{ALLOWED_HOST}/") or bool(re.match(r"^ws://(127\.0\.0\.1|localhost)(:\d{1,5})?/", url))


def _silent_logger() -> logging.Logger:
    """The WebSocket library writes the request address (and so the key) at DEBUG level. This logger never emits."""

    logger = logging.getLogger("medscribe.hamsa.websocket.silent")
    logger.disabled = True
    logger.propagate = False
    logger.addHandler(logging.NullHandler())

    return logger


class HamsaWebSocketTransport:
    """One persistent WebSocket, one request at a time. The key is obtained from ``key_provider`` when a connection is opened and used for that connection only
    (as the ``api_key`` query parameter, the project gateway's proven form, or in a header with ``auth="header"``); it is never stored, logged or put in an
    error. Texts and audio are never logged."""

    def __init__(self, key_provider: Callable[[], str], *, url: str = WS_URL, timeout_seconds: float = 20.0, connect_timeout_seconds: float = 10.0,
                 auth: str = "query", ready: Optional[Callable[[], Optional[str]]] = None) -> None:
        if (not callable(key_provider) or not _allowed_url(url) or not 1.0 <= timeout_seconds <= 120.0 or not 1.0 <= connect_timeout_seconds <= 60.0
                or auth not in ("query", "header")):
            raise ValueError("a key provider function, the Hamsa address, timeouts of 1 to 120 seconds and auth 'query' or 'header' are required")

        self._auth = auth
        self._ready = ready                      # a function that says, as a sentence without any value, why a connection could not be made yet (None when it can)
        self._key_provider = key_provider
        self._url = url
        self._timeout = timeout_seconds
        self._connect_timeout = connect_timeout_seconds
        self._socket: Any = None
        self._request_lock: Optional[asyncio.Lock] = None
        self._connect_lock: Optional[asyncio.Lock] = None
        self._diag: dict[str, Any] = {}

    @property
    def last_attempt(self) -> dict[str, Any]:
        """What happened in the last request, as numbers and short words only (never audio, text, an address or the key): the stage it stopped at (``connect``,
        ``greeting``, ``send``, ``reply``), how it ended, a close code if the provider closed the connection, the size sent, how long it waited, and how many
        messages it sent that were not text (status messages, other JSON). It is what tells a timeout from an answer in a shape the adapter does not read."""

        return dict(self._diag)

    def not_ready_because(self) -> Optional[str]:
        """A configuration reason (for example, the credential is not in the environment), or None. The adapter lists it beside its own gate reasons."""

        try:
            return self._ready() if self._ready is not None else None
        except Exception:  # noqa: BLE001
            return "The Hamsa transport could not check its configuration."

    def _locks(self) -> tuple[asyncio.Lock, asyncio.Lock]:
        if self._request_lock is None or self._connect_lock is None:
            self._request_lock, self._connect_lock = asyncio.Lock(), asyncio.Lock()

        return self._request_lock, self._connect_lock

    async def _open(self) -> Any:
        """Opens one connection. The address (which holds the key in the default form), the key and the headers exist only inside this method and are cleared
        before it returns or raises; a failure is raised AFTER the handler that caught the library's error has ended, so the exception that leaves carries no
        ``__context__`` or ``__cause__`` (the library's text may hold the address) and no frame that a trace or a monitor could capture still holds the key."""

        try:
            from websockets.asyncio.client import connect
        except ImportError:
            raise ConnectionError("unreachable") from None

        socket_: Any = None
        failure: Optional[str] = None
        refused: Optional[int] = None
        close_code: Optional[int] = None
        stage = "connect"
        key: Any = None
        address: Optional[str] = None
        headers: Optional[dict] = None

        try:
            try:
                key = self._key_provider()
            except Exception:  # noqa: BLE001 - a provider's own message may name the variable; nothing of it is kept
                key = None

            if not isinstance(key, str) or not _KEY_SHAPE.match(key):
                failure = "unreachable"
            else:
                address = self._url + "?" + urllib.parse.urlencode({"api_key": key}) if self._auth == "query" else self._url
                headers = {"X-Api-Key": key} if self._auth == "header" else None

                try:
                    socket_ = await connect(address, additional_headers=headers, open_timeout=self._connect_timeout, close_timeout=1,
                                            max_size=1 << 20, max_queue=8, proxy=None, logger=_silent_logger())
                    stage = "greeting"
                    await asyncio.wait_for(socket_.recv(), timeout=self._connect_timeout)       # the first message after opening is the server's own: never a transcript
                except asyncio.TimeoutError:
                    failure = "timeout"
                except asyncio.CancelledError:
                    await self._drop(socket_)
                    raise
                except Exception as error:  # noqa: BLE001 - the library's text may hold the address or a header: only a code leaves
                    failure = "unreachable"
                    close_code = getattr(getattr(error, "rcvd", None), "code", None)
                    refused = CLOSE_STATUS.get(close_code)
        finally:
            key = address = headers = None

        if failure is None:
            return socket_

        await self._drop(socket_)
        self._diag.update(stage=stage, outcome="timeout" if failure == "timeout" else ("refused" if refused is not None else "not_connected"))

        if isinstance(close_code, int):
            self._diag["close_code"] = close_code

        if failure == "timeout":
            raise TimeoutError("timeout")

        if refused is not None:
            raise _Refused(refused)

        raise ConnectionError("unreachable")

    @staticmethod
    async def _drop(socket_: Any) -> None:
        if socket_ is not None:
            try:
                await socket_.close()
            except Exception:  # noqa: BLE001
                pass

    async def _reset(self) -> None:
        socket_, self._socket = self._socket, None
        await self._drop(socket_)

    async def aclose(self) -> None:
        await self._reset()

    async def _connected(self) -> Any:
        _, connect_lock = self._locks()

        async with connect_lock:
            socket_ = self._socket

            if socket_ is not None and getattr(getattr(socket_, "state", None), "name", "") == "OPEN":
                return socket_

            await self._reset()
            self._socket = await self._open()

            return self._socket

    async def _request(self, body: Mapping[str, Any]) -> HamsaReply:
        socket_ = await self._connected()
        payload = json.dumps({"type": "stt", "payload": dict(body)}, ensure_ascii=False)
        self._diag.update(stage="send", sent_bytes=len(payload.encode("utf-8")))
        await socket_.send(payload)
        self._diag["stage"] = "reply"
        started = time.monotonic()
        deadline = started + self._timeout

        while True:
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                self._diag.update(outcome="timeout", waited_ms=int((time.monotonic() - started) * 1000))
                raise TimeoutError("timeout")

            try:
                message = await asyncio.wait_for(socket_.recv(), timeout=remaining)
            except asyncio.TimeoutError:
                self._diag.update(outcome="timeout", waited_ms=int((time.monotonic() - started) * 1000))
                raise TimeoutError("timeout") from None

            self._diag["waited_ms"] = int((time.monotonic() - started) * 1000)

            text = message.decode("utf-8", errors="replace") if isinstance(message, (bytes, bytearray)) else str(message)

            if is_control_message(text):                                   # a status message: keep waiting for the text
                self._diag["control_messages"] = self._diag.get("control_messages", 0) + 1
                continue

            if text.strip().lower().startswith(RATE_LIMIT_TEXT):
                return HamsaReply(429, None)

            try:
                parsed = json.loads(text)
            except ValueError:
                return HamsaReply(200, {"text": text.strip()})              # the documented answer: a plain string

            if isinstance(parsed, dict):
                if str(parsed.get("type", "")).lower() == "error":
                    self._diag.update(outcome="error_message")
                    return HamsaReply(500, None)

                for candidate in (parsed.get("text"), parsed.get("transcript"), (parsed.get("payload") or {}).get("text") if isinstance(parsed.get("payload"), dict) else None):
                    if isinstance(candidate, str) and not is_control_message(candidate):
                        return HamsaReply(200, {"text": candidate.strip()})

                self._diag["ignored_messages"] = self._diag.get("ignored_messages", 0) + 1       # a JSON message with no text in it: counted, because a stream of
                kinds = self._diag.setdefault("ignored_types", [])                              # these ends as a timeout that is really an answer in an unread shape

                if len(kinds) < 8 and _type_word(parsed.get("type")) not in kinds:
                    kinds.append(_type_word(parsed.get("type")))

                continue                                                    # some other JSON status: keep waiting

            if isinstance(parsed, str) and not is_control_message(parsed):
                return HamsaReply(200, {"text": parsed.strip()})

    async def post_json(self, route: str, body: Mapping[str, Any]) -> HamsaReply:
        if route != WS_STT_ROUTE:
            raise ValueError("this transport carries speech-to-text requests only")

        request_lock, _ = self._locks()

        async with request_lock:
            refused: Optional[int] = None
            self._diag = {}

            try:
                return await self._request(body)
            except _Refused as refused:
                await self._reset()

                return HamsaReply(refused.status, None)
            except asyncio.CancelledError:
                await self._reset()                                         # a stalled receive must not be left waiting for an answer that will never come
                raise
            except TimeoutError:
                await self._reset()

                raise
            except ConnectionError:
                await self._reset()

                raise
            except Exception as error:  # noqa: BLE001 - never the library's text
                code = getattr(getattr(error, "rcvd", None), "code", None)
                refused = CLOSE_STATUS.get(code)
                self._diag.update(outcome="closed" if code is not None else "error")

                if isinstance(code, int):
                    self._diag["close_code"] = code

            await self._reset()                                             # after the handler: the exception below has no context to carry

            if refused is not None:
                return HamsaReply(refused, None)

            raise ConnectionError("unreachable")


class _Refused(Exception):
    def __init__(self, status: int) -> None:
        super().__init__("refused")
        self.status = status
