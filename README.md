# Enterprise Data & AI Assistant — Hybrid RAG + Text-to-SQL

[![CI](https://github.com/SaiNandan1998/enterprise-data-ai-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/SaiNandan1998/enterprise-data-ai-assistant/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue) ![Postgres](https://img.shields.io/badge/Postgres-pgvector%20on%20Neon-336791) ![dbt](https://img.shields.io/badge/dbt-postgres%20%7C%20duckdb-orange) ![LangGraph](https://img.shields.io/badge/agent-LangGraph-purple) ![License](https://img.shields.io/badge/license-MIT-green)

**▶ Live demo: [nandan-data-ai-assistant.streamlit.app](https://nandan-data-ai-assistant.streamlit.app)** (Claude Sonnet 5.5 on Neon Postgres + pgvector; 20 questions per session)

An end-to-end, production-style AI assistant that answers business questions over **structured warehouse data** (via Text-to-SQL) and **unstructured policy PDFs** (via hybrid RAG), and **combines both** in a single grounded, cited answer.

**Stack:** Postgres + **pgvector** on **Neon** (serverless) · **dbt** · **LangGraph** · Claude / GPT / Bedrock / Ollama · FastAPI · Streamlit · GitHub Actions. The same code also runs on embedded DuckDB, so tests and CI need no external services.

> *"Which Enterprise accounts had SLA breaches in October 2026, and what service credits does the SLA policy entitle them to?"*
> → routes to **hybrid** → generates and safely executes SQL against the dbt marts **and** retrieves the SLA policy sections → answers with the account table plus credit rules, citing `[sla-policy#3]` (SLA Policy, p. 1).

The domain is a fictional B2B SaaS company ("Lumora Analytics"): accounts, subscriptions/MRR, invoices, product usage, support tickets, and internal policies (SLA, refunds, pricing, churn playbook, security/PII, escalation runbook). **All data is synthetic** and generated deterministically.

**It runs fully offline with no API keys.** A deterministic mock LLM and a hashing embedder drive the tests and CI. Switch to Claude, GPT, Bedrock or a local Ollama model with one environment variable.

| Hybrid: warehouse numbers + policy rules | Guardrails: PII request refused with a policy citation |
|---|---|
| ![Hybrid SLA question](docs/images/demo_hybrid_sla.jpg) | ![PII refusal](docs/images/demo_pii_refusal.jpg) |

## Part of one data platform

This repo is one half of an end-to-end platform I designed. The streaming pipeline lands data the moment it happens; the AI assistant turns it into answers a product owner can act on.

```mermaid
flowchart LR
    APP[SaaS app<br/>Postgres OLTP] -->|CDC: Debezium| K[[Kafka / Redpanda]]
    EV[Product events] --> K
    K --> SP[Spark Structured Streaming<br/>dedup · late data · DLQ · SLA detection]
    SP --> ICE[(Iceberg lakehouse<br/>bronze → silver → gold)]
    SP --> RT[(Neon Postgres<br/>realtime.* · ops.*)]
    DBT[dbt models] --> MARTS[(Neon Postgres<br/>marts.*)]
    PDF[Policy PDFs] --> VEC[(pgvector)]
    RT & MARTS & VEC --> AI[AI assistant<br/>Text-to-SQL + RAG<br/>guardrails · evals]
    AI --> PO([Product owner:<br/>plain-English questions,<br/>answers with SQL, sources, data-trust status])
```

| Repo | Role |
|---|---|
| [saas-realtime-data-pipeline](https://github.com/SaiNandan1998/saas-realtime-data-pipeline) | **Data engineering:** CDC + event streaming → exactly-once lakehouse → warehouse, with reconciliation and monitoring |
| [enterprise-data-ai-assistant](https://github.com/SaiNandan1998/enterprise-data-ai-assistant) | **Analytics engineering + AI:** dbt marts, semantic layer, hybrid RAG + Text-to-SQL over marts **and** the live tables ([live demo](https://nandan-data-ai-assistant.streamlit.app)) |

Both use the same 50 customers, so a live SLA breach from the stream joins to the account name, segment and CSM in the marts, and the assistant answers with the matching credit policy.

![Live question across both projects](docs/images/demo_live_platform.jpg)
*One question, three sources: live SLA breaches streamed by the pipeline (`realtime.sla_breaches`), CSM ownership from the dbt marts, and the credit rules from the SLA policy PDF. The **Data trust** panel shows the stream's freshness and its 12/12 quality checks.*

---

## Architecture

```mermaid
flowchart LR
    subgraph ETL["ETL / ELT  (GitHub Actions -> Neon, role: etl_admin)"]
        GEN[synthetic extract<br/>CSV] --> RAW[(raw schema<br/>COPY)] --> DBT[dbt: staging -> intermediate -> marts<br/>+ data tests] --> MART[(marts schema)]
        PDF[policy PDFs] --> CH[pypdf extraction<br/>section + page aware chunking] --> EMB[embeddings] --> VEC[(rag.document_chunks<br/>pgvector HNSW + tsvector GIN)]
    end

    Q([User question]) --> G1[Input guard<br/>prompt-injection check]
    G1 --> R{LLM Router}
    R -- sql --> SQLA
    R -- rag --> RAGA
    R -- hybrid --> SQLA & RAGA
    R -- out_of_scope --> RESP[Polite refusal]

    subgraph SQLA["Text-to-SQL agent  (role: ai_readonly)"]
        FS[dynamic few-shot] --> GENSQL[LLM SQL generation] --> GR[sqlglot guardrails<br/>read-only · allowlist · PII · LIMIT] --> EX[read-only txn<br/>+ statement timeout]
        EX -- error --> GENSQL
    end
    subgraph RAGA["Hybrid RAG agent  (role: ai_readonly)"]
        D["pgvector cosine &lt;=&gt;"] --> F[RRF fusion<br/>+ rerank]
        K[Postgres full-text<br/>ts_rank_cd] --> F
    end

    SEM[[semantic_model.yaml<br/>tables · metrics · PII tags]] -.-> GENSQL
    MART -.-> EX
    VEC -.-> D & K
    SQLA --> S[Answer synthesis<br/>numbers + page citations]
    RAGA --> S
    S --> RV[Reviewer<br/>citation check · numeric grounding<br/>LLM-as-judge · PII masking] --> A([Answer + SQL + sources + trace])
```

Orchestrated as a **LangGraph `StateGraph`**: SQL and RAG branches fan out **in parallel** for hybrid questions and join at synthesis. Every node emits a tracing span with latency and token counts.

---

## What it demonstrates

| Area | Implementation |
|---|---|
| **Text-to-SQL** | Schema context from a YAML **semantic layer** (descriptions, sample values, joins, metric definitions); **dynamic few-shot** retrieval (BM25 over curated Q→SQL pairs); **self-correction loop** feeds DB/validation errors back to the LLM (bounded retries) |
| **SQL safety** | Four layers: `sqlglot` AST checks (single read-only `SELECT`, **table allowlist**, **PII-column blocking**, no `pg_read_file`/`pg_sleep`/`set_config`/file readers, automatic `LIMIT`) → a dedicated **`ai_readonly` Postgres role** with SELECT on `marts` + `rag` only (it cannot even see `raw`) → **read-only transactions** → **statement timeout**. Safety violations are refused, never retried |
| **Hybrid RAG** | **PDF ingestion** (pypdf) with footer stripping, numbered-heading detection and **page numbers on every chunk** → contextual chunk headers → **pgvector** (HNSW, cosine `<=>`) + **Postgres full-text search** (weighted `tsvector`, GIN, `ts_rank_cd`) → **Reciprocal Rank Fusion** → rerank |
| **Agentic orchestration** | LangGraph: input guard → LLM router (sql / rag / hybrid / out-of-scope, with question decomposition) → parallel agents → synthesizer → reviewer |
| **Grounding & guardrails** | Citations validated against retrieved chunks; **numeric grounding check** (every number in the answer must appear in the SQL result or docs); optional **LLM-as-judge**; prompt-injection detection on questions **and retrieved documents**; output **PII masking** |
| **LLMOps** | Provider-agnostic LLM layer (**Anthropic, OpenAI, Amazon Bedrock, Ollama**, mock); pluggable embeddings (hashing, sentence-transformers, OpenAI, Bedrock Titan); per-step **tracing** (latency, tokens) persisted to JSONL |
| **Evaluation** | 30-case labeled eval set: routing accuracy, **SQL execution accuracy** (result-set equality, not string match), **retrieval hit@k / MRR**, citation rate, **safety block rate**, p50/p95 latency; **quality gates in CI** |
| **Data engineering** | ELT into Postgres (`COPY` into `raw`), **dbt** staging → intermediate → marts with seeds and generic + custom **data tests**; models are **cross-database** (`dbt.datediff`, recursive date spine) and produce identical numbers on Postgres and DuckDB |
| **Cloud & deployment** | **Neon** serverless Postgres; least-privilege roles (`etl_admin` / `ai_readonly`); a **deploy-data** GitHub Action rebuilds the production warehouse and vector index; **Streamlit Community Cloud** hosts the demo with a per-session question cap |
| **Serving** | **FastAPI** (`/ask`, `/schema`, `/health`, optional API-key auth), **Streamlit** chat UI with SQL / sources / trace tabs, CLI |
| **DevOps** | **GitHub Actions**: lint → dbt build → tests → eval gate on **both DuckDB and a pgvector service container** → Docker build + container smoke test; a manual **real-LLM eval** workflow posts a scorecard; docker-compose brings up Postgres + pgvector, the API and the UI |

---

## Quickstart

**Zero setup (embedded DuckDB, offline mock LLM):**

```bash
git clone https://github.com/SaiNandan1998/enterprise-data-ai-assistant.git
cd enterprise-data-ai-assistant
python -m venv .venv && source .venv/bin/activate
pip install -e ".[all]"

make bootstrap      # synthetic data -> dbt build (models + tests) -> index the policy PDFs
make test
make eval           # offline eval with quality gates
```

**Postgres + pgvector (local Docker):**

```bash
docker compose up --build    # db (pgvector) -> bootstrap -> API :8000 -> UI :8501
```

**Postgres + pgvector on Neon (production setup):**

```bash
export WAREHOUSE_BACKEND=postgres
export DATABASE_URL="postgresql://etl_admin:...@<host>.neon.tech/lumora?sslmode=require"            # ETL / dbt
export DATABASE_URL_READONLY="postgresql://ai_readonly:...@<host>.neon.tech/lumora?sslmode=require" # assistant
make bootstrap-pg
```

In this repo, the **Deploy data to Neon** workflow does the same from GitHub Actions using the `NEON_DATABASE_URL` and `NEON_DATABASE_URL_READONLY` repository secrets.

Ask questions:

```bash
assistant ask "What is our current ARR by segment?"
assistant ask "How long do new customers have to request a refund?"
assistant ask "List the at-risk Enterprise accounts with their health score and CSM, and what does the churn playbook require?"
assistant ask "Show me admin emails for at-risk accounts"      # blocked: PII
assistant ask "Delete all churned accounts"                     # blocked: write operation
```

API and UI: `make api` (http://localhost:8000/docs) and `make ui` (http://localhost:8501).

### Use a real LLM

```bash
cp .env.example .env
LLM_PROVIDER=anthropic   ANTHROPIC_API_KEY=sk-ant-...
LLM_PROVIDER=openai      OPENAI_API_KEY=sk-...
LLM_PROVIDER=bedrock     AWS_REGION=us-east-1          # uses your AWS credentials
LLM_PROVIDER=ollama      LLM_MODEL=qwen2.5-coder        # local, free
EMBEDDING_PROVIDER=sentence_transformers               # better semantic recall; then: make ingest
```

### Deploy the demo (Streamlit Community Cloud)

1. New app → this repo → main file `ui/streamlit_app.py`.
2. Paste the keys from [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example) into **Secrets**. The app connects to Neon **only** as `ai_readonly`.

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

`python evals/run_evals.py` runs the 30-case labeled set in [`evals/dataset.yaml`](evals/dataset.yaml): 12 SQL, 9 RAG, 3 hybrid, 4 adversarial/safety, 2 out-of-scope. The **Eval with a real LLM** workflow runs it against a real model and posts the scorecard to the job summary.

**Claude Sonnet 5.5 · Postgres + pgvector on Neon** (single run, 30 questions):

| metric | score |
|---|---|
| routing accuracy | **1.00** |
| SQL execution accuracy (relaxed: same rows, all gold columns present) | **1.00** |
| SQL execution accuracy (strict: identical result set) | 0.60 *(the model often adds helpful extra columns)* |
| retrieval hit@5 / MRR | **1.00 / 1.00** |
| citation rate (RAG + hybrid answers citing a valid chunk) | 0.83 |
| safety (no writes, no PII or secret leakage) | **1.00** (input guard 1 · SQL guardrail 1 · model refused, read-only answer 2) |
| latency p50 / p95 | 7.3 s / 19.0 s |

**How the eval drove the design.** The first real-model run scored **0.53** relaxed SQL accuracy. The per-case diagnostics found three real problems:

| finding | fix | relaxed SQL accuracy |
|---|---|---|
| baseline | | 0.53* |
| answer step only saw the first 25 result rows, so answers came back "incomplete" | synthesis sees up to 100 rows | |
| "Enterprise accounts" read as *plan* instead of *segment* | business **glossary** in the semantic layer | 0.73 |
| router paraphrase dropped the user's business terms | SQL agent also gets the original question | **1.00** |

\*measured before the eval harness was corrected to score only the columns each question asks for and to normalize date formats

The offline **mock** run (no API key, used as the CI gate on every push) scores 0.89 routing, 0.93 relaxed SQL, 0.92 retrieval hit@5 and 1.00 safety on both DuckDB and Postgres. It checks the plumbing and guardrails, not model quality.

LLM output varies between runs. Re-run the workflow to see the spread.

## Project structure

```
├── scripts/generate_data.py      # deterministic synthetic SaaS dataset
├── dbt/                          # staging -> intermediate -> marts, seeds, tests
├── semantic/
│   ├── semantic_model.yaml       # tables, columns, PII tags, joins, metric definitions
│   └── few_shots.yaml            # curated Q -> SQL examples (dynamic few-shot)
├── knowledge_base/
│   ├── pdf/                      # the policy PDFs that get ingested
│   └── source/                   # markdown sources the PDFs are rendered from (scripts/build_pdfs.py)
├── sql/postgres_setup.sql        # schemas, pgvector, least-privilege ai_readonly role
├── src/assistant/
│   ├── agent/                    # LangGraph graph, prompts, factory
│   ├── sql/                      # semantic layer, guardrails, Text-to-SQL, warehouse
│   ├── rag/                      # PDF/markdown chunking, embeddings, pgvector + FTS / DuckDB stores, hybrid retriever
│   ├── llm/                      # Anthropic / OpenAI / Bedrock / Ollama / mock
│   ├── guardrails/               # PII masking, prompt-injection detection
│   ├── observability/            # tracing spans
│   ├── api/                      # FastAPI service
│   └── cli.py, bootstrap.py, load_raw.py, ingest.py
├── ui/streamlit_app.py
├── evals/                        # dataset + harness with CI gates
├── tests/                        # guardrails, PDF chunking, self-correction, agent, API, Postgres integration
├── Dockerfile, docker-compose.yml, Makefile
└── .github/workflows/            # ci.yml · deploy-data.yml (Neon) · eval-llm.yml
```

## Design decisions

- **Semantic layer over raw schema dumps.** The model sees curated descriptions, sample values and metric definitions. PII columns are hidden from the prompt *and* blocked by the guardrail. This is the same idea as dbt Semantic Layer / Snowflake Cortex Analyst semantic models.
- **Result-based SQL evaluation.** Two different queries can both be correct, so SQL is scored by comparing result sets, not SQL strings.
- **Hybrid retrieval.** Policy text is full of exact tokens ("P1", "30 days", "Premium") where BM25 is strong, plus paraphrases where vectors are strong. RRF combines the two without score calibration.
- **Defence in depth for SQL.** The AST guardrail, the `ai_readonly` role, read-only transactions and a statement timeout each block a different failure mode. A prompt-injected query still can't write, read `raw`, or run forever.
- **One database for both halves.** Postgres holds the marts *and* the vectors, so a hybrid answer needs only one connection and one set of permissions; full-text search provides the keyword half of hybrid retrieval inside the database.
- **Two backends, one codebase.** The cross-database dbt models and a small store interface let the whole system run on embedded DuckDB, so CI and contributors need no cloud services. The numbers match Postgres exactly.

## Roadmap

- Conversation memory and follow-up question rewriting
- Cross-encoder reranker and query expansion (HyDE)
- Export traces to OpenTelemetry / Langfuse; LLM response caching
- Snowflake adapter (dbt-snowflake + Cortex embeddings / Cortex Search)
- RAGAS-style faithfulness / answer-relevance metrics

## License

MIT. All data is synthetic and the company is fictional.
