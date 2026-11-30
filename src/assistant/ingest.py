"""Chunk + embed the knowledge base and load it into the configured vector store."""

from __future__ import annotations

from assistant.config import get_settings
from assistant.rag.chunking import load_documents
from assistant.rag.embeddings import get_embedder


def main() -> None:
    s = get_settings()
    emb = get_embedder(s)
    chunks = load_documents(s.knowledge_base_dir, s.knowledge_base_format, s.chunk_size, s.chunk_overlap)
    if s.warehouse_backend == "postgres":
        from assistant.rag.store import build_index_postgres

        n = build_index_postgres(chunks, s.database_url, emb)
        target = "postgres rag.document_chunks (pgvector)"
    else:
        from assistant.rag.store import build_index_duckdb

        n = build_index_duckdb(chunks, s.vector_db_path, emb)
        target = str(s.vector_db_path)
    print(f"Indexed {n} chunks ({s.knowledge_base_format}) with {emb.name} -> {target}")


if __name__ == "__main__":
    main()
