"""Hybrid retrieval = BM25 (exact terms like 'P1', '30 days') + dense vectors (paraphrase),
fused with Reciprocal Rank Fusion, then lightly reranked by query-term coverage."""

from __future__ import annotations

from dataclasses import dataclass

from assistant.rag.chunking import Chunk
from assistant.rag.store import ChunkStore
from assistant.rag.text import tokenize


@dataclass
class RetrievedChunk:
    chunk: Chunk
    score: float
    dense_rank: int | None
    keyword_rank: int | None

    @property
    def citation(self) -> str:
        return self.chunk.chunk_id


def rrf_fuse(rankings: list[list[str]], k: int = 60) -> dict[str, float]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, cid in enumerate(ranking, start=1):
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
    return scores


class HybridRetriever:
    def __init__(self, store: ChunkStore, rrf_k: int = 60, candidates: int = 20):
        self.store, self.rrf_k, self.candidates = store, rrf_k, candidates

    def retrieve(self, query: str, top_k: int = 5) -> list[RetrievedChunk]:
        dense = [cid for cid, _ in self.store.dense_search(query, self.candidates)]
        keyword = [cid for cid, _ in self.store.keyword_search(query, self.candidates)]
        fused = rrf_fuse([dense, keyword], self.rrf_k)

        q_terms = set(tokenize(query))

        def coverage(cid: str) -> float:
            terms = set(tokenize(self.store.chunks[cid].embed_text))
            return len(q_terms & terms) / max(1, len(q_terms))

        # rerank: RRF score plus a small bonus for covering more distinct query terms
        reranked = sorted(fused, key=lambda c: fused[c] + 0.01 * coverage(c), reverse=True)[:top_k]
        return [
            RetrievedChunk(
                self.store.chunks[c],
                round(fused[c], 5),
                dense.index(c) + 1 if c in dense else None,
                keyword.index(c) + 1 if c in keyword else None,
            )
            for c in reranked
        ]
