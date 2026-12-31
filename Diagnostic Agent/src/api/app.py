from __future__ import annotations

import asyncio
import io
import logging
import os
import tempfile
import threading
import time
import warnings
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter

from fastapi import (
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from pydantic import (
    BaseModel,
    Field,
)

from src.api.recognition import install as install_recognition, warm_up_recognition
from src.diagnostics.radiology.brain_mri_model import BrainMriInputError
from src.diagnostics.radiology.chest_xray_model import ChestXrayInputError
from src.diagnostics.radiology.kidney_ct_model import KidneyCtInputError
from src.diagnostics.radiology.radiology_assessment import (
    RadiologyAssessmentBuilder,
)
from src.diagnostics.radiology.radiology_processor import (
    RadiologyModality,
    RadiologyProcessor,
    UnsupportedRadiologyModalityError,
)
from src.diagnostics.lab_image_extractor import (
    LabExtractionError,
    LabImageExtractor,
    OpenAILabVisionProvider,
    VisionProviderRejected,
    VisionProviderTimeout,
    VisionProviderUnavailable,
    vision_deadline_seconds,
)

from src.diagnostics.pathology_pipeline import (
    PathologyPipeline,
)

from src.diagnostics.pathology_persistence_contract import (
    NoLabResultsError,
    PathologyPersistenceContractBuilder,
    PathologyPersistenceContractError,
    PathologyResultNotPersistableError,
)

logger = logging.getLogger("uvicorn.error")

# ============================================================
# CONFIG
# ============================================================

MAX_IMAGE_BYTES = int(
    os.getenv(
        "DIAGNOSTIC_MAX_IMAGE_BYTES",
        str(10 * 1024 * 1024),
    )
)

DEFAULT_MAX_IMAGE_PIXELS = 40_000_000

SUPPORTED_CONTENT_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
}

# Signatures of the two accepted formats (Folder 19 P1).
_JPEG_SIGNATURE = b"\xff\xd8\xff"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

# Uploaded images are written only into this private folder, with this
# prefix, and deleted after each request. Left-overs from a killed process
# are removed at start-up.
UPLOAD_PREFIX = "medmind_upload_"


def max_image_pixels() -> int:
    try:
        value = int(os.getenv("DIAGNOSTIC_MAX_IMAGE_PIXELS", DEFAULT_MAX_IMAGE_PIXELS))
    except ValueError:
        return DEFAULT_MAX_IMAGE_PIXELS
    return value if value > 0 else DEFAULT_MAX_IMAGE_PIXELS


