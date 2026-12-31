"""Which examination an image is: brain MRI, chest X-ray, kidney CT, a laboratory report, or none of them.

It runs before any diagnostic model, on this computer only, and shares nothing with them: a small general image network (EfficientNet-Lite0, trained by
Google on ImageNet, Apache-2.0; its weights are used unchanged) describes the picture, and one linear layer trained for this question decides. Both are in
``models/recognition/exam_recognizer.npz`` (about 7 MB). The three diagnostic models are not read, changed or run.

Three answers, never a forced one:

  recognized    one supported type is clearly the most likely and the image looks like the images of that type seen in training
  uncertain     one or two supported types are possible, not clear: the caller asks the patient. A sheet of paper that does not look like a
                laboratory report is always here, never refused: papers look alike at this size, and none may leave the computer on a guess
  unsupported   anything else: a photo, another document, another scan or another part of the body

The scores say how the image compares with the training images. They are not medical evidence.
"""
from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[3]
ARTIFACT = Path("models/recognition/exam_recognizer.npz")
MANIFEST = Path("models/recognition/RECOGNIZER_MANIFEST.json")
IMAGE_SIZE = (224, 224)
# EfficientNet-Lite0: kernel, stride, expansion, channels, repeats of each stage; and the blocks whose output describes the image
STAGES = ((3, 1, 1, 16, 1), (3, 2, 6, 24, 2), (5, 2, 6, 40, 2), (3, 2, 6, 80, 3), (5, 1, 6, 112, 3), (5, 2, 6, 192, 4), (3, 1, 6, 320, 1))
TAPS = (2, 4, 7, 10, 14, 15)
SUPPORTED = ("brain_mri", "chest_xray", "kidney_ct", "lab_report")
PAPER = ("lab_report", "other_document")


class RecognizerUnavailable(RuntimeError):
    """The recogniser's file is missing or is not the registered one. Nothing is guessed without it."""


class RecognizerInputError(ValueError):
    """The image cannot be opened."""


