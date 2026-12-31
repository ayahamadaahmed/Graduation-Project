"""The images of one message: each is checked, recognised and read on its own, a few at a time, and its result stays with it.

One image that fails never stops the others. The same image twice is read once. What reads an image (the Diagnostic Agent, and the Backend's
storage when it is on) is behind ``Reader``; this module knows no address, no database and no tenant.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from ai_diagnostics.exams import LAB
from ai_diagnostics.records import ExamRecord, lab_values
from ai_diagnostics.routing import Recognition, Route, route

logger = logging.getLogger("uvicorn.error")


def _whole(name: str, default: int, low: int, high: int) -> int:
    try:
        return min(max(int(os.getenv(name) or default), low), high)
    except ValueError:
        return default


def max_images() -> int:
    return _whole("DIAGNOSTIC_CHAT_MAX_IMAGES", 6, 1, 10)


def at_once() -> int:
    return _whole("DIAGNOSTIC_CHAT_CONCURRENCY", 3, 1, 6)


@dataclass(frozen=True)
class Image:
    filename: str
    content_type: str
    data: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


@dataclass(frozen=True)
class Consent:
    """The patient agreed that this one image is sent to the external laboratory reading. It fits no other image."""
    sha256: str


class ReadFailed(Exception):
    """An image could not be read. ``reason``: a key of ``explanation.not_read``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Reader(Protocol):
    async def recognise(self, image: Image) -> Recognition: ...
    async def read(self, image: Image, exam_type: str, consent: Consent | None = None) -> dict[str, Any]: ...


@dataclass
class Seen:
    """What became of one image."""
    number: int
    image: Image
    status: str = "failed"                      # explained | duplicate | question | consent | refused | failed
    exam: ExamRecord | None = None
    reason: str | None = None
    route: Route | None = None
    same_as: int | None = None
    consent: Consent | None = None              # laboratory reports only
    technical: dict[str, Any] = field(default_factory=dict)


def wrong_file(image: Image, limit: int) -> str | None:
    """The first checks, by the bytes and not by the name. The Diagnostic Agent then opens the whole image."""
    if not image.data:
        return "corrupt"
    if len(image.data) > limit:
        return "too_large"
    if not image.data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        return "file_type"
    return None


def record_of(number: int, image: Image, exam_type: str, result: dict[str, Any]) -> ExamRecord:
    base = {"number": number, "filename": image.filename[:120], "sha256": image.sha256, "exam_type": exam_type}
    if exam_type == LAB:
        unreadable = result.get("unreadable_fields")
        return ExamRecord(**base, document_type=str(result.get("document_type") or "")[:60] or None, values=lab_values(result.get("results")),
                          unreadable=len([u for u in unreadable if str(u).strip()]) if isinstance(unreadable, list) else 0)
    return ExamRecord(**base, classification=str(result.get("classification") or "")[:60] or None)


async def look_at(seen: Seen, *, reader: Reader, named: Sequence[str], limit: int, gate: asyncio.Semaphore, labs_allowed: bool = False) -> Seen:
    """One image, from its bytes to its result. Every failure stays with this image. A laboratory report stops here until the patient agrees to send it."""
    image, started = seen.image, time.perf_counter()
    try:
        bad = wrong_file(image, limit)
        if bad:
            raise ReadFailed(bad)
        async with gate:
            waited = time.perf_counter()
            if seen.route is None:                                          # not decided by the patient's answer to "what is this?"
                found = await reader.recognise(image)
                seen.route = route(found, named)
                seen.technical["recognition"] = found.technical or {}
            seen.technical["recognition_ms"] = round((time.perf_counter() - waited) * 1000, 1)
            if seen.route.action == "ask":
                if seen.route.candidates == (LAB,):                         # one question settles both: is it a lab report, and may it be sent?
                    if not labs_allowed:
                        raise ReadFailed("labs_not_allowed")
                    seen.status = "consent"
                    return seen
                seen.status = "question"
                return seen
            if seen.route.action != "analyse" or seen.route.exam_type is None:
                seen.status, seen.reason = "refused", "unsupported"
                return seen
            if seen.route.exam_type == LAB:
                if not labs_allowed:
                    raise ReadFailed("labs_not_allowed")
                if seen.consent is None:
                    seen.status = "consent"
                    return seen
            reading = time.perf_counter()
            result = await reader.read(image, seen.route.exam_type, seen.consent)
            seen.technical["reading_ms"] = round((time.perf_counter() - reading) * 1000, 1)
            seen.technical["result"] = result
        seen.exam = record_of(seen.number, image, seen.route.exam_type, result)
        seen.status = "explained"
    except ReadFailed as exc:
        seen.status, seen.reason = "failed", exc.reason
    except Exception as exc:  # noqa: BLE001 - one image never stops the others; only the kind of error is logged
        logger.warning("diagnostic_image_failed error_type=%s", type(exc).__name__)
        seen.status, seen.reason = "failed", "temporary"
    logger.info("diagnostic_image status=%s reason=%s exam=%s by=%s total_ms=%.0f", seen.status, seen.reason, seen.route.exam_type if seen.route else None,
                seen.route.by if seen.route else None, (time.perf_counter() - started) * 1000)
    return seen


async def look_at_all(images: Sequence[Seen], *, reader: Reader, named: Sequence[str], limit: int, labs_allowed: bool = False) -> list[Seen]:
    """All the images, ``at_once()`` at a time, answered in the order they were sent. ``named`` (the patient's words) counts for a single image only:
    with several images nobody knows which one the words are about."""
    gate, words = asyncio.Semaphore(at_once()), tuple(named) if len(images) == 1 else ()
    return list(await asyncio.gather(*(look_at(seen, reader=reader, named=words, limit=limit, gate=gate, labs_allowed=labs_allowed) for seen in images)))
