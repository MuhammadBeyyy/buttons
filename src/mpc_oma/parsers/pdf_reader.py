"""PDF reader (text-based PDFs only; scanned images are not OCR'd)."""

from __future__ import annotations

from pathlib import Path

_MAX_PAGES = 300


def read_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise ValueError("PDF support needs the 'pypdf' package (pip install pypdf)") from exc
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        raise ValueError("PDF is encrypted")
    pages = []
    for i, page in enumerate(reader.pages):
        if i >= _MAX_PAGES:
            break
        pages.append(page.extract_text() or "")
    text = "\n\n".join(pages)
    if not text.strip():
        raise ValueError("PDF has no extractable text (it may be a scanned image)")
    return text
