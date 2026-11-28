"""Build the vector/keyword index from knowledge_base/*.md."""

from __future__ import annotations

from assistant.config import get_settings
from assistant.rag.embeddings import get_embedder
from assistant.rag.store import build_index


def main() -> None:
    s = get_settings()
    emb = get_embedder(s)
    n = build_index(s.knowledge_base_dir, s.vector_db_path, emb, s.chunk_size, s.chunk_overlap)
    print(f"Indexed {n} chunks from {s.knowledge_base_dir} with {emb.name} -> {s.vector_db_path}")


if __name__ == "__main__":
    main()
