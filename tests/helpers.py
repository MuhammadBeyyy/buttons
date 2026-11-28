"""Test helpers: build DOCX and PDF research files without extra tools."""

from __future__ import annotations

from pathlib import Path

from docx import Document

from mpc_oma.publish.docx_writer import add_hyperlink


def make_docx(path: Path) -> Path:
    doc = Document()
    doc.add_heading("Scholarships", level=1)
    doc.add_heading("Crescent Merit Scholarship", level=2)
    doc.add_paragraph("Organizer: Crescent Education Fund")
    doc.add_paragraph("Who Can Apply: Nigerian students awaiting admission into a Nigerian university.")
    doc.add_paragraph("What It Offers: A one-off grant of ₦250,000 towards first-year fees.")
    doc.add_paragraph("Deadline: 31 May 2026")
    p = doc.add_paragraph("Application Link: ")
    add_hyperlink(p, "https://crescent-fund.example.org/apply", "Apply here", "Calibri")
    doc.add_heading("Free Courses", level=1)
    table = doc.add_table(rows=2, cols=4)
    for cell, text in zip(table.rows[0].cells, ("Course", "Provider", "Cost", "Link")):
        cell.text = text
    for cell, text in zip(table.rows[1].cells, ("Intro to Statistics", "OpenSkills Academy", "Free",
                                                 "https://openskills.example.org/stats")):
        cell.text = text
    doc.save(str(path))
    return path


def make_pdf(path: Path, lines: list[str]) -> Path:
    """Minimal single-page text PDF (Helvetica), enough for pypdf extraction."""
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    content = "BT /F1 11 Tf 50 780 Td 14 TL " + " ".join(f"({esc(l)}) Tj T*" for l in lines) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(out)
    return path
