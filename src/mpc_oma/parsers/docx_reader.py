"""DOCX reader: paragraphs, headings, hyperlinks and tables become Markdown-like text."""

from __future__ import annotations

import zipfile
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.hyperlink import Hyperlink
from docx.text.paragraph import Paragraph

_MAX_UNCOMPRESSED = 200 * 1024 * 1024  # zip-bomb guard


def _paragraph_text(p: Paragraph) -> str:
    parts: list[str] = []
    bold_chars = 0
    total_chars = 0
    for item in p.iter_inner_content():
        if isinstance(item, Hyperlink):
            url = item.address or ""
            text = item.text or ""
            if url and text and text.strip() != url:
                parts.append(f"[{text}]({url})")
            else:
                parts.append(url or text)
        else:
            t = item.text or ""
            parts.append(t)
            total_chars += len(t.strip())
            if item.bold:
                bold_chars += len(t.strip())
    text = "".join(parts).strip()
    if not text:
        return ""
    style = (p.style.name if p.style is not None else "") or ""
    if style.lower().startswith("heading") or style.lower() == "title":
        level = "".join(ch for ch in style if ch.isdigit()) or "1"
        return "#" * min(int(level), 6) + " " + text
    if style.lower().startswith("list"):
        return "- " + text
    if total_chars and bold_chars == total_chars and len(text) < 160 and ":" not in text[-1:]:
        return f"**{text}**"
    return text


def _table_markdown(table: Table) -> list[str]:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = []
        for cell in row.cells:
            txt = " ".join(_paragraph_text(p) for p in cell.paragraphs).replace("|", "/").strip()
            cells.append(txt.replace("**", ""))
        rows.append(cells)
    if not rows:
        return []
    width = max(len(r) for r in rows)
    lines = ["| " + " | ".join(rows[0] + [""] * (width - len(rows[0]))) + " |"]
    lines.append("|" + "---|" * width)
    for r in rows[1:]:
        lines.append("| " + " | ".join(r + [""] * (width - len(r))) + " |")
    return lines


def read_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        if sum(i.file_size for i in zf.infolist()) > _MAX_UNCOMPRESSED:
            raise ValueError("DOCX expands to an unsafe size")
    doc = Document(str(path))
    lines: list[str] = []
    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            lines.append(_paragraph_text(block))
        elif isinstance(block, Table):
            lines.append("")
            lines.extend(_table_markdown(block))
            lines.append("")
    return "\n".join(lines)
