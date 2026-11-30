"""Runs only when TEST_DATABASE_URL_READONLY points at a bootstrapped Postgres + pgvector
(CI does this with a pgvector service container)."""

import os

import psycopg
import pytest

RO = os.getenv("TEST_DATABASE_URL_READONLY")
pytestmark = pytest.mark.skipif(not RO, reason="no Postgres configured")


def test_readonly_role_cannot_write_or_see_raw():
    with psycopg.connect(RO) as con:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            con.execute("DELETE FROM marts.dim_accounts")
    with psycopg.connect(RO) as con:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            con.execute("SELECT count(*) FROM raw.accounts")


def test_pgvector_hybrid_store():
    from assistant.config import Settings
    from assistant.rag.embeddings import get_embedder
    from assistant.rag.retriever import HybridRetriever
    from assistant.rag.store import PgVectorChunkStore

    store = PgVectorChunkStore(RO, get_embedder(Settings()))
    assert store.keyword_search("refund 14 days", 3)
    hits = HybridRetriever(store).retrieve("How many days do new customers have to request a refund?", 3)
    assert hits[0].chunk.doc_id == "refund-policy"


def test_assistant_end_to_end_on_postgres(monkeypatch):
    from assistant.agent.factory import build_assistant
    from assistant.config import Settings

    s = Settings(warehouse_backend="postgres", database_url_readonly=RO)
    r = build_assistant(s).ask("What is our current ARR by segment?")
    assert r["route"] == "sql" and len(r["sql"]["rows"]) == 3 and not r["sql"]["error"]
