"""Document loading + chunking.

- PDFs (default): pypdf text extraction, footer stripping, numbered-heading detection,
  page numbers kept on every chunk for citations.
- Markdown: split on headings.
Long sections are windowed by characters with word-boundary overlap. Each chunk carries a
contextual header (title > section) that is embedded with it."""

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
    def page(self) -> int | None:
        p = self.metadata.get("page")
        return int(p) if p not in (None, "") else None

    @property
    def embed_text(self) -> str:
        return f"{self.title} > {self.section}\n{self.text}"


# ----------------------------------------------------------------------------- shared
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
    paras, out, cur = text.split("\n"), [], ""
    for p in paras:
        if len(cur) + len(p) + 1 <= size:
            cur = f"{cur}\n{p}" if cur else p
            continue
        if cur:
            out.append(cur)
            cur = (_tail(cur, overlap) + "\n" + p) if overlap else p
        else:
            cur = p
        while len(cur) > size:  # very long paragraph
            out.append(cur[:size])
            cur = _tail(cur[:size], overlap) + cur[size:]
    if cur.strip():
        out.append(cur)
    return out


# ----------------------------------------------------------------------------- markdown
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


def chunk_markdown(path: Path, size: int = 700, overlap: int = 120) -> list[Chunk]:
    meta, body = parse_front_matter(path.read_text())
    doc_id = meta.get("doc_id", path.stem)
    title = meta.get("title", path.stem.replace("_", " ").title())
    chunks: list[Chunk] = []
    for section, text in split_sections(body):
        text = re.sub(r"\n{2,}", "\n", text)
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


# ----------------------------------------------------------------------------- PDF
_FOOTER = re.compile(r"^Lumora Analytics - .* - Page \d+$")
_DOCMETA = re.compile(r"^Doc ID:\s*(?P<doc_id>[\w-]+)\s*\|\s*Owner:\s*(?P<owner>.*?)\s*\|\s*Effective:\s*(?P<eff>\S+)")
_HEADING = re.compile(r"^(\d+)\.\s+([A-Z][^.]{2,70})$")
_ITEM = re.compile(r"^(- |\d+\. )")


def chunk_pdf(path: Path, size: int = 700, overlap: int = 120) -> list[Chunk]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    title, meta = None, {"source": path.name}
    sections: list[tuple[str, int, list[str]]] = []  # (section, start_page, lines)
    current, expected = ("Overview", 1, []), 1
    for page_no, page in enumerate(reader.pages, start=1):
        for raw in (page.extract_text() or "").splitlines():
            line = raw.strip()
            if not line or _FOOTER.match(line):
                continue
            if title is None:
                title = line
                continue
            m = _DOCMETA.match(line)
            if m and "doc_id" not in meta:
                meta.update(doc_id=m["doc_id"], owner=m["owner"], effective=m["eff"])
                continue
            h = _HEADING.match(line)
            if h and int(h.group(1)) == expected:  # numbered section headings are sequential
                sections.append(current)
                current, expected = (h.group(2).strip(), page_no, []), expected + 1
                continue
            current[2].append((page_no, line))
    sections.append(current)

    doc_id = meta.get("doc_id", path.stem)
    chunks: list[Chunk] = []
    for section, _, lines in sections:
        if not lines:
            continue
        # re-join hard-wrapped lines: a new paragraph starts at a list marker
        paras: list[tuple[int, str]] = []
        for pg, ln in lines:
            if paras and not _ITEM.match(ln) and not paras[-1][1].endswith(":"):
                paras[-1] = (paras[-1][0], paras[-1][1] + " " + ln)
            else:
                paras.append((pg, ln))
        text = "\n".join(p for _, p in paras)
        first_page = {p: pg for pg, p in paras}
        for piece in window(text, size, overlap):
            first_line = piece.strip().split("\n")[0]
            page = next((pg for p, pg in first_page.items() if first_line in p or p in first_line), paras[0][0])
            chunks.append(
                Chunk(
                    f"{doc_id}#{len(chunks)}",
                    doc_id,
                    title or path.stem,
                    section,
                    piece.strip(),
                    meta | {"page": str(page)},
                )
            )
    return chunks


def load_documents(kb_dir: Path, fmt: str = "pdf", size: int = 700, overlap: int = 120) -> list[Chunk]:
    kb_dir = Path(kb_dir)
    if fmt == "pdf":
        files = sorted((kb_dir / "pdf").glob("*.pdf"))
        return [c for f in files for c in chunk_pdf(f, size, overlap)]
    files = sorted((kb_dir / "source").glob("*.md"))
    return [c for f in files for c in chunk_markdown(f, size, overlap)]


# backwards-compatible name
chunk_document = chunk_markdown
