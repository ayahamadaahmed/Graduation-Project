from __future__ import annotations

import hashlib
import json
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
from PIL import Image, UnidentifiedImageError

from .brain_mri_types import (
    BrainMriClassification,
    BrainMriResult,
)


IMAGE_SIZE = (224, 224)

# Project root of the Diagnostic Agent (src/diagnostics/radiology/ -> root).
# The default artifact is resolved against it, not against the process's
# working directory, so the API loads the same file wherever it starts.
PROJECT_ROOT = Path(__file__).resolve().parents[3]

# Folder 18 Part 5: MedMind Brain MRI V2 is the single active Brain MRI model.
# (EfficientNetB0, ImageNet initialisation, 224x224 RGB raw 0-255, trained on
# the deduplicated, grouped V2 split; see docs/folder18/BRAIN_MRI_V2_MODEL_CARD.md.)
DEFAULT_MODEL_PATH = Path(
    "models/radiology/medmind_brain_mri_model_v2.keras"
)

# Registry of approved artifacts (file name, SHA-256). The default artifact is
# loaded only when its hash matches the registered one (fail closed).
MODEL_MANIFEST_PATH = Path(
    "models/radiology/MODEL_MANIFEST.json"
)
MANIFEST_KEY = "brain_mri"

MODEL_NAME = "medmind-brain-mri-efficientnetb0-v2"

# Base version string. After the artifact has been verified and loaded, each
# result reports "<file name>@sha256:<first 16 hex characters>" so a stored
# result identifies the exact weights that produced it.
MODEL_VERSION = "medmind_brain_mri_model_v2.keras"


CLASS_ORDER = (
    BrainMriClassification.GLIOMA,
    BrainMriClassification.MENINGIOMA,
    BrainMriClassification.NO_TUMOR,
    BrainMriClassification.PITUITARY,
)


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


class BrainMriInputError(ValueError):
    """Raised when the supplied Brain MRI image cannot be processed."""


class BrainMriModelError(RuntimeError):
    """Raised when the Brain MRI model cannot be loaded or executed."""


