"""Ranks the passages a caller may read against a query. Pure: no database, no audit, no clock.

The store collects the candidates and calls the function made here while its transaction is open, so the read and its audit
record stay together. Rules:

* a stored passage is compared only when it has a vector of THIS embedder's model and size; otherwise it is counted as
  ``not_searchable`` (it was not embedded yet, or by another model) and never guessed at;
* live passages (encounters, laboratory reports) have no stored vector and are embedded here;
* a passage scoring below ``MIN_SCORE`` is not returned: a weak match is no match, and "nothing found" is an honest answer;
* passages from the records named in ``exclude`` are left out of everything, the count included. The note being reviewed is
  excluded from its own history, so the documented past is kept apart from the current consultation;
* the order is score (best first), then the newer date, then the id, so the same history always ranks the same way.
"""

from __future__ import annotations

from typing import Sequence

from medscribe.core.history_embedder import cosine
from medscribe.domain.history import HistorySourceKind
from medscribe.ports.embedding import EmbeddingPort, Vector
from medscribe.ports.history_store import Candidate, Rank, RankOutcome, Ranked

MIN_SCORE = 0.2


def make_rank(
    embedder: EmbeddingPort,
    query_vector: Vector,
    *,
    top_k: int,
    min_score: float = MIN_SCORE,
    exclude: frozenset[tuple[HistorySourceKind, str]] = frozenset(),
) -> Rank:
    def rank(candidates: Sequence[Candidate]) -> RankOutcome:
        kept = [c for c in candidates if (c.source_kind, c.source_ref) not in exclude]
        live = [c for c in kept if c.live]
        live_vectors = embedder.embed([c.text for c in live]) if live else []
        vector_of = {c.passage_id: v for c, v in zip(live, live_vectors)}
        scored: list[Ranked] = []
        not_searchable = 0

        for c in kept:
            if c.live:
                vector = vector_of[c.passage_id]
            elif c.vector is not None and c.vector_model == embedder.model_name and len(c.vector) == embedder.dim:
                vector = c.vector
            else:
                not_searchable += 1
                continue

            score = max(0.0, min(1.0, cosine(query_vector, vector)))

            if score >= min_score:
                scored.append(Ranked(c, round(score, 4)))

        scored.sort(key=lambda r: (-r.score, -(r.candidate.occurred_on.toordinal() if r.candidate.occurred_on else 0), r.candidate.passage_id))

        return RankOutcome(tuple(scored[:top_k]), considered=len(kept), not_searchable=not_searchable)

    return rank