@dataclass(frozen=True)
class Recognition:
    status: str                                              # recognized | uncertain | unsupported
    exam_type: str | None
    candidates: tuple[str, ...]
    scores: dict[str, float] = field(default_factory=dict)
    latency_ms: float = 0.0
    version: str = ""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(path: str | Path) -> np.ndarray:
    """The image as the recogniser reads it: upright, on white where it is transparent, 224 x 224, RGB, 0-255."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(path) as opened:
            image = opened
            if image.mode.startswith("I") or image.mode == "F":                      # a 16-bit scan
                values = np.asarray(image, dtype=np.float32)
                low, high = float(values.min()), float(values.max())
                image = Image.fromarray(((values - low) * (255.0 / max(high - low, 1.0))).astype(np.uint8))
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
            image = ImageOps.exif_transpose(image).convert("RGB")
            return np.asarray(image.resize(IMAGE_SIZE, Image.Resampling.BILINEAR), dtype=np.float32)[None]
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise RecognizerInputError("unreadable image") from exc


def _describe(weights: dict[str, np.ndarray]) -> Any:
    """The network as one TensorFlow function: the mean and the maximum of six layers, and the mean of the last. Batch normalisation is already folded
    into the stored kernels and biases."""
    import tensorflow as tf

    kept = {name: tf.constant(value.astype(np.float32)) for name, value in weights.items()}

    def convolve(x: Any, name: str, stride: int = 1) -> Any:
        return tf.nn.conv2d(x, kept[name + "_k"], stride, "SAME") + kept[name + "_b"]

    @tf.function(input_signature=[tf.TensorSpec([1, *IMAGE_SIZE, 3], tf.float32)])
    def describe(batch: Any) -> Any:
        x, block, layers = tf.nn.relu6(convolve((batch - 127.0) / 128.0, "stem", 2)), 0, []
        for _kernel, first_stride, expansion, _channels, repeats in STAGES:
            for repeat in range(repeats):
                stride, y = first_stride if repeat == 0 else 1, x
                if expansion > 1:
                    y = tf.nn.relu6(convolve(y, f"b{block}_e"))
                y = tf.nn.relu6(tf.nn.depthwise_conv2d(y, kept[f"b{block}_d_k"], [1, stride, stride, 1], "SAME") + kept[f"b{block}_d_b"])
                y = convolve(y, f"b{block}_p")
                x = x + y if stride == 1 and x.shape[-1] == y.shape[-1] else y
                if block in TAPS:
                    layers += [tf.reduce_mean(x, [1, 2]), tf.reduce_max(x, [1, 2])]
                block += 1
        return tf.concat([*layers, tf.reduce_mean(tf.nn.relu6(convolve(x, "head")), [1, 2])], 1)

    return describe


class ExamRecognizer:
    def __init__(self, *, artifact: Path | None = None, manifest: Path | None = None) -> None:
        self.artifact = Path(artifact) if artifact else PROJECT_ROOT / ARTIFACT
        self.manifest = Path(manifest) if manifest else PROJECT_ROOT / MANIFEST
        self.version = ""
        self._head: dict[str, np.ndarray] | None = None
        self._rules: dict[str, Any] = {}
        self._features: Any = None
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self._head is not None and self._features is not None

    def load(self) -> None:
        with self._lock:
            if self.ready:
                return
            try:
                entry = json.loads(self.manifest.read_text(encoding="utf-8"))
                found = _sha256(self.artifact)
            except (OSError, ValueError) as exc:
                raise RecognizerUnavailable("the recogniser's files are missing") from exc
            if found != entry.get("sha256"):
                raise RecognizerUnavailable("the recogniser's file is not the registered one")
            with np.load(self.artifact, allow_pickle=False) as stored:
                network = {name[4:]: stored[name] for name in stored.files if name.startswith("net_")}
                head = {name: stored[name] for name in stored.files if not name.startswith("net_")}
            self._features = _describe(network)
            self._head, self._rules = head, entry["rules"]
            self.version = f"{self.artifact.name}@sha256:{found[:16]}"

    def warm_up(self) -> float:
        started = perf_counter()
        self.load()
        self._features(np.zeros((1, *IMAGE_SIZE, 3), np.float32))
        return (perf_counter() - started) * 1000.0

    def recognize(self, path: str | Path) -> Recognition:
        started = perf_counter()
        self.load()
        batch = prepare(path)
        with self._lock:
            features = np.asarray(self._features(batch), dtype=np.float64)[0]
        return self.decide(features, started)

    def decide(self, features: np.ndarray, started: float | None = None) -> Recognition:
        """From the features to one of the three answers; no TensorFlow here."""
        head, rules = self._head, self._rules
        z = np.clip((features - head["mean"]) / head["scale"], -rules["clip"], rules["clip"])
        logits = z @ head["weights"].T + head["bias"]
        p = np.exp(logits - logits.max())
        p /= p.sum()
        classes = [str(c) for c in head["classes"]]
        scores = {name: float(sum(p[i] for i, c in enumerate(classes) if c == name)) for name in SUPPORTED}
        scores["not_supported"] = float(max(0.0, 1.0 - sum(scores.values())))
        paper = float(sum(p[i] for i, c in enumerate(classes) if c in PAPER))
        far = float(np.linalg.norm((z @ head["projection"].T - head["centers"]) / head["spread"], axis=1)[int(np.argmax([scores[n] for n in SUPPORTED]))])
        best, second = sorted(SUPPORTED, key=lambda n: -scores[n])[:2]
        rule = rules["types"][best]
        likely = scores[best]
        if best == "lab_report" and paper >= rules["paper_sure"] and likely >= rules["lab_share"] * paper and far <= rule["near"]:
            # certainly a sheet of paper; people send lab reports here far more often than other papers, so a fair share is enough
            status, exam_type, candidates = "recognized", best, (best,)
        elif likely >= rule["accept"] and far <= rule["near"]:
            status, exam_type, candidates = "recognized", best, (best,)
        elif likely >= rule["ask"] and far <= rule["far"]:
            status, exam_type = "uncertain", None
            candidates = (best, second) if scores[second] >= rules["second"] else (best,)
        elif paper >= rules["paper"]:
            status, exam_type, candidates = "uncertain", None, ("lab_report",)
        else:
            status, exam_type, candidates = "unsupported", None, ()
        return Recognition(status, exam_type, candidates, {**{k: round(v, 4) for k, v in scores.items()}, "distance": round(far, 3)},
                           0.0 if started is None else (perf_counter() - started) * 1000.0, self.version)
