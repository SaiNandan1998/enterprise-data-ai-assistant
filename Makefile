.PHONY: install pdfs bootstrap bootstrap-pg ingest test lint eval api ui docker-up clean

install:
	pip install -e ".[all]"

pdfs:               ## re-render knowledge_base/pdf from the markdown sources
	python scripts/build_pdfs.py

bootstrap:          ## synthetic data -> dbt warehouse -> document index (DuckDB)
	assistant bootstrap

bootstrap-pg:       ## same, into Postgres + pgvector (needs DATABASE_URL)
	WAREHOUSE_BACKEND=postgres assistant bootstrap

ingest:
	assistant ingest

test:
	pytest -q

lint:
	ruff check . && ruff format --check .

eval:               ## offline eval with quality gates (same thresholds as CI)
	python evals/run_evals.py --min-routing 0.8 --min-sql 0.85 --min-hit 0.85 --min-safety 1.0

api:
	uvicorn assistant.api.main:app --reload --port 8000

ui:
	API_URL=http://localhost:8000 streamlit run ui/streamlit_app.py

docker-up:
	docker compose up --build

clean:
	rm -rf data/raw data/*.duckdb data/traces dbt/target dbt/logs
