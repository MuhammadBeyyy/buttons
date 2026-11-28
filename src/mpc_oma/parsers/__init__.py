"""File readers. Every reader turns a file into plain text that is stored
verbatim in the database; nothing in an imported file is ever executed."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from mpc_oma.parsers.docx_reader import read_docx
from mpc_oma.parsers.pdf_reader import read_pdf
from mpc_oma.parsers.text_reader import read_text_file

SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".txt": "text",
    ".text": "text",
    ".md": "markdown",
    ".markdown": "markdown",
    ".csv": "csv",
    ".json": "json",
    ".docx": "docx",
    ".pdf": "pdf",
}


class ImportFileError(Exception):
    """Raised for files that cannot be imported safely."""


@dataclass
class LoadedSource:
    path: Path
    source_type: str
    content: str
    size_bytes: int


def detect_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ImportFileError(
            f"Unsupported file type '{ext or '(none)'}'. Supported: "
            + ", ".join(sorted(SUPPORTED_EXTENSIONS))
        )
    return SUPPORTED_EXTENSIONS[ext]


def load_file(path: Path, max_bytes: int) -> LoadedSource:
    """Validate and read one file into text."""
    if path.is_symlink():
        raise ImportFileError(f"{path.name}: symbolic links are not imported (safety)")
    if not path.is_file():
        raise ImportFileError(f"{path}: not a regular file")
    size = path.stat().st_size
    if size == 0:
        raise ImportFileError(f"{path.name}: file is empty")
    if size > max_bytes:
        raise ImportFileError(f"{path.name}: {size / 1e6:.1f} MB exceeds the {max_bytes / 1e6:.0f} MB limit")
    stype = detect_type(path)
    try:
        if stype == "docx":
            content = read_docx(path)
        elif stype == "pdf":
            content = read_pdf(path)
        else:
            content = read_text_file(path)
    except ImportFileError:
        raise
    except Exception as exc:  # malformed files must not crash the app
        raise ImportFileError(f"{path.name}: could not be read ({type(exc).__name__}: {exc})") from exc
    if not content.strip():
        raise ImportFileError(f"{path.name}: no readable text found")
    return LoadedSource(path=path, source_type=stype, content=content, size_bytes=size)


def iter_importable(directory: Path) -> list[Path]:
    """Supported files in a folder (recursively), skipping hidden and temp files."""
    files: list[Path] = []
    for p in sorted(directory.rglob("*")):
        rel = p.relative_to(directory)
        if any(part.startswith(".") for part in rel.parts) or p.name.startswith("~$"):
            continue
        if p.is_file() and not p.is_symlink() and p.suffix.lower() in SUPPORTED_EXTENSIONS:
            files.append(p)
    return files
