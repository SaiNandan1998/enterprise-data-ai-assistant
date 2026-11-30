from pathlib import Path

from assistant.rag.chunking import chunk_markdown, chunk_pdf, window
from assistant.rag.embeddings import HashingEmbedder
from assistant.rag.retriever import rrf_fuse

KB = Path(__file__).resolve().parents[1] / "knowledge_base"


def test_markdown_chunks_carry_doc_and_section():
    chunks = chunk_markdown(KB / "source" / "sla_policy.md")
    assert all(c.doc_id == "sla-policy" for c in chunks)
    assert any("Service credits" in c.section for c in chunks)
    assert chunks[0].embed_text.startswith("Customer Support SLA Policy >")


def test_pdf_chunks_have_sections_pages_and_no_footer():
    chunks = chunk_pdf(KB / "pdf" / "sla_policy.pdf")
    assert {c.doc_id for c in chunks} == {"sla-policy"}
    assert chunks[0].title == "Customer Support SLA Policy"
    assert any(c.section == "Service credits for missed first-response targets" for c in chunks)
    assert all(c.page and c.page >= 1 for c in chunks)
    assert not any("Internal - Page" in c.text for c in chunks)


def test_pdf_numbered_list_items_are_not_mistaken_for_headings():
    sections = {c.section for c in chunk_pdf(KB / "pdf" / "support_escalation_runbook.pdf")}
    assert sections == {"P1 incidents", "Escalation paths by category", "Repeat breaches"}


def test_window_overlap_respects_word_boundaries():
    text = "\n\n".join(["alpha beta gamma delta epsilon " * 6] * 5)
    parts = window(text, 200, 40)
    assert len(parts) > 1
    assert all(not p[0].isalpha() or p.split()[0] in {"alpha", "beta", "gamma", "delta", "epsilon"} for p in parts)


def test_hashing_embedder_is_normalized_and_semantic_ish():
    e = HashingEmbedder(256)
    a, b, c = e.embed(["refund within 14 days", "refunds within fourteen days", "P1 incident escalation"])
    assert abs(float((a * a).sum()) - 1) < 1e-5
    assert float(a @ b) > float(a @ c)


def test_rrf_rewards_agreement():
    s = rrf_fuse([["a", "b", "c"], ["b", "a", "d"]], k=60)
    assert s["a"] == s["b"] > s["c"]
    assert "d" in s


def test_hybrid_retrieval_finds_right_policy(assistant):
    hits = assistant.retriever.retrieve("How many days to request a refund?", 3)
    assert hits[0].chunk.doc_id == "refund-policy"
    hits = assistant.retriever.retrieve("first response target P1 premium", 3)
    assert hits[0].chunk.doc_id == "sla-policy"
