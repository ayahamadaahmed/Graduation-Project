"""One thing the agent may do in this turn. Component 7: the semantic router that chose a few of them for the planner is gone (a local
embedding model, loaded at every start): the one planner prompt names every kind of request, and the tenant policy decides what this
provider allows (understanding/tenant_policy.py)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CapabilityMatch:
    name: str
    domain: str
    score: float = 0.0
    matched_text: str = ""
