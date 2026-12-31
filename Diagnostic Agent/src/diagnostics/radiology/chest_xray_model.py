from __future__ import annotations

import hashlib
import json
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
from PIL import Image, UnidentifiedImageError

from .chest_xray_types import (
    ChestXrayClassification,
    ChestXrayResult,
)


IMAGE_SIZE = (384, 384)

# Project root of the Diagnostic Agent (src/diagnostics/radiology/ -> root).
# The default artifact is resolved against it, not against the process's
# working directory, so the API loads the same file wherever it starts.
PROJECT_ROOT = Path(__file__).resolve().parents[3]

# Folder 18 final release: the MediScan EfficientNetB3 pneumonia model
# (formerly served as x-ray.keras from the review folder), relocated
# byte-for-byte; provenance in docs/folder18/CHEST_XRAY_MODEL_CARD.md.
DEFAULT_MODEL_PATH = Path(
    "models/radiology/chest_xray_mediscan_efficientnetb3.keras"
)

# Registry of approved artifacts (file name, SHA-256). The default artifact is
# loaded only when its hash matches the registered one (fail closed).
MODEL_MANIFEST_PATH = Path(
    "models/radiology/MODEL_MANIFEST.json"
)
MANIFEST_KEY = "chest_xray"

MODEL_NAME = "mediscan-efficientnetb3-pneumonia"

# Base version string. After the artifact has been verified and loaded, each
# result reports "<file name>@sha256:<first 16 hex characters>".
MODEL_VERSION = "chest_xray_mediscan_efficientnetb3.keras"

# Sigmoid output = P(pneumonia); strictly greater than this -> pneumonia.
DECISION_THRESHOLD = 0.5


