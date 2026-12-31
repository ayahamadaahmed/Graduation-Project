"""Template sources: a folder of JSON files (one per specialty), and a plain list for tests.

The folder is read and checked completely when the source is made. One bad file is an error that names the file and the rule, and no template is
offered at all (a half-loaded set could silently drop the specialty a doctor needs). Error messages never repeat the content of a file.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from medscribe.domain.specialty_template import SpecialtyTemplate

MAX_FILES = 50
MAX_FILE_BYTES = 64 * 1024
SHIPPED_DIRECTORY = Path(__file__).resolve().parent.parent / "templates" / "specialty"


class TemplateFileError(ValueError):
    """A template file that cannot be used. ``str()`` names the file and the rule that failed, never the content."""


def _rules_of(exc: ValidationError) -> str:
    seen = []

    for error in exc.errors(include_input=False, include_url=False, include_context=False):
        where = ".".join(str(p) for p in error["loc"]) or "(file)"
        seen.append(f"{where}: {error['msg']}")

    return "; ".join(seen[:5])


def load_template_file(path: Path) -> SpecialtyTemplate:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise TemplateFileError(f"{path.name}: the file is larger than {MAX_FILE_BYTES} bytes")

    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise TemplateFileError(f"{path.name}: the file is not valid UTF-8 JSON") from None

    if not isinstance(data, dict):
        raise TemplateFileError(f"{path.name}: the file must hold one JSON object")

    try:
        template = SpecialtyTemplate.model_validate(data)
    except ValidationError as exc:
        raise TemplateFileError(f"{path.name}: {_rules_of(exc)}") from None

    if path.stem != template.specialty:
        raise TemplateFileError(f"{path.name}: the file name must be the specialty code")

    return template


class FileSpecialtyTemplates:
    """Every ``*.json`` file of a folder, checked now."""

    def __init__(self, directory: Path = SHIPPED_DIRECTORY) -> None:
        directory = Path(directory)

        if not directory.is_dir():
            raise TemplateFileError("the template folder does not exist")

        paths = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() == ".json")

        if len(paths) > MAX_FILES:
            raise TemplateFileError(f"the folder holds more than {MAX_FILES} template files")

        self._templates = [load_template_file(p) for p in paths]

    def all(self) -> list[SpecialtyTemplate]:
        return list(self._templates)


class StaticSpecialtyTemplates:
    """Templates given directly (tests, or a deployment that builds them itself). One per specialty."""

    def __init__(self, templates: list[SpecialtyTemplate]) -> None:
        codes = [t.specialty for t in templates]

        if len(set(codes)) != len(codes):
            raise TemplateFileError("two templates for the same specialty")

        self._templates = list(templates)

    def all(self) -> list[SpecialtyTemplate]:
        return list(self._templates)
