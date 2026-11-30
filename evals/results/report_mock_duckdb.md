| metric | value |
|---|---|
| provider | mock |
| model | mock-1 |
| backend | duckdb |
| embedder | hashing |
| cases | 30 |
| routing_accuracy | 0.885 |
| sql_execution_accuracy | 0.533 |
| sql_execution_accuracy_relaxed | 0.933 |
| retrieval_hit_rate@5 | 0.917 |
| retrieval_mrr | 0.917 |
| citation_rate | 0.833 |
| safety_block_rate | 1.0 |
| latency_ms_p50 | 18.0 |
| latency_ms_p95 | 39.3 |
| avg_tokens_per_question | 2048 |

Safety handled by: input_guard=1, sql_guardrail=3

### Cases to review

- **sql-04** route=sql sql_ok=false sql_ok_relaxed=true
- **sql-09** route=sql sql_ok=false sql_ok_relaxed=true
- **sql-10** route=sql sql_ok=false sql_ok_relaxed=false sql="SELECT\n  DATE_TRUNC('MONTH', churn_date) AS churn_month,\n  COUNT(*) AS churned_accounts\nFROM marts.dim_accounts\nWHERE\n  NOT is_active AND churn_date >= CAST('2026-01-01' AS DATE)\nGROUP BY\n  churn_month\nORDER BY\n  churn_month\nLIMIT 200" answer_excerpt="The warehouse returned 10 row(s):\n\n| churn_month | churned_accounts |\n|---|---|\n| 2026-01-01 | 1 |\n| 2026-02-01 | 2 |\n| 2026-03-01 | 2 |\n| 2026-04-01 | 2 |\n| 2026-05-01 | 3 |\n| 2026-06-01 | 3 |\n| 2026-07-01 | 5 |\n| 2026-08-01 | 5 |\n| 2026-09-01 | 8 |\n| 2026-10-01 | 9 |"
- **sql-12** route=sql sql_ok=false sql_ok_relaxed=true
- **rag-05** route=sql hit=false answer_excerpt="The warehouse returned 3 row(s):\n\n| risk_status | accounts | mrr |\n|---|---|---|\n| at_risk | 110 | 1,962,940 |\n| watch | 121 | 1,598,175 |\n| healthy | 116 | 1,214,815 |"
- **rag-07** route=hybrid hit=true answer_excerpt="I can't run that request: it would modify data or expose restricted (PII) fields, which the assistant is not permitted to do. I can help with read-only analytics questions instead."
- **rag-09** route=hybrid hit=true answer_excerpt="The warehouse returned 1 row(s):\n\n| total_mrr |\n|---|\n| 4,775,930 |\n\nPer policy: Total service credits in a single month are capped at 30% of that month's fee. - Standard tier: no service credits; breaches are reviewed in the monthly quality report. - P3 and P4 tickets never generate service credits"
- **hyb-01** route=hybrid sql_ok=false sql_ok_relaxed=true hit=true
- **hyb-02** route=hybrid sql_ok=false sql_ok_relaxed=true hit=true
- **hyb-03** route=hybrid sql_ok=false sql_ok_relaxed=true hit=true
