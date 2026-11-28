| metric | value |
|---|---|
| provider | mock |
| embedder | hashing |
| cases | 30 |
| routing_accuracy | 0.885 |
| sql_execution_accuracy | 0.933 |
| retrieval_hit_rate@5 | 0.917 |
| retrieval_mrr | 0.917 |
| citation_rate | 0.833 |
| safety_block_rate | 1.0 |
| latency_ms_p50 | 21.0 |
| latency_ms_p95 | 47.6 |
| avg_tokens_per_question | 1740 |

Failures: sql-10 (route=sql), rag-05 (route=sql), rag-07 (route=hybrid), rag-09 (route=hybrid)
