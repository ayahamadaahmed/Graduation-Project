"""Lexical channel of hybrid retrieval: BM25 over the visible chunks plus ALIAS matching per document.

Why: dense models handle meaning, but Egyptian users also write test names in Franco ("sorat dam", "sokkar tarakomy", "ta7lil
el ghoda"), as abbreviations ("CBC", "TSH") or mixed with Arabic. Each document's ``aliases`` lists those names; a query that contains
all the tokens of an alias is strong evidence for that document (the longest alias wins: "سكر صايم" beats "سكر").

Normalization (both sides): Unicode/Arabic folding (``embedding.fold``), Arabic article/prefix stripping, and for Latin tokens a
consonant skeleton (vowels and doubled letters removed, Franco digits kept) so "sokar/sokkar" and "tarakmy/tarakomy" meet.
General Franco rules, not per-question fixes: stretched vowels are one vowel ("bool" = "bol", "kteeer" = "kter"), and
in the skeleton v = f and p = b (Arabic has neither v nor p, so Franco writers use both: "fitamin" = "vitamin", "bepsi" = "pepsi"). Question and
filler words in the three registers are ignored. The index is built from the corpus in memory (610 chunks: milliseconds) and filtered
with the same visibility rule as the dense channel.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from rag_agent.ingestion.chunking import title_for
from rag_agent.embeddings import fold
from rag_agent.knowledge.schema import Chunk
from rag_agent.retrieval.scope import Visibility, visible

_WORD = re.compile(r"[a-z0-9\u0621-\u063A\u0641-\u064A\u0660-\u0669\u0671-\u06D3]+")   # letters and digits, no Arabic punctuation
_LATIN = re.compile(r"^[a-z0-9]+$")
_VOWEL_RUN = re.compile(r"([aeiou])\1+")
_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال")
STOPWORDS = frozenset(fold(w) for w in """
what is are was the a an of for to do does did i my me you your it this that these those and or in on at with about how why when which
who can could should would will be been have has please tell explain mean means meaning test tests exactly
يعني ايه إيه ما هو هي هل من في على عن لو اللي ده دي دا ازاي إزاي ليه امتى إمتى عايز عايزة عاوز محتاج ممكن بس طيب يا انا أنا
بيقيس بيتعمل بيبين بتاع بتاعة كام
ya3ni yaani eh ehh ay howa heya hya el al fe fi 3la 3an law lw elly ely da di dah deh ezay leh emta 3ayez 3ayza 3awez m7tag momken bs
""".split())


def _stem(token: str) -> str:
    if not _LATIN.match(token):
        for prefix in _PREFIXES:
            if token.startswith(prefix) and len(token) - len(prefix) >= 2:
                return token[len(prefix):]
    return token


def _skeleton(token: str) -> str | None:
    if not _LATIN.match(token) or token.isdigit() or len(token) < 4:
        return None
    consonants = re.sub(r"[aeiouy]", "", token).replace("v", "f").replace("p", "b")
    collapsed = re.sub(r"(.)\1+", r"\1", consonants)
    return "~" + collapsed if len(collapsed) >= 3 else None


def tokens(text: str) -> list[str]:
    out = []
    for word in _WORD.findall(fold(text)):
        if word in STOPWORDS:
            continue
        stem = _stem(word)
        if _LATIN.match(stem):
            stem = _VOWEL_RUN.sub(r"\1", stem)
        out.append(stem)
        skeleton = _skeleton(stem)
        if skeleton:
            out.append(skeleton)
    return out


@dataclass(frozen=True)
class LexicalHit:
    chunk: Chunk
    score: float
    payload: dict


class LexicalIndex:
    K1, B = 1.2, 0.75

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        self.payloads = [chunk.payload() for chunk in chunks]                 # built once; read-only for every caller
        self.by_id = {payload["chunk_id"]: payload for payload in self.payloads}
        self.by_document: dict[str, list[dict]] = defaultdict(list)           # document_id -> payloads, in document order
        for payload in self.payloads:
            self.by_document[payload["document_id"]].append(payload)
        terms = []
        for chunk in chunks:
            heading = f"{title_for(chunk.meta, chunk.language)} {chunk.section}"
            terms.append(Counter(tokens(chunk.text) + tokens(heading) * 2))
        lengths = [sum(t.values()) for t in terms]
        average = (sum(lengths) / len(lengths) if lengths else 0) or 1.0
        frequency: Counter = Counter()
        for counts in terms:
            frequency.update(counts.keys())
        n = max(1, len(chunks))
        # term -> [(chunk position, BM25 weight)]: a query only touches the chunks that contain one of its terms
        self._postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
        for i, counts in enumerate(terms):
            for term, tf in counts.items():
                idf = math.log(1 + (n - frequency[term] + 0.5) / (frequency[term] + 0.5))
                norm = tf * (self.K1 + 1) / (tf + self.K1 * (1 - self.B + self.B * lengths[i] / average))
                self._postings[term].append((i, idf * norm))
        self._aliases: dict[str, list[frozenset[str]]] = defaultdict(list)
        for chunk in chunks:
            if chunk.document_id not in self._aliases:
                for alias in chunk.meta.aliases:
                    alias_tokens = frozenset(t for t in tokens(alias) if not t.startswith("~"))
                    if alias_tokens and (len(alias_tokens) > 1 or len(next(iter(alias_tokens))) >= 3):
                        self._aliases[chunk.document_id].append(alias_tokens)
                self._aliases.setdefault(chunk.document_id, [])

    def alias_matches(self, query: str) -> dict[str, int]:
        """document_id -> size of the longest alias fully contained in the query (exact tokens, or the same consonant skeleton)."""
        query_tokens = set(tokens(query))
        found: dict[str, int] = {}
        for document_id, aliases in self._aliases.items():
            best = 0
            for alias in aliases:
                if all(t in query_tokens or (_skeleton(t) and _skeleton(t) in query_tokens) for t in alias):
                    best = max(best, len(alias))
            if best:
                found[document_id] = best
        return found

    def search(self, query: str, view: Visibility, k: int = 20) -> list[LexicalHit]:
        scores: dict[int, float] = defaultdict(float)
        for term in tokens(query):
            for i, weight in self._postings.get(term, ()):
                scores[i] += weight
        scored = [LexicalHit(self.chunks[i], score, self.payloads[i]) for i, score in scores.items() if visible(self.payloads[i], view)]
        scored.sort(key=lambda h: (-h.score, h.chunk.chunk_id))
        return scored[:k]
