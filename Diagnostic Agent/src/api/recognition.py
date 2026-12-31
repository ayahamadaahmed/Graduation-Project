"""POST /v1/images/recognize: which examination an image is, before any diagnostic model reads it. Additive: the analysis endpoints are unchanged."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, File, UploadFile
from pydantic import BaseModel

from src.diagnostics.recognition.exam_recognizer import ExamRecognizer, RecognizerInputError, RecognizerUnavailable

logger = logging.getLogger("uvicorn.error")


class RecognizeResponse(BaseModel):
    status: str                                  # recognized | uncertain | unsupported
    exam_type: str | None = None                 # brain_mri | chest_xray | kidney_ct | lab_report
    candidates: list[str]
    scores: dict[str, float]
    latency_ms: float
    recognizer_version: str


async def warm_up_recognition(app: FastAPI) -> None:
    """After the radiology models. A problem here disables recognition only (503 on its endpoint); the analysis endpoints are not affected."""
    recognizer: ExamRecognizer = app.state.exam_recognizer
    try:
        ms = await asyncio.to_thread(recognizer.warm_up)
        logger.info("recognition_warmup_completed ms=%.0f version=%s", ms, recognizer.version)
    except Exception as exc:  # noqa: BLE001
        logger.error("recognition_unavailable error=%s detail=%s", type(exc).__name__, exc if isinstance(exc, RecognizerUnavailable) else "-")


def install(app: FastAPI, *, read_upload: Callable[[UploadFile], Awaitable[tuple[bytes, str]]], write_upload: Callable, remove_upload: Callable, error: Callable) -> None:
    """``read_upload`` and the others: the application's own upload checks and private temporary files, the same as for the analysis endpoints."""
    app.state.exam_recognizer = ExamRecognizer()

    @app.post("/v1/images/recognize", response_model=RecognizeResponse)
    async def recognize_image(file: UploadFile = File(...)) -> RecognizeResponse:
        data, suffix = await read_upload(file)
        path = None
        try:
            path = write_upload(data, suffix)
            found = await asyncio.to_thread(app.state.exam_recognizer.recognize, path)
        except RecognizerInputError as exc:
            raise error(422, "INVALID_DIAGNOSTIC_IMAGE", "The uploaded file is not a readable JPEG or PNG image.", reason="unreadable_by_recognizer") from exc
        except RecognizerUnavailable as exc:
            logger.error("recognition_failed code=RECOGNITION_UNAVAILABLE")
            raise error(503, "RECOGNITION_UNAVAILABLE", "Image recognition is not available.") from exc
        except Exception as exc:  # noqa: BLE001
            logger.error("recognition_failed code=RECOGNITION_FAILED error=%s", type(exc).__name__)
            raise error(500, "RECOGNITION_FAILED", "The image could not be recognised.") from exc
        finally:
            remove_upload(path)
        return RecognizeResponse(status=found.status, exam_type=found.exam_type, candidates=list(found.candidates), scores=found.scores, latency_ms=round(found.latency_ms, 2),
                                 recognizer_version=found.version)
