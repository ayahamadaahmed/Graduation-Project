"""Interface to the model that turns a text into a vector.

Rules for every implementation:

* ``embed`` runs while a database transaction is open (retrieval ranks inside it, so the read and its audit record stay together):
  it must be fast and local. An implementation that calls a remote service must precompute outside the transaction and is not
  supported by this port as it stands.
* nothing that identifies a patient may leave the process unless the integration has been explicitly approved and protected.
  The implementation shipped today (``HashingEmbedder``) is local and sends nothing anywhere;
* the same text always gives the same vector for the same ``model_name``; every vector has ``dim`` numbers, is finite, and has
  length 1 (or is all zeros when the text has nothing to compare). Vectors of different models are never compared.
"""

from __future__ import annotations

from typing import Protocol, Sequence

Vector = tuple[float, ...]


class EmbeddingPort(Protocol):

    @property
    def model_name(self) -> str:
        ...

    @property
    def dim(self) -> int:
        ...

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        ...
