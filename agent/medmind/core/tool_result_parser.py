from __future__ import annotations

import ast
import json
from typing import Any

from medmind.entity_ids import from_wire

# A tool answer longer than this is never run through ast.literal_eval (it can exhaust memory or recursion on hostile text);
# JSON, the real wire format, is still parsed.
_LITERAL_EVAL_LIMIT = 200_000


def parse_mcp_result(result: Any) -> Any:
    """A tool result as Python objects, with integer entity ids written as text (medmind.entity_ids)."""
    return from_wire(_parse_content(result))


def _json_or_text(text: Any) -> Any:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError, RecursionError):
        return text


def _parse_content(result: Any) -> Any:
    """
    Convert MCP / LangChain tool content into normal Python objects.

    Parsing is intentionally lossless: unknown or non-text content blocks are preserved rather than silently discarded.
    """
    # LangChain / MCP may stringify the complete result structure.
    if isinstance(result, str):
        if len(result) <= _LITERAL_EVAL_LIMIT:
            try:
                result = ast.literal_eval(result)
            except (ValueError, SyntaxError, MemoryError, RecursionError):
                return _json_or_text(result)
        else:
            return _json_or_text(result)

    # Already-structured objects pass through.
    if not isinstance(result, list):
        return result

    parsed_items: list[Any] = []
    for item in result:
        # Preserve unknown/non-dict values and MCP blocks that are not text.
        if not isinstance(item, dict) or item.get("type") != "text":
            parsed_items.append(item)
            continue

        parsed = _json_or_text(item.get("text", ""))
        # MCP text may itself contain a JSON list.
        if isinstance(parsed, list):
            parsed_items.extend(parsed)
        else:
            parsed_items.append(parsed)

    return parsed_items[0] if len(parsed_items) == 1 else parsed_items
