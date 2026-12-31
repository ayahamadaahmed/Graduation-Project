from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from src.diagnostics import lab_image_extractor
from src.diagnostics.lab_image_extractor import (
    ExtractedLabReport,
    ExtractedLabValue,
)

# The Diagnostic Agent folder (src/diagnostics/ -> project root).
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class LabExtractionCacheError(ValueError):
    """The cache was configured in a way that could keep patient data in the project."""


def extraction_signature(extractor) -> str:
    """
    Folder 19 P3 (D14): what decides the extraction besides the image - the vision model, the prompt, the JSON schema
    and the local parser. A cached result is reused only while all four are the same.
    """
    provider = getattr(extractor, "provider", None)
    parts = {
        "model": getattr(provider, "model_name", None) or getattr(extractor, "model_name", None),
        "prompt": getattr(lab_image_extractor, "LAB_EXTRACTION_PROMPT", ""),
        "schema": getattr(lab_image_extractor, "LAB_EXTRACTION_SCHEMA", None),
        "extractor": type(extractor).__name__,
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()


class CachedLabImageExtractor:
    """
    Wraps a lab image extractor and caches its structured output (scripts only; the API never caches).

    Folder 19 P3 (D14):
    - the key covers the image, the vision model, the prompt, the schema and the extractor, so a new model or
      prompt never returns an old answer;
    - an empty extraction (no results) is never cached;
    - the cache folder must be OUTSIDE the project: it holds extracted report values.
    """

    def __init__(
        self,
        extractor,
        cache_dir: str | Path,
        cache_namespace: str = "lab-extraction-v2",
        signature: str | None = None,
        project_root: str | Path | None = None,
    ):
        self.extractor = extractor

        self.cache_dir = Path(cache_dir).resolve()

        root = Path(project_root).resolve() if project_root is not None else PROJECT_ROOT
        if self.cache_dir == root or root in self.cache_dir.parents:
            raise LabExtractionCacheError(
                "The lab extraction cache must be outside the project folder "
                "(it holds extracted report values)."
            )

        self.cache_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.cache_namespace = (
            cache_namespace
        )

        self.signature = (
            signature
            if signature is not None
            else extraction_signature(extractor)
        )

    def extract(
        self,
        image_path: str | Path,
    ) -> ExtractedLabReport:

        path = Path(image_path)

        if not path.exists():
            raise FileNotFoundError(
                f"Image not found: {path}"
            )

        image_bytes = path.read_bytes()

        cache_key = self._build_cache_key(
            image_bytes
        )

        cache_file = (
            self.cache_dir
            / f"{cache_key}.json"
        )

        if cache_file.exists():
            return self._load(
                cache_file
            )

        report = self.extractor.extract(
            path
        )

        if report.results:
            self._save(
                cache_file,
                report,
            )

        return report

    def _build_cache_key(
        self,
        image_bytes: bytes,
    ) -> str:

        hasher = hashlib.sha256()

        for part in (self.cache_namespace, self.signature):
            hasher.update(part.encode("utf-8"))
            hasher.update(b"\0")

        hasher.update(
            image_bytes
        )

        return hasher.hexdigest()

    @staticmethod
    def _save(
        path: Path,
        report: ExtractedLabReport,
    ) -> None:

        payload = {
            "document_type": (
                report.document_type
            ),
            "results": [
                asdict(result)
                for result in report.results
            ],
            "unreadable_fields": (
                report.unreadable_fields
            ),
        }

        temp_path = path.with_suffix(
            ".tmp"
        )

        temp_path.write_text(
            json.dumps(
                payload,
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        temp_path.replace(path)

    @staticmethod
    def _load(
        path: Path,
    ) -> ExtractedLabReport:

        payload = json.loads(
            path.read_text(
                encoding="utf-8"
            )
        )

        return ExtractedLabReport(
            document_type=payload.get(
                "document_type"
            ),
            results=[
                ExtractedLabValue(
                    **item
                )
                for item in payload.get(
                    "results",
                    [],
                )
            ],
            unreadable_fields=payload.get(
                "unreadable_fields",
                [],
            ),
        )
