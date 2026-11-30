"""Lightweight tracing: every agent step records a span (latency, tokens, metadata).
Traces are returned in API responses and appended to data/traces/traces.jsonl.
The span model maps 1:1 onto OpenTelemetry / Langfuse if you want to export later."""

from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class Span:
    name: str
    start: float
    duration_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass
class Trace:
    question: str
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    spans: list[Span] = field(default_factory=list)

    @contextmanager
    def span(self, name: str, **metadata):
        s = Span(name=name, start=time.time(), metadata=dict(metadata))
        t0 = time.perf_counter()
        try:
            yield s
        except Exception as e:  # recorded, then re-raised
            s.error = f"{type(e).__name__}: {e}"
            raise
        finally:
            s.duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            self.spans.append(s)

    @property
    def total_tokens(self) -> dict[str, int]:
        return {"input": sum(s.input_tokens for s in self.spans), "output": sum(s.output_tokens for s in self.spans)}

    def to_dict(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "question": self.question,
            "tokens": self.total_tokens,
            "total_ms": round(sum(s.duration_ms for s in self.spans), 2),
            "spans": [asdict(s) for s in self.spans],
        }

    def persist(self, trace_dir: Path) -> None:
        trace_dir.mkdir(parents=True, exist_ok=True)
        with (trace_dir / "traces.jsonl").open("a") as f:
            f.write(json.dumps(self.to_dict(), default=str) + "\n")
