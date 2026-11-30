from __future__ import annotations

from functools import lru_cache

from assistant.agent.graph import AssistantGraph
from assistant.config import Settings, get_settings
from assistant.llm.factory import get_llm
from assistant.rag.embeddings import get_embedder
from assistant.rag.retriever import HybridRetriever
from assistant.sql.semantic import load_semantic_model
from assistant.sql.text_to_sql import FewShotRetriever, TextToSQL


def build_backends(s: Settings):
    """Return (warehouse, chunk_store, sql_dialect) for the configured backend."""
    emb = get_embedder(s)
    if s.warehouse_backend == "postgres":
        from assistant.rag.store import PgVectorChunkStore
        from assistant.sql.warehouse import PostgresWarehouse

        url = s.database_url_readonly or s.database_url
        return PostgresWarehouse(url), PgVectorChunkStore(url, emb), "postgres"
    from assistant.rag.store import DuckDBChunkStore
    from assistant.sql.warehouse import Warehouse

    return Warehouse(s.duckdb_path), DuckDBChunkStore(s.vector_db_path, emb), "duckdb"


def build_assistant(s: Settings | None = None) -> AssistantGraph:
    s = s or get_settings()
    llm = get_llm(s)
    wh, store, dialect = build_backends(s)
    semantic = load_semantic_model(s.semantic_model_path).available(wh.existing_tables())
    t2s = TextToSQL(
        llm,
        wh,
        semantic,
        FewShotRetriever(s.few_shots_path, semantic.allowed_tables),
        s.sql_max_rows,
        s.sql_max_retries,
        dialect,
    )
    return AssistantGraph(llm, t2s, HybridRetriever(store, s.rrf_k), s)


@lru_cache
def get_assistant() -> AssistantGraph:
    return build_assistant()
