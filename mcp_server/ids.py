"""Database entity IDs are positive SQL Server ``int`` values (decision D1), the same rule as ``app/core/ids.py``.

The MCP server is a separate process and does not import the backend. A tool accepts an ID as a whole number or as its decimal text
(``12`` or ``"12"``); anything else (an old UUID, ``true``, ``1.5``, zero) is refused BEFORE any request reaches the backend."""
from typing import Annotated, Any

from pydantic import BeforeValidator, Field

MAX_ID = 2_147_483_647


def parse_entity_id(value: Any, name: str = "id") -> int:
    if not isinstance(value, bool):
        if isinstance(value, str):
            text = value.strip()
            if text.isascii() and text.isdigit() and len(text) <= 10:
                value = int(text)
        if isinstance(value, int) and 0 < value <= MAX_ID:
            return value
    raise ValueError(f"{name} must be a positive whole number.")


def _tool_argument(value: Any) -> int:      # one parameter: every pydantic version calls it the same way
    return parse_entity_id(value)


EntityId = Annotated[int, BeforeValidator(_tool_argument), Field(gt=0, le=MAX_ID)]
