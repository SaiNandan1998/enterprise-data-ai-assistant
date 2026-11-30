"""Render the markdown policy sources (knowledge_base/source/*.md) into the PDFs the RAG
pipeline ingests (knowledge_base/pdf/*.pdf). Real companies keep policies as PDFs; the
markdown sources are kept so the documents stay diff-able in git."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from assistant.rag.chunking import parse_front_matter  # noqa: E402

ASCII = str.maketrans({"–": "-", "—": "-", "’": "'", "“": '"', "”": '"', "×": "x", "→": "->"})


def clean(s: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"\1", s).translate(ASCII)


class PolicyPDF(FPDF):
    def __init__(self, title: str):
        super().__init__(format="Letter")
        self.doc_title = title
        self.set_margins(22, 20, 22)
        self.set_auto_page_break(True, 20)

    def footer(self):
        self.set_y(-14)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(120)
        self.cell(0, 8, f"Lumora Analytics - {self.doc_title} - Internal - Page {self.page_no()}", align="C")


def render(md_path: Path, out_dir: Path) -> Path:
    meta, body = parse_front_matter(md_path.read_text())
    title = meta.get("title", md_path.stem)
    pdf = PolicyPDF(title)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 17)
    pdf.multi_cell(0, 9, clean(title), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(90)
    pdf.cell(
        0,
        6,
        f"Doc ID: {meta.get('doc_id')} | Owner: {meta.get('owner')} | Effective: {meta.get('effective')}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_text_color(0)
    pdf.ln(3)

    section_no, table_rows = 0, []

    def flush_table():
        if not table_rows:
            return
        pdf.set_font("Helvetica", "", 9.5)
        with pdf.table(line_height=6, first_row_as_headings=True) as t:
            for r in table_rows:
                row = t.row()
                for cell in r:
                    row.cell(clean(cell))
        pdf.ln(3)
        table_rows.clear()

    for line in body.splitlines():
        s = line.strip()
        if s.startswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in cells):
                table_rows.append(cells)
            continue
        flush_table()
        if not s:
            pdf.ln(2)
        elif s.startswith("# "):
            continue  # title already rendered
        elif s.startswith("## "):
            section_no += 1
            pdf.ln(2)
            pdf.set_font("Helvetica", "B", 12.5)
            pdf.multi_cell(0, 7, f"{section_no}. {clean(s[3:])}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        else:
            bullet = re.match(r"^(- |\d+\. )(.*)", s)
            pdf.set_font("Helvetica", "", 10.5)
            if bullet:
                mark = "-" if bullet.group(1) == "- " else bullet.group(1).strip()
                pdf.set_x(pdf.l_margin + 4)
                pdf.multi_cell(0, 5.6, f"{mark} {clean(bullet.group(2))}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            else:
                pdf.multi_cell(0, 5.6, clean(s), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    flush_table()
    out = out_dir / f"{md_path.stem}.pdf"
    pdf.set_title(title)
    pdf.set_creation_date(__import__("datetime").datetime(2026, 1, 1, tzinfo=__import__("datetime").UTC))
    pdf.output(str(out))
    return out


def main() -> None:
    src, out = ROOT / "knowledge_base" / "source", ROOT / "knowledge_base" / "pdf"
    out.mkdir(parents=True, exist_ok=True)
    for p in sorted(src.glob("*.md")):
        print("rendered", render(p, out).relative_to(ROOT))


if __name__ == "__main__":
    main()
