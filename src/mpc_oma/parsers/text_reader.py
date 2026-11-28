"""Plain text / Markdown / CSV / JSON readers (text is decoded, never evaluated)."""

from __future__ import annotations

from pathlib import Path

_ENCODINGS = ("utf-8-sig", "utf-16", "cp1252", "latin-1")


def decode_bytes(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def read_text_file(path: Path) -> str:
    text = decode_bytes(path.read_bytes())
    if "\x00" in text:
        raise ValueError("file looks binary (contains NUL bytes)")
    return text.replace("\r\n", "\n").replace("\r", "\n")
