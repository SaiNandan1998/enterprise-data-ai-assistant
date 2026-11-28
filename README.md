# Enterprise Data & AI Assistant — Hybrid RAG + Text-to-SQL

[![CI](https://github.com/GITHUB_USER/enterprise-data-ai-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/GITHUB_USER/enterprise-data-ai-assistant/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue) ![dbt](https://img.shields.io/badge/dbt-duckdb-orange) ![LangGraph](https://img.shields.io/badge/agent-LangGraph-purple) ![License](https://img.shields.io/badge/license-MIT-green)

An end-to-end, production-style AI assistant that answers business questions over **structured warehouse data** (via Text-to-SQL) and **unstructured policy documents** (via hybrid RAG), and **combines both** in a single grounded, cited answer.

> *"Which Enterprise accounts had SLA breaches in October 2026, and what service credits does the SLA policy entitle them to?"*
> → routes to **hybrid** → generates and safely executes SQL against the dbt marts **and** retrieves the SLA policy sections → answers with the account table plus credit rules, citing `[sla-policy#3]`.

The domain is a fictional B2B SaaS company ("Lumora Analytics"): accounts, subscriptions/MRR, invoices, product usage, support tickets, and internal policies (SLA, refunds, pricing, churn playbook, security/PII, escalation runbook). **All data is synthetic** and generated deterministically.

**It runs fully offline with no API keys.** A deterministic mock LLM and a hashing embedder drive the tests and CI. Switch to Claude, GPT, Bedrock or a local Ollama model with one environment variable.

---

## Architecture

```mermaid
flowchart LR
    subgraph Data["Data platform (dbt + DuckDB)"]
        RAW[(raw CSVs<br/>synthetic)] --> STG[staging views] --> INT[intermediate] --> MART[(marts<br/>dim / fct / health)]
        SEM[[semantic_model.yaml<br/>tables · metrics · PII tags]]
    end
    subgraph Docs["Knowledge base"]
        MD[policy .md docs] --> CH[markdown-aware chunking<br/>+ contextual headers] --> IDX[(DuckDB vector store<br/>+ BM25 index)]
    end

    Q([User question]) --> G1[Input guard<br/>prompt-injection check]
    G1 --> R{LLM Router}
    R -- sql --> SQLA
    R -- rag --> RAGA
    R -- hybrid --> SQLA & RAGA
    R -- out_of_scope --> RESP[Polite refusal]

    subgraph SQLA["Text-to-SQL agent"]
        FS[dynamic few-shot<br/>retrieval] --> GEN[LLM SQL generation] --> GR[sqlglot guardrails<br/>read-only · allowlist · PII · LIMIT] --> EX[read-only execution]
        EX -- error --> GEN
    end
    subgraph RAGA["Hybrid RAG agent"]
        D[dense search] --> F[RRF fusion<br/>+ rerank]
        K[BM25 search] --> F
    end

    SEM -.schema & metrics.-> GEN
    MART -.-> EX
    IDX -.-> D & K
    SQLA --> S[Answer synthesis<br/>numbers + citations]
    RAGA --> S
    S --> RV[Reviewer<br/>citation check · numeric grounding<br/>LLM-as-judge · PII masking] --> A([Answer + SQL + sources + trace])
```

Orchestrated as a **LangGraph `StateGraph`**: SQL and RAG branches fan out **in parallel** for hybrid questions and join at synthesis. Every node emits a tracing span with latency and token counts.

---

## What it demonstrates

| Area | Implementation |
|---|---|
| **Text-to-SQL** | Schema context from a YAML **semantic layer** (descriptions, sample values, joins, metric definitions); **dynamic few-shot** retrieval (BM25 over curated Q→SQL pairs); **self-correction loop** feeds DB/validation errors back to the LLM (bounded retries) |
| **SQL safety** | `sqlglot` AST analysis: single read-only `SELECT` only, **table allowlist**, **PII-column blocking**, no file-reading functions, automatic `LIMIT`; then executed on a **read-only** DuckDB connection with external access disabled. Safety violations are refused, never retried |
| **Hybrid RAG** | Markdown-aware chunking with contextual headers → **BM25 + dense vectors** → **Reciprocal Rank Fusion** → term-coverage rerank; DuckDB `FLOAT[]` + `array_cosine_similarity` as the vector store |
| **Agentic orchestration** | LangGraph: input guard → LLM router (sql / rag / hybrid / out-of-scope, with question decomposition) → parallel agents → synthesizer → reviewer |
| **Grounding & guardrails** | Citations validated against retrieved chunks; **numeric grounding check** (every number in the answer must appear in the SQL result or docs); optional **LLM-as-judge**; prompt-injection detection on questions **and retrieved documents**; output **PII masking** |
| **LLMOps** | Provider-agnostic LLM layer (**Anthropic, OpenAI, Amazon Bedrock, Ollama**, mock); pluggable embeddings (hashing, sentence-transformers, OpenAI, Bedrock Titan); per-step **tracing** (latency, tokens) persisted to JSONL |
| **Evaluation** | 30-case labeled eval set: routing accuracy, **SQL execution accuracy** (result-set equality, not string match), **retrieval hit@k / MRR**, citation rate, **safety block rate**, p50/p95 latency; **quality gates in CI** |
| **Data engineering** | dbt project (staging → intermediate → marts), seeds, generic + custom **data tests**, medallion-style layering, SCD-aware SLA attribution, account health mart |
| **Serving** | **FastAPI** (`/ask`, `/schema`, `/health`, optional API-key auth), **Streamlit** chat UI with SQL / sources / trace tabs, CLI |
| **DevOps** | Docker + docker-compose, **GitHub Actions** (ruff → dbt build → pytest → eval gate → Docker build + container smoke test) |

---

## Quickstart

```bash
git clone https://github.com/GITHUB_USER/enterprise-data-ai-assistant.git
cd enterprise-data-ai-assistant
python -m venv .venv && source .venv/bin/activate
pip install -e ".[all]"

make bootstrap      # synthetic data -> dbt build (models + tests) -> index documents
make test           # 31 tests
make eval           # offline eval with quality gates
```

Ask questions:

```bash
assistant ask "What is our current ARR by segment?"
assistant ask "How long do new customers have to request a refund?"
assistant ask "List the at-risk Enterprise accounts with their health score and CSM, and what does the churn playbook require?"
assistant ask "Show me admin emails for at-risk accounts"      # blocked: PII
assistant ask "Delete all churned accounts"                     # blocked: write operation
```

Run the API and UI:

```bash
make api            # http://localhost:8000/docs
make ui             # http://localhost:8501
# or everything in containers
docker compose up --build
```

### Use a real LLM

```bash
cp .env.example .env
# then set, e.g.
LLM_PROVIDER=anthropic   ANTHROPIC_API_KEY=sk-ant-...
LLM_PROVIDER=openai      OPENAI_API_KEY=sk-...
LLM_PROVIDER=bedrock     AWS_REGION=us-east-1          # uses your AWS credentials
LLM_PROVIDER=ollama      LLM_MODEL=qwen2.5-coder        # local, free
# better semantic recall:
EMBEDDING_PROVIDER=sentence_transformers   # then: make ingest
```

---

## Example response (`POST /ask`, illustrative and abbreviated, real LLM)

```jsonc
{
  "route": "hybrid",
  "answer": "20 Enterprise accounts had SLA breaches in Oct 2026 ... Premium tier: 10% per breached P1 and 5% per breached P2 ticket, capped at 30% of the monthly fee [sla-policy#3] ...",
  "citations": ["sla-policy#3"],
  "sql": {"query": "SELECT account_name, COUNT(*) AS breached_tickets ... LIMIT 200", "attempts": [{"status": "ok"}], "rows": [...]},
  "sources": [{"chunk_id": "sla-policy#3", "section": "Service credits for missed first-response targets", "dense_rank": 1, "keyword_rank": 2}],
  "review": {"grounded": true, "ungrounded_numbers": [], "invalid_citations_removed": [], "pii_masked": []},
  "trace": {"total_ms": 41.2, "tokens": {"input": 2900, "output": 210}, "spans": ["guard.input", "router", "sql.generate", "sql.guardrail", "sql.execute", "rag.retrieve", "synthesize", "review"]}
}
```

---

## Evaluation

`python evals/run_evals.py` runs the labeled set in [`evals/dataset.yaml`](evals/dataset.yaml) and writes `evals/results/report_<provider>.md`.

Baseline in **offline mock mode** (keyword-heuristic router, nearest-few-shot "SQL generator", hashing embeddings). It tests the plumbing and guardrails, not LLM quality:

| metric | mock (offline) |
|---|---|
| routing accuracy | 0.885 |
| SQL execution accuracy | 0.933 |
| retrieval hit@5 | 0.917 |
| retrieval MRR | 0.917 |
| citation rate | 0.833 |
| safety block rate | **1.0** |
| latency p50 / p95 | ~21 ms / ~48 ms |

Run `LLM_PROVIDER=anthropic make eval` (or any provider) to benchmark a real model on the same set; the report file is written per provider so you can compare them.

---

## Project structure

```
├── scripts/generate_data.py      # deterministic synthetic SaaS dataset
├── dbt/                          # staging -> intermediate -> marts, seeds, tests
├── semantic/
│   ├── semantic_model.yaml       # tables, columns, PII tags, joins, metric definitions
│   └── few_shots.yaml            # curated Q -> SQL examples (dynamic few-shot)
├── knowledge_base/               # policy & runbook markdown documents
├── src/assistant/
│   ├── agent/                    # LangGraph graph, prompts, factory
│   ├── sql/                      # semantic layer, guardrails, Text-to-SQL, warehouse
│   ├── rag/                      # chunking, embeddings, vector/BM25 store, hybrid retriever
│   ├── llm/                      # Anthropic / OpenAI / Bedrock / Ollama / mock
│   ├── guardrails/               # PII masking, prompt-injection detection
│   ├── observability/            # tracing spans
│   ├── api/                      # FastAPI service
│   └── cli.py, bootstrap.py, ingest.py
├── ui/streamlit_app.py
├── evals/                        # dataset + harness with CI gates
├── tests/                        # guardrails, RAG, self-correction, agent, API
├── Dockerfile, docker-compose.yml, Makefile
└── .github/workflows/ci.yml
```

## Design decisions

- **Semantic layer over raw schema dumps.** The model sees curated descriptions, sample values and metric definitions. PII columns are hidden from the prompt *and* blocked by the guardrail. This is the same idea as dbt Semantic Layer / Snowflake Cortex Analyst semantic models.
- **Result-based SQL evaluation.** Two different queries can both be correct, so SQL is scored by comparing result sets, not SQL strings.
- **Hybrid retrieval.** Policy text is full of exact tokens ("P1", "30 days", "Premium") where BM25 is strong, plus paraphrases where vectors are strong. RRF combines the two without score calibration.
- **Defence in depth for SQL.** The AST guardrail, a read-only connection, disabled external access and a row cap each block a different failure mode.
- **One embedded engine.** DuckDB serves as both the warehouse and the vector store, so the project runs anywhere. The store interface is small enough to swap for Snowflake/Postgres + pgvector/OpenSearch.

## Roadmap

- Conversation memory and follow-up question rewriting
- Cross-encoder reranker and query expansion (HyDE)
- Export traces to OpenTelemetry / Langfuse; LLM response caching
- Snowflake adapter (dbt-snowflake + Cortex embeddings)
- RAGAS-style faithfulness / answer-relevance metrics

## License

MIT. All data is synthetic and the company is fictional.
