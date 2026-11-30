"""Chunk stores used by the hybrid retriever. Each exposes ``dense_search`` (vector similarity)
and ``keyword_search`` (lexical) and a ``chunks`` lookup.

- DuckDBChunkStore : FLOAT[] + array_cosine_similarity, in-memory BM25. Zero setup.
- PgVectorChunkStore: pgvector ``vector`` column with an HNSW index (cosine ``<=>``) and a
  Postgres full-text-search ``tsvector`` column with a GIN index (``ts_rank_cd``).
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from pathlib import Path

import numpy as np

from assistant.rag.chunking import Chunk
from assistant.rag.embeddings import Embedder
from assistant.rag.text import tokenize


class ChunkStore(ABC):
    chunks: dict[str, Chunk]

    @abstractmethod
    def dense_search(self, query: str, k: int) -> list[tuple[str, float]]: ...

    @abstractmethod
    def keyword_search(self, query: str, k: int) -> list[tuple[str, float]]: ...


def _vec_literal(v) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


# ============================================================================ DuckDB
def build_index_duckdb(chunks: list[Chunk], db_path: Path, embedder: Embedder) -> int:
    import duckdb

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


class DuckDBChunkStore(ChunkStore):
    def __init__(self, db_path: Path, embedder: Embedder):
        import duckdb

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
        from rank_bm25 import BM25Okapi

        self.bm25 = BM25Okapi([tokenize(self.chunks[i].embed_text) for i in self._ids])

    def dense_search(self, query, k):
        import duckdb

        q = self.embedder.embed([query])[0].tolist()
        with duckdb.connect(str(self.db_path), read_only=True) as con:
            rows = con.execute(
                f"""SELECT chunk_id, array_cosine_similarity(embedding, ?::FLOAT[{self.embedder.dim}]) AS score
                    FROM chunks ORDER BY score DESC LIMIT ?""",
                [q, k],
            ).fetchall()
        return [(r[0], float(r[1])) for r in rows]

    def keyword_search(self, query, k):
        scores = self.bm25.get_scores(tokenize(query))
        order = np.argsort(-scores)[:k]
        return [(self._ids[i], float(scores[i])) for i in order if scores[i] > 0]


# ============================================================================ Postgres + pgvector
PG_DDL = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS rag;
DROP TABLE IF EXISTS rag.document_chunks;
CREATE TABLE rag.document_chunks (
    chunk_id   text PRIMARY KEY,
    doc_id     text NOT NULL,
    title      text NOT NULL,
    section    text NOT NULL,
    page       integer,
    text       text NOT NULL,
    metadata   jsonb NOT NULL DEFAULT '{{}}',
    embedding  vector({dim}) NOT NULL,
    tsv        tsvector GENERATED ALWAYS AS (
                   setweight(to_tsvector('english', title || ' ' || section), 'A') ||
                   setweight(to_tsvector('english', text), 'B')) STORED
);
CREATE INDEX document_chunks_embedding_hnsw ON rag.document_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX document_chunks_tsv_gin ON rag.document_chunks USING gin (tsv);
CREATE TABLE IF NOT EXISTS rag.index_meta (embedder text, dim integer, chunks integer, built_at timestamptz);
TRUNCATE rag.index_meta;
"""


def build_index_postgres(chunks: list[Chunk], database_url: str, embedder: Embedder) -> int:
    import psycopg

    vecs = embedder.embed([c.embed_text for c in chunks])
    with psycopg.connect(database_url) as con, con.cursor() as cur:
        cur.execute(PG_DDL.format(dim=embedder.dim))
        cur.executemany(
            "INSERT INTO rag.document_chunks (chunk_id, doc_id, title, section, page, text, metadata, embedding) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)",
            [
                (c.chunk_id, c.doc_id, c.title, c.section, c.page, c.text, json.dumps(c.metadata), _vec_literal(v))
                for c, v in zip(chunks, vecs, strict=True)
            ],
        )
        cur.execute("INSERT INTO rag.index_meta VALUES (%s, %s, %s, now())", (embedder.name, embedder.dim, len(chunks)))
    return len(chunks)


class PgVectorChunkStore(ChunkStore):
    def __init__(self, database_url: str, embedder: Embedder):
        import psycopg

        if not database_url:
            raise FileNotFoundError("DATABASE_URL_READONLY is not set for the postgres backend.")
        self.url, self.embedder = database_url, embedder
        with psycopg.connect(database_url) as con:
            row = con.execute("SELECT embedder FROM rag.index_meta").fetchone()
            if not row:
                raise FileNotFoundError("rag.document_chunks is empty. Run `assistant ingest`.")
            if row[0] != embedder.name:
                raise RuntimeError(f"Index built with '{row[0]}' but current embedder is '{embedder.name}'.")
            rows = con.execute(
                "SELECT chunk_id, doc_id, title, section, text, metadata FROM rag.document_chunks ORDER BY chunk_id"
            ).fetchall()
        self.chunks = {r[0]: Chunk(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows}

    def _query(self, sql: str, params) -> list[tuple]:
        import psycopg

        with psycopg.connect(self.url) as con:
            return con.execute(sql, params).fetchall()

    def dense_search(self, query, k):
        q = _vec_literal(self.embedder.embed([query])[0])
        rows = self._query(
            "SELECT chunk_id, 1 - (embedding <=> %s::vector) AS score FROM rag.document_chunks "
            "ORDER BY embedding <=> %s::vector LIMIT %s",
            (q, q, k),
        )
        return [(r[0], float(r[1])) for r in rows]

    def keyword_search(self, query, k):
        # OR-of-terms query so natural-language questions still match partially; ranking does the rest.
        terms = [t for t in (re.sub(r"[^a-z0-9]", "", w) for w in tokenize(query)) if t]
        if not terms:
            return []
        rows = self._query(
            "SELECT chunk_id, ts_rank_cd(tsv, q) AS score FROM rag.document_chunks, "
            "to_tsquery('english', %s) q WHERE tsv @@ q ORDER BY score DESC LIMIT %s",
            (" | ".join(terms), k),
        )
        return [(r[0], float(r[1])) for r in rows]
