"""Local file logging. Logs never contain imported research text, and any
string that looks like a credential is redacted."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRET = re.compile(
    r"(?i)((?:api[_-]?key|token|secret|password|passwd|authorization|bearer)\s*[:=]?\s*)([^\s,;]+)"
    r"|(sk-[A-Za-z0-9_-]{10,})|(AKIA[0-9A-Z]{16})"
)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        red = _SECRET.sub(lambda m: (m.group(1) or "") + "[REDACTED]", msg)
        if red != msg:
            record.msg, record.args = red, ()
        return True


def setup_logging(logs_dir: Path, verbose: bool = False) -> None:
    logger = logging.getLogger("mpc_oma")
    if logger.handlers:
        return
    logger.setLevel(logging.DEBUG if verbose else logging.INFO)
    logs_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(logs_dir / "oma.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())
    logger.addHandler(handler)
    logger.propagate = False
