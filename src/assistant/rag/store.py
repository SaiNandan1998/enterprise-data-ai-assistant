"""Vector + keyword index persisted in DuckDB (FLOAT[] arrays + array_cosine_similarity).
One embedded engine for both the warehouse and the vector store keeps the stack simple;
the interface is small enough to swap for pgvector, OpenSearch or a managed vector DB."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import numpy as np
from rank_bm25 import BM25Okapi

from assistant.rag.chunking import Chunk, chunk_document
from assistant.rag.embeddings import Embedder
from assistant.rag.text import tokenize


def build_index(kb_dir: Path, db_path: Path, embedder: Embedder, size: int, overlap: int) -> int:
    chunks: list[Chunk] = []
    for p in sorted(Path(kb_dir).glob("*.md")):
        chunks += chunk_document(p, size, overlap)
    vecs = embedder.embed([c.embed_text for c in chunks])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db_path)) as con:
        con.execute("DROP TABLE IF EXISTS chunks")
        con.execute(f"""CREATE TABLE chunks (chunk_id VARCHAR PRIMARY KEY, doc_id VARCHAR, title VARCHAR,
                        section VARCHAR, text VARCHAR, metadata JSON, embedding FLOAT[{embedder.dim}])""")
        con.executemany(
            "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (c.chunk_id, c.doc_id, c.title, c.section, c.text, json.dumps(c.metadata), v.tolist())
                for c, v in zip(chunks, vecs, strict=True)
            ],
        )
        con.execute(
            "CREATE OR REPLACE TABLE index_meta AS SELECT ? AS embedder, ? AS dim, now() AS built_at",
            [embedder.name, embedder.dim],
        )
    return len(chunks)


class ChunkStore:
    def __init__(self, db_path: Path, embedder: Embedder):
        if not Path(db_path).exists():
            raise FileNotFoundError(f"Vector index not found at {db_path}. Run `make bootstrap` first.")
        self.db_path, self.embedder = db_path, embedder
        with duckdb.connect(str(db_path), read_only=True) as con:
            built_with = con.execute("SELECT embedder FROM index_meta").fetchone()[0]
            if built_with != embedder.name:
                raise RuntimeError(
                    f"Index built with '{built_with}' but current embedder is '{embedder.name}'. Re-run `make ingest`."
                )
            rows = con.execute(
                "SELECT chunk_id, doc_id, title, section, text, metadata FROM chunks ORDER BY chunk_id"
            ).fetchall()
        self.chunks = {r[0]: Chunk(r[0], r[1], r[2], r[3], r[4], json.loads(r[5])) for r in rows}
        self._ids = list(self.chunks)
        self.bm25 = BM25Okapi([tokenize(self.chunks[i].embed_text) for i in self._ids])

    def dense_search(self, query: str, k: int) -> list[tuple[str, float]]:
        q = self.embedder.embed([query])[0].tolist()
        with duckdb.connect(str(self.db_path), read_only=True) as con:
            rows = con.execute(
                f"""SELECT chunk_id, array_cosine_similarity(embedding, ?::FLOAT[{self.embedder.dim}]) AS score
                    FROM chunks ORDER BY score DESC LIMIT ?""",
                [q, k],
            ).fetchall()
        return [(r[0], float(r[1])) for r in rows]

    def keyword_search(self, query: str, k: int) -> list[tuple[str, float]]:
        scores = self.bm25.get_scores(tokenize(query))
        order = np.argsort(-scores)[:k]
        return [(self._ids[i], float(scores[i])) for i in order if scores[i] > 0]