def upload_dir() -> Path:
    configured = os.getenv("DIAGNOSTIC_UPLOAD_TMP_DIR", "").strip()
    folder = Path(configured) if configured else Path(tempfile.gettempdir()) / "medmind_diagnostic_uploads"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def pathology_enabled() -> bool:
    return os.getenv("DIAGNOSTIC_PATHOLOGY_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}


# ============================================================
# SHARED PROCESSORS
#
# IMPORTANT:
# Load models once per Diagnostic Agent process.
# Do not construct them per request.
# ============================================================

radiology_processor = (
    RadiologyProcessor()
)

radiology_assessment_builder = (
    RadiologyAssessmentBuilder()
)

# One lock per modality: a model runs one request at a time, in a worker
# thread, so the event loop (health checks, other requests) is never blocked.
radiology_locks = {
    modality: threading.Lock()
    for modality in RadiologyModality
}

pathology_pipeline: PathologyPipeline | None = None

pathology_persistence_builder = (
    PathologyPersistenceContractBuilder()
)


def get_pathology_pipeline() -> PathologyPipeline:
    global pathology_pipeline

    if pathology_pipeline is None:
        vision_provider = (
            OpenAILabVisionProvider()
        )

        # No cache here: patient reports are never stored by the API.
        extractor = (
            LabImageExtractor(
                vision_provider
            )
        )

        pathology_pipeline = (
            PathologyPipeline(
                extractor=extractor
            )
        )

    return pathology_pipeline


# ============================================================
# START-UP (lifespan)
# ============================================================

async def warm_up_radiology_models() -> None:
    """
    Warm radiology models once when the Diagnostic Agent starts.

    This avoids the first real patient request paying the
    TensorFlow first-predict initialization cost.
    """

    enabled = (
        os.getenv(
            "DIAGNOSTIC_RADIOLOGY_WARMUP_ENABLED",
            "1",
        )
        .strip()
        .lower()
    )

    if enabled in {
        "0",
        "false",
        "no",
        "off",
    }:
        app.state.radiology_warmup = {
            "enabled": False,
            "timings_ms": {},
            "total_ms": 0.0,
        }

        logger.info(
            "radiology_warmup_skipped enabled=false"
        )

        return

    started_at = perf_counter()

    timings_ms = await asyncio.to_thread(
        radiology_processor.warm_up
    )

    total_ms = (
        perf_counter() - started_at
    ) * 1000.0

    app.state.radiology_warmup = {
        "enabled": True,
        "timings_ms": timings_ms,
        "total_ms": total_ms,
    }

    logger.info(
        (
            "radiology_warmup_completed "
            "total_ms=%.2f "
            "chest_xray_ms=%.2f "
            "brain_mri_ms=%.2f "
            "kidney_ct_ms=%.2f"
        ),
        total_ms,
        timings_ms.get("chest_xray", 0.0),
        timings_ms.get("brain_mri", 0.0),
        timings_ms.get("kidney_ct", 0.0),
    )


def sweep_upload_dir() -> int:
    """Delete images left by a previous process (only our own prefixed files)."""
    removed = 0
    for path in upload_dir().glob(f"{UPLOAD_PREFIX}*"):
        try:
            if path.is_file():
                path.unlink()
                removed += 1
        except OSError:
            logger.warning("upload_sweep_failed file_type=%s", path.suffix)
    if removed:
        logger.info("upload_sweep_removed count=%d", removed)
    return removed


@asynccontextmanager
async def lifespan(_app: FastAPI):
    sweep_upload_dir()
    await warm_up_radiology_models()
    if getattr(app.state, "radiology_warmup", {}).get("enabled"):
        await warm_up_recognition(_app)
    yield


# ============================================================
# APP
# ============================================================

app = FastAPI(
    title="MedMind Diagnostic Agent",
    version="1.0.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def no_store_for_patient_data(request: Request, call_next):
    """Patient results must never be kept by a browser or proxy cache."""
    response = await call_next(request)
    if request.url.path.startswith("/v1/") or request.url.path == "/ready":
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


# ============================================================
# RESPONSE SCHEMA
# ============================================================

class RadiologyAnalyzeResponse(
    BaseModel
):
    modality: str
    classification: str
    probabilities: dict[
        str,
        float,
    ]
    confidence: float = Field(
        ge=0.0,
        le=1.0,
    )
    inference_latency_ms: float = Field(
        ge=0.0,
    )
    model_name: str
    model_version: str
    limitations: list[str]


class PathologyResultResponse(
    BaseModel
):
    result_index: int = Field(
        ge=0,
    )
    panel: str | None = None
    raw_name: str
    canonical_name: str | None = None
    value: float | None = None
    unit: str | None = None
    reference_min: float | None = None
    reference_max: float | None = None
    reference_text: str | None = None
    flag: str
    mapping_status: str


class PathologyAnalyzeResponse(
    BaseModel
):
    schema_version: str
    document_type: str | None = None
    unreadable_fields: list[str]
    results: list[
        PathologyResultResponse
    ]


# ============================================================
# HELPERS
# ============================================================

def _error(status_code: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message, **extra},
    )


def _where(exc: BaseException | None) -> str:
    """file:line where an exception was raised; never its message (it could hold patient data)."""
    tb = exc.__traceback__ if exc is not None else None
    if tb is None:
        return "-"
    while tb.tb_next is not None:
        tb = tb.tb_next
    return f"{Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}"


def _log_failure(endpoint: str, code: str, exc: BaseException | None = None, unexpected: bool = False) -> None:
    """Error code, exception type and location only: never values, names, images or provider text."""
    name = type(exc).__name__ if exc is not None else "-"
    if unexpected:
        logger.error("%s_failed code=%s error=%s at=%s", endpoint, code, name, _where(exc))
    else:
        logger.warning("%s_failed code=%s error=%s", endpoint, code, name)


def _invalid_image(reason: str) -> HTTPException:
    return _error(
        422,
        "INVALID_DIAGNOSTIC_IMAGE",
        "The uploaded file is not a readable JPEG or PNG image.",
        reason=reason,
    )


def validate_image_bytes(data: bytes, declared_suffix: str) -> str:
    """
    Folder 19 P1: the bytes must really be the declared JPEG or PNG, decode
    completely, and stay under the pixel limit. Returns the file suffix.
    Raises HTTPException 422 INVALID_DIAGNOSTIC_IMAGE (with a reason code).
    """
    from PIL import Image, UnidentifiedImageError

    if data.startswith(_JPEG_SIGNATURE):
        detected = ".jpg"
    elif data.startswith(_PNG_SIGNATURE):
        detected = ".png"
    else:
        raise _invalid_image("not_jpeg_or_png")

    if detected != declared_suffix:
        raise _invalid_image("declared_type_mismatch")

    limit = max_image_pixels()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
                if width < 1 or height < 1:
                    raise _invalid_image("empty_dimensions")
                if width * height > limit:
                    raise _invalid_image("too_many_pixels")
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                image.load()
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError,
            Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise _invalid_image("corrupt_image") from None

    return detected


async def read_upload(file: UploadFile) -> tuple[bytes, str]:
    """Content type, size, emptiness, then the real bytes. Returns (data, suffix)."""
    content_type = (
        file.content_type
        or ""
    ).strip().lower()

    suffix = SUPPORTED_CONTENT_TYPES.get(content_type)

    if suffix is None:
        raise _error(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            "UNSUPPORTED_DIAGNOSTIC_FILE_TYPE",
            "Only JPEG and PNG images are supported.",
        )

    try:
        data = await file.read(
            MAX_IMAGE_BYTES + 1
        )
    finally:
        await file.close()

    if len(data) > MAX_IMAGE_BYTES:
        raise _error(
            status.HTTP_413_CONTENT_TOO_LARGE,
            "DIAGNOSTIC_FILE_TOO_LARGE",
            "The diagnostic image exceeds the allowed upload size.",
        )

    if not data:
        raise _error(
            status.HTTP_400_BAD_REQUEST,
            "EMPTY_DIAGNOSTIC_FILE",
            "The uploaded diagnostic image is empty.",
        )

    suffix = await asyncio.to_thread(validate_image_bytes, data, suffix)
    return data, suffix


def write_upload(data: bytes, suffix: str) -> Path:
    with tempfile.NamedTemporaryFile(
        dir=upload_dir(),
        prefix=UPLOAD_PREFIX,
        suffix=suffix,
        delete=False,
    ) as temp_file:
        temp_file.write(data)
        return Path(temp_file.name)


def remove_upload(path: Path | None) -> None:
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("upload_cleanup_failed file_type=%s", path.suffix)


# ============================================================
# HEALTH AND READINESS
# ============================================================

@app.get(
    "/health",
)
async def health():
    return {
        "status": "ok",
        "service":
            "medmind-diagnostic-agent",
    }


@app.get(
    "/ready",
)
async def ready():
    """
    Additive readiness check (Folder 19 P1): ready when all three radiology
    models are loaded from their registered, hash-verified files. Reports
    whether pathology is configured (a boolean, never the key).
    """
    models = {}
    for modality, attribute in (("chest_xray", "chest_xray_model"), ("brain_mri", "brain_mri_model"),
                                ("kidney_ct", "kidney_ct_model")):
        wrapper = getattr(radiology_processor, attribute, None)
        sha = getattr(wrapper, "artifact_sha256", None)
        models[modality] = {
            "loaded": getattr(wrapper, "_model", None) is not None,
            "sha256_verified": bool(sha),
            "model_version": getattr(wrapper, "model_version", None),
        }
    radiology_ready = all(m["loaded"] and m["sha256_verified"] for m in models.values())
    body = {
        "status": "ready" if radiology_ready else "not_ready",
        "radiology": {
            "warmup": getattr(app.state, "radiology_warmup", None),
            "models": models,
        },
        "recognition": {
            "loaded": app.state.exam_recognizer.ready,
            "version": app.state.exam_recognizer.version or None,
        },
        "pathology": {
            "enabled": pathology_enabled(),
            "configured": bool(os.getenv("OPENAI_API_KEY"))
            and bool(os.getenv("OPENAI_VISION_MODEL") or os.getenv("OPENAI_MODEL")),
            "vision_deadline_seconds": vision_deadline_seconds(),
        },
    }
    return JSONResponse(body, status_code=200 if radiology_ready else 503)


# ============================================================
# RADIOLOGY
# ============================================================

def _run_radiology(image_path: Path, modality: RadiologyModality):
    """Runs in a worker thread; one request per model at a time."""
    with radiology_locks[modality]:
        processing = radiology_processor.process(
            image_path=image_path,
            modality=modality,
        )
        return radiology_assessment_builder.build(
            processing
        )


@app.post(
    "/v1/radiology/analyze",
    response_model=RadiologyAnalyzeResponse,
    status_code=status.HTTP_200_OK,
)
async def analyze_radiology(
    modality: str = Form(
        ...,
    ),
    file: UploadFile = File(
        ...,
    ),
) -> RadiologyAnalyzeResponse:
    # --------------------------------------------------------
    # Explicit modality only.
    # --------------------------------------------------------
    try:
        normalized_modality = RadiologyModality(
            modality.strip().lower()
        )
    except ValueError as exc:
        raise _error(
            status.HTTP_400_BAD_REQUEST,
            "UNSUPPORTED_RADIOLOGY_MODALITY",
            "Supported modalities are chest_xray, brain_mri, kidney_ct.",
        ) from exc

    data, suffix = await read_upload(file)

    # --------------------------------------------------------
    # Temporary local file: model interfaces accept image paths.
    # It belongs only to this request and is always deleted.
    # --------------------------------------------------------
    temp_path: Path | None = None

    try:
        temp_path = write_upload(data, suffix)

        assessment = await asyncio.to_thread(
            _run_radiology,
            temp_path,
            normalized_modality,
        )

    except UnsupportedRadiologyModalityError as exc:
        _log_failure("radiology", "UNSUPPORTED_RADIOLOGY_MODALITY", exc)
        raise _error(
            status.HTTP_400_BAD_REQUEST,
            "UNSUPPORTED_RADIOLOGY_MODALITY",
            "Unsupported radiology modality.",
        ) from exc

    except (BrainMriInputError, ChestXrayInputError, KidneyCtInputError) as exc:
        _log_failure("radiology", "INVALID_DIAGNOSTIC_IMAGE", exc)
        raise _invalid_image("unreadable_by_model") from exc

    except HTTPException:
        raise

    except Exception as exc:
        _log_failure("radiology", "RADIOLOGY_ANALYSIS_FAILED", exc, unexpected=True)
        raise _error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "RADIOLOGY_ANALYSIS_FAILED",
            "Radiology analysis could not be completed.",
        ) from exc

    finally:
        remove_upload(temp_path)

    return RadiologyAnalyzeResponse(
        modality=assessment.modality.value,
        classification=assessment.classification,
        probabilities=assessment.probabilities,
        confidence=assessment.confidence,
        inference_latency_ms=assessment.inference_latency_ms,
        model_name=assessment.model_name,
        model_version=assessment.model_version,
        limitations=list(assessment.limitations),
    )


