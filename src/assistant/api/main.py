"""FastAPI service. Run: uvicorn assistant.api.main:app --reload"""

from __future__ import annotations

import os
import time
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from assistant import __version__
from assistant.agent.factory import get_assistant
from assistant.config import get_settings
from assistant.sql.scope import AccessScope
from assistant.sql.semantic import load_semantic_model

app = FastAPI(
    title="Enterprise Data & AI Assistant",
    version=__version__,
    description="Hybrid RAG + Text-to-SQL over a dbt/DuckDB warehouse and policy documents.",
)


def require_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = os.getenv("API_KEY")
    if expected and x_api_key != expected:
        raise HTTPException(status_code=401, detail="invalid API key")


class Turn(BaseModel):
    question: str = Field(..., max_length=2000)
    answer: str | None = Field(default=None, max_length=4000)


class AskRequest(BaseModel):
    question: str = Field(
        ...,
        min_length=3,
        max_length=2000,
        examples=["Which Enterprise accounts breached SLA in October 2026 and what credits apply?"],
    )
    history: list[Turn] = Field(default_factory=list, max_length=10, description="Earlier turns, oldest first")
    # Demo only: in production the scope comes from the caller's SSO identity, never from the request body.
    csm_owner: str | None = Field(default=None, max_length=100, description="Restrict rows to this CSM's accounts")
    include_trace: bool = True


class AskResponse(BaseModel):
    question: str
    interpreted_as: str | None = None
    scope: str | None = None
    assumptions: list[str] = []
    route: str | None
    route_reason: str | None
    answer: str | None
    citations: list[str]
    sql: dict[str, Any] | None
    sources: list[dict[str, Any]]
    review: dict[str, Any]
    warnings: list[str]
    trace: dict[str, Any] | None


@app.get("/health")
def health() -> dict:
    s = get_settings()
    return {
        "status": "ok",
        "version": __version__,
        "llm_provider": s.llm_provider,
        "embedding_provider": s.embedding_provider,
        "warehouse_ready": s.duckdb_path.exists(),
        "index_ready": s.vector_db_path.exists(),
    }


@app.get("/schema", dependencies=[Depends(require_key)])
def schema() -> dict:
    sem = load_semantic_model(get_settings().semantic_model_path)
    return {
        "tables": [
            {
                "name": t["name"],
                "description": t["description"],
                "columns": [c["name"] for c in t["columns"] if not c.get("pii")],
            }
            for t in sem.tables
        ],
        "metrics": sem.raw.get("metrics", []),
    }


@app.post("/ask", response_model=AskResponse, dependencies=[Depends(require_key)])
def ask(req: AskRequest) -> AskResponse:
    t0 = time.perf_counter()
    try:
        scope = AccessScope(f"CSM: {req.csm_owner} (own accounts only)", req.csm_owner) if req.csm_owner else None
        r = get_assistant().ask(req.question, [t.model_dump() for t in req.history], scope)
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    if not req.include_trace:
        r["trace"] = None
    else:
        r["trace"]["api_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    return AskResponse(**r)
