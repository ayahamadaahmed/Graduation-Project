"""Folder 08 (WP7): size and shape limits for the AI conversation routes, enforced BEFORE the body is parsed.

The chat schemas cap their own fields (message 4000 characters, session id 128), but FastAPI reads and parses the WHOLE JSON body
first: a multi-megabyte body, or one nested thousands of levels deep (the JSON parser is recursive), cost memory and CPU, or a 500,
before any field limit applies. This pure ASGI middleware, for the AI conversation routes only (``/api/v1/ai/``), refuses:

  * a body larger than ``AI_REQUEST_MAX_BYTES`` (default 65536; a 4000-character Arabic message written as JSON escapes is ~24 KB)
    -> 413, from the Content-Length header or while the body streams in (a missing or false header is not trusted);
  * JSON nested deeper than ``AI_REQUEST_MAX_DEPTH`` (default 8; the chat bodies are 2 levels deep) or a JSON array with more than
    ``AI_REQUEST_MAX_ITEMS`` items (default 50) -> 400 with a fixed code.

One route of this prefix takes images, not JSON: POST /api/v1/ai/global/chat/images. It must be multipart/form-data (else 415) with a Content-Length
(else 411; the server reads no more than that) of at most the images one message may hold (else 413). The route limits the parts.

Nothing of the body is logged. Other routes (uploads, staff, patient APIs) are not touched.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

logger = logging.getLogger("uvicorn.error")

AI_PREFIX = "/api/v1/ai/"
IMAGES_PATH = "/api/v1/ai/global/chat/images"


def _int_env(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return value if low <= value <= high else default


def json_shape_ok(body: bytes, *, max_depth: int, max_items: int) -> bool:
    """True when ``body`` (any bytes) is not nested deeper than ``max_depth`` and no array holds more than ``max_items`` items.
    A linear scan that understands strings and escapes; it does not parse or validate the JSON (the route does)."""
    depth, in_string, escaped = 0, False, False
    counts: list[int] = []                      # items seen so far in each open array (-1 for an object)
    for byte in body:
        if in_string:
            if escaped:
                escaped = False
            elif byte == 0x5C:                  # backslash
                escaped = True
            elif byte == 0x22:                  # quote
                in_string = False
            continue
        if byte == 0x22:
            in_string = True
            if counts and counts[-1] == 0:
                counts[-1] = 1
        elif byte in (0x5B, 0x7B):              # [ {
            if counts and counts[-1] == 0:
                counts[-1] = 1
            depth += 1
            if depth > max_depth:
                return False
            counts.append(0 if byte == 0x5B else -1)
        elif byte in (0x5D, 0x7D):              # ] }
            depth -= 1
            if counts:
                counts.pop()
        elif byte == 0x2C and counts and counts[-1] >= 0:      # a comma inside an array: one more item
            counts[-1] += 1
            if counts[-1] > max_items:
                return False
        elif counts and counts[-1] == 0 and byte not in (0x20, 0x09, 0x0A, 0x0D):
            counts[-1] = 1
    return True


class AIRequestLimitsMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or not str(scope.get("path", "")).startswith(AI_PREFIX) \
                or str(scope.get("method", "")).upper() in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        if scope.get("path") == IMAGES_PATH:
            refused = _images_refused(dict(scope.get("headers") or ()))
            await (_refuse(send, *refused) if refused else self.app(scope, receive, send))
            return

        max_bytes = _int_env("AI_REQUEST_MAX_BYTES", 65536, 1024, 1048576)
        max_depth = _int_env("AI_REQUEST_MAX_DEPTH", 8, 2, 64)
        max_items = _int_env("AI_REQUEST_MAX_ITEMS", 50, 1, 1000)

        for name, value in scope.get("headers") or ():
            if name == b"content-length":
                try:
                    if int(value) > max_bytes:
                        await _refuse(send, 413, "REQUEST_TOO_LARGE")
                        return
                except ValueError:
                    await _refuse(send, 400, "REQUEST_INVALID")
                    return

        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > max_bytes:
                await _refuse(send, 413, "REQUEST_TOO_LARGE")
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        if not json_shape_ok(body, max_depth=max_depth, max_items=max_items):
            logger.warning("ai_request_refused reason=shape bytes=%d", size)
            await _refuse(send, 400, "REQUEST_TOO_COMPLEX")
            return

        sent = False

        async def replay() -> dict:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()                  # after the body: disconnects reach the application as before

        await self.app(scope, replay, send)


def _images_refused(headers: dict[bytes, bytes]) -> tuple[int, str] | None:
    from app.core.config import get_settings

    if not headers.get(b"content-type", b"").lower().startswith(b"multipart/form-data"):
        return 415, "IMAGES_NOT_MULTIPART"
    if b"transfer-encoding" in headers or not headers.get(b"content-length", b"").isdigit():
        return 411, "LENGTH_REQUIRED"
    most = _int_env("DIAGNOSTIC_CHAT_MAX_IMAGES", 6, 1, 10) * get_settings().diagnostic_max_upload_bytes + 262144
    return (413, "REQUEST_TOO_LARGE") if int(headers[b"content-length"]) > most else None


async def _refuse(send: Any, status: int, code: str) -> None:
    if status == 413:
        logger.warning("ai_request_refused reason=size")
    body = json.dumps({"detail": {"code": code, "message": "The request was refused by the size and shape limits."}}).encode("utf-8")
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})
