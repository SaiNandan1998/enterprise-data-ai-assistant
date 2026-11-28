"""Markdown-aware chunking: split on headings first (keeps tables/sections intact),
then window long sections by characters with overlap. Each chunk carries its heading path."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    text: str
    metadata: dict = field(default_factory=dict)

    @property
    def embed_text(self) -> str:
        # Contextual chunk header: prepend title + section so chunks are self-describing.
        return f"{self.title} > {self.section}\n{self.text}"


def parse_front_matter(raw: str) -> tuple[dict, str]:
    if raw.startswith("---"):
        _, fm, body = raw.split("---", 2)
        return yaml.safe_load(fm) or {}, body.strip()
    return {}, raw


def split_sections(body: str) -> list[tuple[str, str]]:
    sections, current, buf = [], "Overview", []
    for line in body.splitlines():
        m = re.match(r"^(#{1,3})\s+(.*)", line)
        if m:
            if "".join(buf).strip():
                sections.append((current, "\n".join(buf).strip()))
            current, buf = m.group(2).strip(), []
        else:
            buf.append(line)
    if "".join(buf).strip():
        sections.append((current, "\n".join(buf).strip()))
    return sections


def _tail(text: str, overlap: int) -> str:
    """Last ~overlap characters, starting at a word boundary."""
    if overlap <= 0 or len(text) <= overlap:
        return text if overlap > 0 else ""
    tail = text[-overlap:]
    cut = tail.find(" ")
    return tail[cut + 1 :] if cut != -1 else tail


def window(text: str, size: int, overlap: int) -> list[str]:
    if len(text) <= size:
        return [text]
    paras, out, cur = text.split("\n\n"), [], ""
    for p in paras:
        if len(cur) + len(p) + 2 <= size:
            cur = f"{cur}\n\n{p}" if cur else p
            continue
        if cur:
            out.append(cur)
            cur = (_tail(cur, overlap) + "\n\n" + p) if overlap else p
        else:
            cur = p
        while len(cur) > size:  # very long paragraph
            out.append(cur[:size])
            cur = _tail(cur[:size], overlap) + cur[size:]
    if cur.strip():
        out.append(cur)
    return out


def chunk_document(path: Path, size: int = 700, overlap: int = 120) -> list[Chunk]:
    meta, body = parse_front_matter(path.read_text())
    doc_id = meta.get("doc_id", path.stem)
    title = meta.get("title", path.stem.replace("_", " ").title())
    chunks: list[Chunk] = []
    for section, text in split_sections(body):
        if section == title and len(text) < 40:
            continue
        for piece in window(text, size, overlap):
            chunks.append(
                Chunk(
                    f"{doc_id}#{len(chunks)}",
                    doc_id,
                    title,
                    section,
                    piece.strip(),
                    {k: str(v) for k, v in meta.items()} | {"source": path.name},
                )
            )
    return chunks
