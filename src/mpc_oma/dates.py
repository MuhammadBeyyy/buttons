"""Deadline parsing.

Deadlines arrive in many shapes ("31st December 2026", "Dec 31, 2026",
"31/12/2026", "Rolling", "TBA"). The parser never invents a date: when a
date is incomplete or could be read two ways it is marked AMBIGUOUS.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from typing import Optional

from mpc_oma.enums import DeadlineType

MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9, "october": 10,
    "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
_M = r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?"
_D = r"(\d{1,2})(?:st|nd|rd|th)?"
_Y = r"((?:19|20)\d{2})"

_ISO = re.compile(r"\b" + _Y + r"-(\d{1,2})-(\d{1,2})\b")
_DMY = re.compile(r"\b" + _D + r"\s*(?:of\s+)?" + _M + r",?\s+" + _Y + r"\b", re.I)
_MDY = re.compile(r"\b" + _M + r"\s+" + _D + r",?\s+" + _Y + r"\b", re.I)
_NUM = re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.]((?:19|20)?\d{2})\b")
_DM = re.compile(r"\b" + _D + r"\s*(?:of\s+)?" + _M + r"(?!\s*,?\s*\d)", re.I)
_MD = re.compile(r"\b" + _M + r"\s+" + _D + r"\b(?!\s*,?\s*\d{4})", re.I)
_MY = re.compile(r"\b" + _M + r",?\s+" + _Y + r"\b", re.I)

_ONGOING = re.compile(
    r"\b(ongoing|open all year|all year round|year[- ]round|always open|no deadline|"
    r"continuous(?:ly)?|anytime|any time|self[- ]paced|open indefinitely|evergreen)\b",
    re.I,
)
_ROLLING = re.compile(r"\brolling\b", re.I)
_UNKNOWN = re.compile(
    r"^\s*(tba|tbd|tbc|to be announced|to be confirmed|varies|various|not specified|not stated|"
    r"unknown|n/?a|none|nil|check (?:the )?(?:official )?website|see website|-|—)\s*\.?\s*$",
    re.I,
)
_OPENING = re.compile(r"\b(opens?|opening|starts?|begins?|commences?|launch(?:es)?)\b", re.I)
_CLOSING = re.compile(r"\b(deadline|close[sd]?|closing|until|by|before|ends?|due|last day)\b", re.I)


@dataclass
class DeadlineInfo:
    type: DeadlineType
    date: Optional[date]
    text: str
    note: Optional[str] = None


def _safe_date(y: int, m: int, d: int) -> Optional[date]:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_deadline(text: Optional[str]) -> DeadlineInfo:
    raw = (text or "").strip()
    if not raw:
        return DeadlineInfo(DeadlineType.UNKNOWN, None, "", "No deadline provided")
    if _UNKNOWN.match(raw):
        return DeadlineInfo(DeadlineType.UNKNOWN, None, raw, "Deadline not announced")

    found = _find_date(raw)
    if found is not None:
        d, kind, note = found
        if _OPENING.search(raw) and not _CLOSING.search(raw):
            return DeadlineInfo(
                DeadlineType.UNKNOWN, None, raw, "Text gives an opening/start date, not a closing date"
            )
        if kind == DeadlineType.FIXED and _ROLLING.search(raw):
            note = "Rolling applications with a final deadline"
        return DeadlineInfo(kind, d, raw, note)

    if _ROLLING.search(raw):
        return DeadlineInfo(DeadlineType.ROLLING, None, raw, "Applications reviewed on a rolling basis")
    if _ONGOING.search(raw):
        return DeadlineInfo(DeadlineType.ONGOING, None, raw, "Ongoing / no fixed deadline")
    return DeadlineInfo(DeadlineType.AMBIGUOUS, None, raw, "Could not read a date from the deadline text")


def _find_date(raw: str) -> Optional[tuple[Optional[date], DeadlineType, Optional[str]]]:
    if m := _ISO.search(raw):
        d = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            return d, DeadlineType.FIXED, None
    if m := _DMY.search(raw):
        d = _safe_date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
        if d:
            return d, DeadlineType.FIXED, None
    if m := _MDY.search(raw):
        d = _safe_date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))
        if d:
            return d, DeadlineType.FIXED, None
    if m := _NUM.search(raw):
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if a > 12 and b <= 12:
            d = _safe_date(y, b, a)
            return (d, DeadlineType.FIXED, None) if d else None
        if b > 12 and a <= 12:
            d = _safe_date(y, a, b)
            return (d, DeadlineType.FIXED, "Written month-first") if d else None
        d = _safe_date(y, b, a)
        if d and a == b:
            return d, DeadlineType.FIXED, None
        if d:
            return d, DeadlineType.AMBIGUOUS, "Numeric date read as day/month; confirm it is not month/day"
    if m := _MY.search(raw):
        y, mo = int(m.group(2)), MONTHS[m.group(1).lower()]
        last = calendar.monthrange(y, mo)[1]
        return date(y, mo, last), DeadlineType.AMBIGUOUS, "Only month and year given"
    if _DM.search(raw) or _MD.search(raw):
        return None, DeadlineType.AMBIGUOUS, "Year not stated"
    return None


def format_deadline(d: Optional[date], dtype: str, text: Optional[str], note: Optional[str] = None) -> str:
    """Publication wording for a deadline."""
    t = (text or "").strip()
    if dtype == DeadlineType.FIXED.value and d:
        out = f"{d.day} {d.strftime('%B %Y')} ({d.strftime('%A')})"
        if note and "Rolling" in note:
            out += "; applications are reviewed on a rolling basis"
        return out
    if dtype == DeadlineType.ROLLING.value:
        return "Rolling (applications reviewed as they arrive)" + (f": {t}" if t and t.lower() != "rolling" else "")
    if dtype == DeadlineType.ONGOING.value:
        return "Ongoing (no fixed deadline)"
    if t:
        return t
    return "Not stated. Check the official source"
