"""Database entity IDs are positive SQL Server ``int`` values (decision D1). Token IDs (``jti``) stay UUIDs."""
from typing import Annotated

from fastapi import Path
from pydantic import Field

MAX_ID = 2_147_483_647

# For request and response bodies.
EntityId = Annotated[int, Field(gt=0, le=MAX_ID)]

# For path parameters.
EntityIdPath = Annotated[int, Path(gt=0, le=MAX_ID)]


def parse_id(value: object) -> int:
    """Read an ID carried as text in a token claim. Anything else (including an old UUID token) raises ValueError."""
    if not isinstance(value, str) or not (value.isascii() and value.isdigit()) or value.startswith("0"):
        raise ValueError("not an entity id")
    number = int(value)
    if number > MAX_ID:
        raise ValueError("not an entity id")
    return number
