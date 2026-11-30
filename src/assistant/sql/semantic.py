"""Loads the semantic layer and renders it into compact prompt context."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml


@dataclass
class SemanticModel:
    raw: dict

    def available(self, existing: set[str]) -> SemanticModel:
        """Drop `optional` tables (e.g. the streaming pipeline's realtime.*) that are not in the database,
        so the model is never offered a table it cannot query."""
        raw = dict(self.raw)
        raw["tables"] = [t for t in self.tables if not t.get("optional") or t["name"].lower() in existing]
        names = {t["name"].lower() for t in raw["tables"]}
        raw["relationships"] = [
            r
            for r in self.raw.get("relationships", [])
            if all(".".join(side.strip().split(".")[:2]).lower() in names for side in r.split("="))
        ]
        return SemanticModel(raw)

    @property
    def tables(self) -> list[dict]:
        return self.raw["tables"]

    @property
    def allowed_tables(self) -> set[str]:
        return {t["name"].lower() for t in self.tables}

    @property
    def pii_columns(self) -> set[str]:
        return {c["name"].lower() for t in self.tables for c in t["columns"] if c.get("pii")}

    @property
    def tables_with_pii(self) -> set[str]:
        return {t["name"].lower() for t in self.tables if any(c.get("pii") for c in t["columns"])}

    def render(self, dialect: str | None = None) -> str:
        d = {"postgres": "PostgreSQL", "duckdb": "DuckDB"}.get(dialect or self.raw.get("dialect", "duckdb"), dialect)
        lines = [f"Dialect: {d}. Data is as of {self.raw.get('as_of_date')}.", ""]
        for t in self.tables:
            lines.append(f"TABLE {t['name']} -- {t['description']} (PK: {t.get('primary_key')})")
            for c in t["columns"]:
                if c.get("pii"):
                    continue  # never show PII columns to the model
                extra = []
                if c.get("description"):
                    extra.append(c["description"])
                if c.get("sample_values"):
                    extra.append("values: " + ", ".join(map(str, c["sample_values"])))
                lines.append(f"  - {c['name']} {c['type']}" + (f"  -- {'; '.join(extra)}" if extra else ""))
            lines.append("")
        lines.append("JOINS:")
        lines += [f"  - {r}" for r in self.raw.get("relationships", [])]
        if self.raw.get("glossary"):
            lines.append("\nBUSINESS GLOSSARY (follow exactly):")
            lines += [f"  - {g['term']}: {g['meaning']}" for g in self.raw["glossary"]]
        lines.append("\nMETRIC DEFINITIONS:")
        lines += [f"  - {m['name']}: {m['definition']}" for m in self.raw.get("metrics", [])]
        return "\n".join(lines)


@lru_cache
def load_semantic_model(path: Path) -> SemanticModel:
    return SemanticModel(yaml.safe_load(Path(path).read_text()))