class BrainMriModel:
    """
    MedMind wrapper around the MedMind Brain MRI V2 model (EfficientNetB0).

    Input:
        image path

    Processing:
        image
        -> RGB
        -> resize 224x224
        -> float32 raw pixel values 0-255
        -> model inference

    Output:
        BrainMriResult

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

        # Dependency injection allows unit tests to use a fake model
        # without loading TensorFlow or the real model artifact.
        self._model = model

    def _verify_artifact(self) -> None:
        expected = self.expected_sha256
        if expected is None and self.uses_default_artifact:
            expected = registered_sha256(self.model_path)
            if expected is None:
                raise BrainMriModelError(
                    "Brain MRI model artifact is not registered in "
                    f"{resolve_project_path(MODEL_MANIFEST_PATH)}: "
                    f"{self.model_path.name}"
                )

        actual = file_sha256(self.model_path)

        if expected is not None and actual != expected:
            raise BrainMriModelError(
                "Brain MRI model artifact hash mismatch: "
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

        return tf.keras.models.load_model(
            str(path),
            compile=False,
        )

    def _load_model(self) -> None:
        if self._model is not None:
            return

        if not self.model_path.exists():
            raise BrainMriModelError(
                f"Brain MRI model artifact not found: {self.model_path}"
            )

        if not self.model_path.is_file():
            raise BrainMriModelError(
                f"Brain MRI model path is not a file: {self.model_path}"
            )

        self._verify_artifact()

        try:
            self._model = self._load_keras_model(
                self.model_path
            )

        except Exception as exc:
            raise BrainMriModelError(
                f"Failed to load Brain MRI model: {self.model_path}"
            ) from exc

    @staticmethod
    def _prepare_image(
        image_path: str | Path,
    ) -> np.ndarray:
        path = Path(image_path)

        if not path.exists():
            raise BrainMriInputError(
                f"Brain MRI image not found: {path}"
            )

        if not path.is_file():
            raise BrainMriInputError(
                f"Brain MRI image path is not a file: {path}"
            )

        try:
            with Image.open(path) as image:
                image = image.convert("RGB")
                image = image.resize(
                    IMAGE_SIZE,
                    resample=Image.Resampling.NEAREST,
                )

                array = np.asarray(
                    image,
                    dtype=np.float32,
                )

        except (UnidentifiedImageError, OSError) as exc:
            raise BrainMriInputError(
                f"Invalid or unreadable image: {path}"
            ) from exc

        expected_shape = (
            IMAGE_SIZE[1],
            IMAGE_SIZE[0],
            3,
        )

        if array.shape != expected_shape:
            raise BrainMriInputError(
                "Unexpected image shape after preprocessing: "
                f"{array.shape}. Expected {expected_shape}."
            )

        # IMPORTANT:
        # Keep raw pixel values in the 0-255 range.
        #
        # Do NOT divide by 255.
        # Do NOT call EfficientNet preprocess_input.
        #
        # The trained EfficientNetB0 artifact contains its
        # preprocessing layers internally.
        return np.expand_dims(
            array,
            axis=0,
        )

    @staticmethod
    def _validate_probabilities(
        prediction: Any,
    ) -> np.ndarray:
        probabilities = np.asarray(
            prediction,
            dtype=np.float64,
        ).reshape(-1)

        if probabilities.size != len(CLASS_ORDER):
            raise BrainMriModelError(
                "Unexpected Brain MRI model output shape. "
                f"Expected {len(CLASS_ORDER)} probabilities, "
                f"received {np.asarray(prediction).shape}."
            )

        if not np.all(
            np.isfinite(probabilities)
        ):
            raise BrainMriModelError(
                "Brain MRI model returned non-finite probabilities."
            )

        if np.any(probabilities < 0.0) or np.any(
            probabilities > 1.0
        ):
            raise BrainMriModelError(
                "Brain MRI model returned probabilities "
                "outside the 0-1 range."
            )

        probability_sum = float(
            probabilities.sum()
        )

        if not np.isclose(
            probability_sum,
            1.0,
            atol=1e-4,
        ):
            raise BrainMriModelError(
                "Brain MRI model probabilities must sum to 1.0. "
                f"Received sum={probability_sum:.6f}."
            )

        return probabilities

    def _predict_probabilities(
        self,
        batch: np.ndarray,
    ) -> tuple[np.ndarray, float]:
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
            raise BrainMriModelError(
                "Brain MRI model inference failed."
            ) from exc

        probabilities = (
            self._validate_probabilities(
                prediction
            )
        )

        return probabilities, latency_ms

    def warm_up(self) -> float:
        """
        Load and warm the model before serving real requests.

        The synthetic input is only used to initialize the
        inference runtime. Its output is discarded.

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
            raise BrainMriModelError(
                "Brain MRI model warm-up failed."
            ) from exc

        return latency_ms

    def predict(
        self,
        image_path: str | Path,
    ) -> BrainMriResult:
        batch = self._prepare_image(
            image_path
        )

        probabilities, latency_ms = (
            self._predict_probabilities(
                batch
            )
        )

        predicted_index = int(
            np.argmax(probabilities)
        )

        classification = CLASS_ORDER[
            predicted_index
        ]

        confidence = float(
            probabilities[predicted_index]
        )

        return BrainMriResult(
            classification=classification,

            glioma_probability=float(
                probabilities[0]
            ),

            meningioma_probability=float(
                probabilities[1]
            ),

            notumor_probability=float(
                probabilities[2]
            ),

            pituitary_probability=float(
                probabilities[3]
            ),

            confidence=confidence,
            inference_latency_ms=latency_ms,

            model_name=MODEL_NAME,
            model_version=self.model_version,
        )