# ============================================================
# PATHOLOGY
# ============================================================

def _cleanup_when_done(task: asyncio.Future, path: Path) -> None:
    """After a timeout the worker may still read the file: delete it when it ends."""
    def done(finished: asyncio.Future) -> None:
        if not finished.cancelled():
            finished.exception()          # retrieved, so it is not reported as "never retrieved"
        remove_upload(path)

    task.add_done_callback(done)


@app.post(
    "/v1/pathology/analyze",
    response_model=PathologyAnalyzeResponse,
    status_code=status.HTTP_200_OK,
)
async def analyze_pathology(
    file: UploadFile = File(
        ...,
    ),
) -> PathologyAnalyzeResponse:
    data, suffix = await read_upload(file)

    if not pathology_enabled():
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "PATHOLOGY_SERVICE_DISABLED",
            "The pathology analysis service is disabled.",
        )

    temp_path: Path | None = None
    owns_file = True

    try:
        try:
            pipeline = get_pathology_pipeline()
        except RuntimeError as exc:
            _log_failure("pathology", "PATHOLOGY_SERVICE_NOT_CONFIGURED", exc)
            raise _error(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "PATHOLOGY_SERVICE_NOT_CONFIGURED",
                "The pathology analysis service is not configured.",
            ) from exc

        temp_path = write_upload(data, suffix)

        # One deadline for extraction, retries and processing (decision 3).
        deadline = vision_deadline_seconds()
        started = time.monotonic()
        task = asyncio.ensure_future(asyncio.to_thread(pipeline.run, temp_path))
        try:
            pipeline_result = await asyncio.wait_for(asyncio.shield(task), timeout=deadline)
        except asyncio.TimeoutError as exc:
            owns_file = False
            _cleanup_when_done(task, temp_path)
            _log_failure("pathology", "PATHOLOGY_PROVIDER_TIMEOUT", exc)
            raise _error(
                status.HTTP_504_GATEWAY_TIMEOUT,
                "PATHOLOGY_PROVIDER_TIMEOUT",
                "The pathology image could not be analyzed within the time limit.",
                deadline_seconds=deadline,
            ) from exc

        persistence_result = (
            pathology_persistence_builder
            .build(
                report=pipeline_result.extracted_report,
                processing=pipeline_result.processing,
            )
        )

        logger.info("pathology_completed results=%d elapsed_ms=%.0f",
                    len(persistence_result.results), (time.monotonic() - started) * 1000.0)

        return PathologyAnalyzeResponse(
            schema_version=persistence_result.schema_version,
            document_type=persistence_result.document_type,
            unreadable_fields=persistence_result.unreadable_fields,
            results=persistence_result.results,
        )

    except HTTPException:
        raise

    except VisionProviderTimeout as exc:
        _log_failure("pathology", "PATHOLOGY_PROVIDER_TIMEOUT", exc)
        raise _error(
            status.HTTP_504_GATEWAY_TIMEOUT,
            "PATHOLOGY_PROVIDER_TIMEOUT",
            "The pathology image could not be analyzed within the time limit.",
            deadline_seconds=vision_deadline_seconds(),
        ) from exc

    except VisionProviderUnavailable as exc:
        _log_failure("pathology", "PATHOLOGY_PROVIDER_UNAVAILABLE", exc)
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "PATHOLOGY_PROVIDER_UNAVAILABLE",
            "The pathology vision service is not available right now.",
        ) from exc

    except VisionProviderRejected as exc:
        _log_failure("pathology", "PATHOLOGY_PROVIDER_ERROR", exc)
        raise _error(
            status.HTTP_502_BAD_GATEWAY,
            "PATHOLOGY_PROVIDER_ERROR",
            "The pathology vision service rejected the request.",
        ) from exc

    except LabExtractionError as exc:
        _log_failure("pathology", "PATHOLOGY_EXTRACTION_INVALID", exc)
        raise _error(
            status.HTTP_502_BAD_GATEWAY,
            "PATHOLOGY_EXTRACTION_INVALID",
            "The pathology vision service returned an invalid extraction.",
        ) from exc

    except NoLabResultsError as exc:
        # Folder 19 P0: nothing the Backend could store.
        _log_failure("pathology", "NO_LAB_RESULTS_FOUND", exc)
        raise _error(
            422,
            "NO_LAB_RESULTS_FOUND",
            "No laboratory results could be read from the image.",
        ) from exc

    except PathologyResultNotPersistableError as exc:
        # Folder 19 P0: rejected, never truncated. The problems list
        # names result index, field and reason only (no clinical data).
        _log_failure("pathology", "PATHOLOGY_RESULT_NOT_PERSISTABLE", exc)
        raise _error(
            422,
            "PATHOLOGY_RESULT_NOT_PERSISTABLE",
            "The extracted result cannot be stored without changing it.",
            problems=exc.problems,
        ) from exc

    except PathologyPersistenceContractError as exc:
        _log_failure("pathology", "PATHOLOGY_CONTRACT_ERROR", exc, unexpected=True)
        raise _error(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "PATHOLOGY_CONTRACT_ERROR",
            "The pathology result could not be prepared safely.",
        ) from exc

    except Exception as exc:
        _log_failure("pathology", "PATHOLOGY_ANALYSIS_FAILED", exc, unexpected=True)
        raise _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "PATHOLOGY_ANALYSIS_FAILED",
            "The pathology image could not be analyzed right now.",
        ) from exc

    finally:
        if owns_file:
            remove_upload(temp_path)


# ============================================================
# RECOGNITION: which examination an image is (2026-12-26)
# ============================================================

install_recognition(
    app,
    read_upload=read_upload,
    write_upload=write_upload,
    remove_upload=remove_upload,
    error=_error,
)
