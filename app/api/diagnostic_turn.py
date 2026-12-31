"""What the two routes of the diagnostic conversation share: the service's POST /diagnostics/chat and the Global patient chat's image route."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fastapi import UploadFile

from app.core.config import get_settings
from app.schemas.diagnostic_chat import ChatImage
from app.services.diagnostic_chat_service import on
from ai_diagnostics.assistant import Reply
from ai_diagnostics.explanation import title
from ai_diagnostics.pipeline import Image, max_images


def _kind_of(data: bytes, declared: str | None) -> str:
    """What the bytes are, whatever the client called them; the pipeline refuses anything else."""
    return "image/jpeg" if data.startswith(b"\xff\xd8\xff") else "image/png" if data.startswith(b"\x89PNG\r\n\x1a\n") else (declared or "application/octet-stream")[:100]


async def read_images(uploads: Sequence[UploadFile], limit: int) -> list[Image]:
    images: list[Image] = []
    try:
        for upload in uploads[:max_images() + 1]:                          # one more than the limit is enough to say that some were not read
            data = await upload.read(limit + 1) if len(images) < max_images() else b""
            images.append(Image((upload.filename or "").replace("\\", "/").rsplit("/", 1)[-1][:120], _kind_of(data, upload.content_type), data))
    finally:
        for upload in uploads:
            await upload.close()
    return images


def shown_images(said: Reply) -> list[ChatImage]:
    shown = []
    for seen in said.images:
        result = seen.technical.get("result") or {}
        shown.append(ChatImage(number=seen.number, filename=seen.image.filename, status=seen.status, exam_type=seen.exam.exam_type if seen.exam else None,
                               exam_name=title(seen.exam, said.language) if seen.exam else None, recognised_by=seen.route.by if seen.route and seen.status == "explained" else None,
                               same_as=seen.same_as, reason=seen.reason, attachment_id=result.get("attachment_id"), report_id=result.get("report_id")))
    return shown


def technical_details(said: Reply, asked: bool) -> dict[str, Any] | None:
    """For testing: only when the caller asks, the operator turned it on and this is not production."""
    if not asked or not on("DIAGNOSTIC_CHAT_TECHNICAL") or get_settings().app_env.strip().lower() in ("production", "prod"):
        return None
    return {"written_by": said.writer, "timings_ms": said.timings_ms, "images": [{"number": s.number, "status": s.status, **s.technical} for s in said.images]}
