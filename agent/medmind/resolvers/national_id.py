from __future__ import annotations

import re

from medmind.entity_resolution.normalize import to_ascii_digits


def resolve_national_id(
    value: str | None,
) -> str | None:
    """
    Normalize an Egyptian national ID.

    This performs structural validation only.
    Final validation remains the backend's job.
    """

    if not value:
        return None

    value = to_ascii_digits(value)

    digits = re.sub(
        r"\D",
        "",
        value,
    )

    if len(digits) != 14:
        return None

    return digits