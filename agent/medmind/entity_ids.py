"""Entity ids of the integration database: positive whole numbers (MedMind_1213), no longer UUIDs.

The MCP server and the backend take and return integers. Inside the agent an entity id is kept as the decimal TEXT of that number,
because the conversation state, the patient-choice matching and the reply code all compare ids as text. The conversion happens in
two places only:

  * ``from_wire``: every tool result, as it enters the agent (integer id -> text);
  * ``to_wire``: every tool argument, as it leaves the agent (text -> integer).

``EntityId`` is the field type for models that carry a database id: it accepts an integer or its digit text and refuses anything else
(a UUID, a decimal, zero, a boolean). Opaque values the agent or the backend makes up (session ids, ticket ids, option ids,
idempotency keys, credentials, appointment references) are NOT entity ids and are never converted here.

A verification challenge id IS a database id for the MCP server. It arrives as text through ``from_wire`` and goes back as that text, which
the MCP tool accepts, so ``to_wire`` does not list it.
"""
from __future__ import annotations

from typing import Annotated, Any

from pydantic import BeforeValidator

MAX_ID = 2_147_483_647

# tool arguments that name a database row
_ARGUMENTS = frozenset({"provider_id", "branch_id", "doctor_id", "service_id", "specialty_id", "slot_id", "lab_slot_id", "new_slot_id",
                        "patient_id"})
_LIST_ARGUMENTS = frozenset({"service_ids"})


def entity_id(value: Any) -> str:
    """The canonical text of one entity id; ValueError for anything that is not a positive whole number."""
    if isinstance(value, bool):
        raise ValueError("An entity id must be a positive whole number.")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
        number = int(value.strip())
    else:
        raise ValueError("An entity id must be a positive whole number.")
    if not 0 < number <= MAX_ID:
        raise ValueError("An entity id must be a positive whole number.")
    return str(number)


def _validate(value: Any) -> str:
    return entity_id(value)


EntityId = Annotated[str, BeforeValidator(_validate)]


def is_entity_id(value: Any) -> bool:
    try:
        entity_id(value)
    except ValueError:
        return False
    return True


def _is_id_key(key: Any) -> bool:
    return isinstance(key, str) and (key == "id" or key.endswith("_id") or key.endswith("_ids"))


def _as_text(value: Any) -> Any:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return value


def from_wire(value: Any) -> Any:
    """A tool result with every integer id written as text. Only keys named ``id``, ``*_id`` or ``*_ids`` are touched."""
    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for key, item in value.items():
            if _is_id_key(key) and isinstance(item, (list, tuple)):
                out[key] = [_as_text(x) if not isinstance(x, (dict, list)) else from_wire(x) for x in item]
            elif _is_id_key(key):
                out[key] = _as_text(item) if not isinstance(item, (dict, list)) else from_wire(item)
            else:
                out[key] = from_wire(item)
        return out
    if isinstance(value, list):
        return [from_wire(item) for item in value]
    return value


def _wire_id(value: Any) -> Any:
    """The integer the MCP server expects. A value that is not an id is sent unchanged, so the server can refuse it."""
    return int(entity_id(value)) if is_entity_id(value) else value


def to_wire(arguments: dict[str, Any]) -> dict[str, Any]:
    """Tool arguments with entity ids as integers."""
    out = dict(arguments)
    for key, value in arguments.items():
        if value is None:
            continue
        if key in _ARGUMENTS:
            out[key] = _wire_id(value)
        elif key in _LIST_ARGUMENTS and isinstance(value, (list, tuple)):
            out[key] = [_wire_id(x) for x in value]
    return out
