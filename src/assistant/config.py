"""Central configuration. Every value can be overridden with an environment variable
(or a .env file), e.g. ``LLM_PROVIDER=anthropic``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # --- LLM
    llm_provider: Literal["mock", "anthropic", "openai", "bedrock", "ollama"] = "mock"
    llm_model: str = ""  # empty -> provider default
    llm_temperature: float = 0.0
    llm_max_tokens: int = 1200
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    aws_region: str = "us-east-1"
    ollama_base_url: str = "http://localhost:11434"

    # --- Embeddings
    embedding_provider: Literal["hashing", "sentence_transformers", "openai", "bedrock"] = "hashing"
    embedding_model: str = ""
    embedding_dim: int = 512  # used by the hashing embedder

    # --- Backends
    # duckdb   : embedded, zero-setup (local dev, tests, CI)
    # postgres : Postgres + pgvector (Neon / Supabase / docker). The assistant connects as the
    #            SELECT-only role (DATABASE_URL_READONLY); ETL/dbt use DATABASE_URL (admin).
    warehouse_backend: Literal["duckdb", "postgres"] = "duckdb"
    database_url: str = ""
    database_url_readonly: str = ""
    ai_readonly_password: str = "ai_readonly_local"  # only used when bootstrap creates the role locally

    # --- Paths
    duckdb_path: Path = ROOT / "data" / "warehouse.duckdb"
    vector_db_path: Path = ROOT / "data" / "vectors.duckdb"
    knowledge_base_dir: Path = ROOT / "knowledge_base"
    knowledge_base_format: Literal["pdf", "markdown"] = "pdf"
    semantic_model_path: Path = ROOT / "semantic" / "semantic_model.yaml"
    few_shots_path: Path = ROOT / "semantic" / "few_shots.yaml"
    trace_dir: Path = ROOT / "data" / "traces"

    # --- RAG
    chunk_size: int = 700  # characters
    chunk_overlap: int = 120
    retrieval_top_k: int = 5
    rrf_k: int = 60

    # --- SQL
    sql_max_rows: int = 200
    sql_max_retries: int = 2


@lru_cache
def get_settings() -> Settings:
    return Settings()
