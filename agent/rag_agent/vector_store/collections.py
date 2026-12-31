"""Which Qdrant collections this package may write.

* ``medmind_knowledge`` (the legacy collection) and any name not matching ``medmind_kb_v<N>[_suffix]`` are READ-ONLY to this package:
  no upsert, no delete, no recreate. Previous data is preserved by construction, not by convention.
* A versioned collection is created only when it does not exist; an existing one is never recreated or dropped here. Removing a
  whole collection is an operator action outside this code.
"""
from __future__ import annotations

import re

LEGACY_COLLECTIONS = frozenset({"medmind_knowledge"})
VERSIONED_COLLECTION = re.compile(r"^medmind_kb_v[0-9]+(?:_[a-z0-9]+)*$")


class ProtectedCollectionError(PermissionError):
    pass


def check_writable(name: str) -> str:
    if name in LEGACY_COLLECTIONS:
        raise ProtectedCollectionError(f"{name} is the legacy collection; this package never writes to it")
    if not VERSIONED_COLLECTION.match(name or ""):
        raise ProtectedCollectionError(f"{name!r} is not a versioned MedMind collection (medmind_kb_v<N>[_suffix]); refusing to write")
    return name
