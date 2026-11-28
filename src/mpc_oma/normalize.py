"""Text, title and URL normalisation helpers."""

from __future__ import annotations

import re
import unicodedata
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>()\[\]{}\"'`|]+", re.IGNORECASE)
_TRAILING_PUNCT = ".,;:!?)]}>'\"*_"
_TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src", "igshid", "si"}

_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}(?:\s*[/-]\s*(?:19|20)?\d{2})?\b")
_CYCLE_RE = re.compile(
    r"\b(?:cohort|batch|edition|cycle|intake|class|season)\s*(?:of\s*)?\d+\b"
    r"|\b\d+(?:st|nd|rd|th)\s+(?:edition|cohort|cycle|intake|batch)\b",
    re.IGNORECASE,
)
_STOPWORDS = {"the", "a", "an"}
_SPELLING = {
    "programme": "program",
    "programmes": "programs",
    "organisation": "organization",
    "organisations": "organizations",
    "centre": "center",
    "fellowships": "fellowship",
    "scholarships": "scholarship",
    "internships": "internship",
    "awards": "award",
    "prizes": "prize",
}


def ascii_fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


def clean_whitespace(text: Optional[str]) -> str:
    if not text:
        return ""
    text = text.replace(" ", " ").replace("​", "")
    return re.sub(r"\s+", " ", text).strip()


_MD_LINK = re.compile(r"\[([^\]]*)\]\((\s*(?:https?://|www\.)[^)\s]+)\s*\)")


def replace_markdown_links(text: str, label_words: Optional[set[str]] = None) -> str:
    """Turn ``[text](url)`` into ``text: url`` (for labels) or ``text (url)``."""

    def repl(m: re.Match[str]) -> str:
        label, url = m.group(1).strip(), m.group(2).strip()
        if not label or label == url:
            return url
        if label_words and label.lower().strip(" :") in label_words:
            return f"{label}: {url}"
        return f"{label} ({url})"

    return _MD_LINK.sub(repl, text)


def strip_markdown(text: str) -> str:
    """Remove emphasis / heading / quote markers but keep the words."""
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", text)
    t = re.sub(r"^\s*>\s?", "", t)
    t = t.replace("**", "").replace("__", "")
    t = re.sub(r"(?<![\w*])\*(?!\s)([^*]+?)(?<!\s)\*(?![\w*])", r"\1", t)
    t = t.replace("`", "")
    return t


def extract_urls(text: str) -> list[str]:
    urls: list[str] = []
    for m in URL_RE.finditer(text or ""):
        u = m.group(0).rstrip(_TRAILING_PUNCT)
        if u and u not in urls:
            urls.append(u)
    return urls


def strip_tracking(url: str) -> str:
    """Remove tracking parameters (utm_*, fbclid, ...). These can also reveal
    which research tool produced a link (e.g. utm_source=chatgpt.com)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    if not parts.query:
        return url
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def clean_url(raw: Optional[str]) -> Optional[str]:
    """Return a usable absolute URL from text (tracking removed), or None."""
    if not raw:
        return None
    found = extract_urls(raw)
    if not found:
        return None
    u = found[0]
    if u.lower().startswith("www."):
        u = "https://" + u
    return strip_tracking(u)


def is_valid_url(url: Optional[str]) -> bool:
    if not url:
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    host = parts.hostname or ""
    if not host or "." not in host or host.startswith(".") or host.endswith("."):
        return False
    if not re.fullmatch(r"[a-z0-9.-]+", host):
        return False
    tld = host.rsplit(".", 1)[-1]
    return tld.isalpha() and len(tld) >= 2


def url_domain(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return None
    return host[4:] if host.startswith("www.") else host or None


def registrable_domain(url: Optional[str]) -> Optional[str]:
    """Rough registrable domain (``apply.example.org`` -> ``example.org``)."""
    host = url_domain(url)
    if not host:
        return None
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in {"co", "com", "org", "edu", "gov", "ac", "net", "sch"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def url_key(url: Optional[str]) -> Optional[str]:
    """Scheme-agnostic comparison key with tracking parameters removed."""
    if not url or not is_valid_url(url):
        return None
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    path = parts.path.rstrip("/")
    return urlunsplit(("", host, path, urlencode(sorted(query)), "")).lstrip("/")


def normalize_title(title: Optional[str]) -> str:
    """Comparison form of a title: case, punctuation, spelling, years removed."""
    if not title:
        return ""
    t = ascii_fold(title).lower().replace("&", " and ")
    t = re.sub(r"^\(?\d{1,3}\s*[.)\]:]\s+", "", t.strip())
    t = _YEAR_RE.sub(" ", t)
    t = _CYCLE_RE.sub(" ", t)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    words = [_SPELLING.get(w, w) for w in t.split() if w not in _STOPWORDS]
    return " ".join(words)


def cycle_markers(*texts: Optional[str]) -> set[str]:
    """Years / cohort numbers mentioned in titles (used to tell cycles apart)."""
    markers: set[str] = set()
    for text in texts:
        if not text:
            continue
        for m in _YEAR_RE.finditer(text):
            markers.add(re.sub(r"\s+", "", m.group(0)))
        for m in _CYCLE_RE.finditer(text):
            markers.add(re.sub(r"\s+", " ", m.group(0).lower()))
    return markers


def normalize_institution(name: Optional[str]) -> str:
    if not name:
        return ""
    t = ascii_fold(name).lower().replace("&", " and ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    words = [w for w in t.split() if w not in _STOPWORDS | {"inc", "ltd", "limited", "plc", "llc"}]
    return " ".join(_SPELLING.get(w, w) for w in words)