def resolve_project_path(path: str | Path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else PROJECT_ROOT / path


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def registered_sha256(
    model_path: Path,
    manifest_path: Path | None = None,
) -> str | None:
    """SHA-256 registered for this artifact in MODEL_MANIFEST.json, or None."""
    manifest_path = manifest_path or resolve_project_path(MODEL_MANIFEST_PATH)
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entry = manifest["models"][MANIFEST_KEY]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if entry.get("file") != Path(model_path).name:
        return None
    value = str(entry.get("sha256", "")).strip().lower()
    return value or None


class ChestXrayInputError(ValueError):
    """Raised when the supplied Chest X-Ray image cannot be processed."""


class ChestXrayModelError(RuntimeError):
    """Raised when the Chest X-Ray model cannot be loaded or executed."""


class ChestXrayModel:
    """
    MedMind wrapper around the MediScan EfficientNetB3 Chest X-Ray model.

    Input:
        image path

    Processing:
        image
        -> RGB
        -> resize 384x384
        -> float32 raw pixel values 0-255
        -> model inference

    Output:
        ChestXrayResult

    This engine produces a model classification / screening result.
    It does not provide an autonomous clinical diagnosis.
    """

    def __init__(
        self,
        model_path: str | Path | None = None,
        model: Any | None = None,
        expected_sha256: str | None = None,
    ) -> None:
        # model_path=None -> the approved default artifact, resolved against
        # the project root and verified against MODEL_MANIFEST.json.
        # An explicit model_path (evaluation tools) is used as given and is
        # verified only when expected_sha256 is supplied.
        self.uses_default_artifact = model_path is None
        self.model_path = (
            resolve_project_path(DEFAULT_MODEL_PATH)
            if model_path is None
            else Path(model_path)
        )
        self.expected_sha256 = (
            expected_sha256.strip().lower()
            if expected_sha256
            else None
        )
        self.artifact_sha256: str | None = None
        self.model_version = (
            MODEL_VERSION
            if model_path is None
            else self.model_path.name
        )

        # Allows dependency injection in unit tests so the real
        # TensorFlow model does not need to be loaded.
        self._model = model

    def _verify_artifact(self) -> None:
        expected = self.expected_sha256
        if expected is None and self.uses_default_artifact:
            expected = registered_sha256(self.model_path)
            if expected is None:
                raise ChestXrayModelError(
                    "Chest X-Ray model artifact is not registered in "
                    f"{resolve_project_path(MODEL_MANIFEST_PATH)}: "
                    f"{self.model_path.name}"
                )

        actual = file_sha256(self.model_path)

        if expected is not None and actual != expected:
            raise ChestXrayModelError(
                "Chest X-Ray model artifact hash mismatch: "
                f"{self.model_path} has sha256 {actual[:16]}..., "
                f"expected {expected[:16]}..."
            )

        self.artifact_sha256 = actual
        self.model_version = (
            f"{self.model_path.name}@sha256:{actual[:16]}"
        )

    @staticmethod
    def _load_keras_model(path: Path) -> Any:
        import tensorflow as tf

        # compile=False: inference only. The training loss/metrics are not
        # needed and their absence cannot change predictions.
        return tf.keras.models.load_model(
            str(path),
            compile=False,
        )

    def _load_model(self) -> None:
        if self._model is not None:
            return

        if not self.model_path.exists():
            raise ChestXrayModelError(
                f"Chest X-Ray model artifact not found: {self.model_path}"
            )

        if not self.model_path.is_file():
            raise ChestXrayModelError(
                f"Chest X-Ray model path is not a file: {self.model_path}"
            )

        self._verify_artifact()

        try:
            self._model = self._load_keras_model(
                self.model_path
            )

        except Exception as exc:
            raise ChestXrayModelError(
                f"Failed to load Chest X-Ray model: {self.model_path}"
            ) from exc

    @staticmethod
    def _prepare_image(image_path: str | Path) -> np.ndarray:
        path = Path(image_path)

        if not path.exists():
            raise ChestXrayInputError(
                f"Chest X-Ray image not found: {path}"
            )

        if not path.is_file():
            raise ChestXrayInputError(
                f"Chest X-Ray image path is not a file: {path}"
            )

        try:
            with Image.open(path) as image:
                image = image.convert("RGB")
                image = image.resize(IMAGE_SIZE)

                array = np.asarray(
                    image,
                    dtype=np.float32,
                )

        except (UnidentifiedImageError, OSError) as exc:
            raise ChestXrayInputError(
                f"Invalid or unreadable image: {path}"
            ) from exc

        expected_shape = (
            IMAGE_SIZE[1],
            IMAGE_SIZE[0],
            3,
        )

        if array.shape != expected_shape:
            raise ChestXrayInputError(
                "Unexpected image shape after preprocessing: "
                f"{array.shape}. Expected {expected_shape}."
            )

        # IMPORTANT:
        # Do NOT divide by 255.
        # Do NOT call EfficientNet preprocess_input.
        #
        # The exported model already contains its preprocessing.
        return np.expand_dims(array, axis=0)

    @staticmethod
    def _as_probability(raw_value: float) -> float:
        """
        Convert the model output to a probability.

        The verified artifact normally returns a sigmoid probability.
        This fallback safely handles a raw logit if an exported model
        unexpectedly returns one.
        """

        value = float(raw_value)

        if not np.isfinite(value):
            raise ChestXrayModelError(
                "Chest X-Ray model returned a non-finite prediction."
            )

        if 0.0 <= value <= 1.0:
            return value

        # Numerically stable sigmoid fallback.
        if value >= 0:
            return float(
                1.0 / (1.0 + np.exp(-value))
            )

        exp_value = np.exp(value)

        return float(
            exp_value / (1.0 + exp_value)
        )

    def _predict_probability(
        self,
        batch: np.ndarray,
    ) -> tuple[float, float]:
        self._load_model()

        try:
            start = perf_counter()

            prediction = self._model.predict(
                batch,
                verbose=0,
            )

            latency_ms = (
                perf_counter() - start
            ) * 1000.0

        except Exception as exc:
            raise ChestXrayModelError(
                "Chest X-Ray model inference failed."
            ) from exc

        prediction_array = np.asarray(
            prediction,
            dtype=np.float64,
        ).reshape(-1)

        if prediction_array.size != 1:
            raise ChestXrayModelError(
                "Unexpected Chest X-Ray model output shape. "
                f"Expected one sigmoid value, received "
                f"{np.asarray(prediction).shape}."
            )

        pneumonia_probability = self._as_probability(
            prediction_array[0]
        )

        return pneumonia_probability, latency_ms

    def warm_up(self) -> float:
        """
        Load and warm the model before serving real requests.

        The synthetic input is used only to initialize the inference
        runtime. Its prediction is discarded and is never exposed as
        a clinical/model result.

        Returns:
            Warm-up inference latency in milliseconds.
        """

        self._load_model()

        batch = np.zeros(
            (
                1,
                IMAGE_SIZE[1],
                IMAGE_SIZE[0],
                3,
            ),
            dtype=np.float32,
        )

        try:
            start = perf_counter()

            self._model.predict(
                batch,
                verbose=0,
            )

            latency_ms = (
                perf_counter() - start
            ) * 1000.0

        except Exception as exc:
            raise ChestXrayModelError(
                "Chest X-Ray model warm-up failed."
            ) from exc

        return latency_ms

    def predict(
        self,
        image_path: str | Path,
    ) -> ChestXrayResult:
        batch = self._prepare_image(image_path)

        pneumonia_probability, latency_ms = (
            self._predict_probability(batch)
        )

        normal_probability = (
            1.0 - pneumonia_probability
        )

        if pneumonia_probability > DECISION_THRESHOLD:
            classification = (
                ChestXrayClassification.PNEUMONIA
            )
        else:
            classification = (
                ChestXrayClassification.NORMAL
            )

        confidence = max(
            normal_probability,
            pneumonia_probability,
        )

        return ChestXrayResult(
            classification=classification,
            normal_probability=normal_probability,
            pneumonia_probability=pneumonia_probability,
            confidence=confidence,
            inference_latency_ms=latency_ms,
            model_name=MODEL_NAME,
            model_version=self.model_version,
        )