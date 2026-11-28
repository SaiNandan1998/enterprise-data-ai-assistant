from __future__ import annotations

from functools import lru_cache

from assistant.agent.graph import AssistantGraph
from assistant.config import Settings, get_settings
from assistant.llm.factory import get_llm
from assistant.rag.embeddings import get_embedder
from assistant.rag.retriever import HybridRetriever
from assistant.rag.store import ChunkStore
from assistant.sql.semantic import load_semantic_model
from assistant.sql.text_to_sql import FewShotRetriever, TextToSQL
from assistant.sql.warehouse import Warehouse


def build_assistant(s: Settings | None = None) -> AssistantGraph:
    s = s or get_settings()
    llm = get_llm(s)
    t2s = TextToSQL(
        llm,
        Warehouse(s.duckdb_path),
        load_semantic_model(s.semantic_model_path),
        FewShotRetriever(s.few_shots_path),
        s.sql_max_rows,
        s.sql_max_retries,
    )
    retriever = HybridRetriever(ChunkStore(s.vector_db_path, get_embedder(s)), s.rrf_k)
    return AssistantGraph(llm, t2s, retriever, s)


@lru_cache
def get_assistant() -> AssistantGraph:
    return build_assistant()
