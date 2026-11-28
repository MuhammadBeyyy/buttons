"""Opportunity extraction.

Turns raw research text (from any AI tool, website, email or document) into a
list of :class:`ExtractedOpportunity` objects. Extraction only *reads* what is
present: missing information is left empty, never guessed.

Handled shapes:

* numbered / headed / bold-titled opportunity lists with ``Label: value`` lines
  (including the MPC publication format itself, label on one line and the
  value on the next);
* one-line entries such as ``1. **Title** – Deadline: 1 May 2026 – https://...``;
* Markdown tables (as produced by ChatGPT, Perplexity, Claude ...);
* plain paragraphs separated by blank lines;
* CSV files and JSON documents with any reasonable column / key names.
"""

from __future__ import annotations

import csv
import io
import json
import re
from typing import Any, Iterable, Optional

from pydantic import BaseModel, Field

from mpc_oma.normalize import clean_whitespace, extract_urls, replace_markdown_links, strip_markdown


class ExtractedOpportunity(BaseModel):
    title: Optional[str] = None
    institution: Optional[str] = None
    category_hint: Optional[str] = None
    country: Optional[str] = None
    location: Optional[str] = None
    who_can_apply: Optional[str] = None
    levels_text: Optional[str] = None
    disciplines_text: Optional[str] = None
    age_text: Optional[str] = None
    offers: Optional[str] = None
    cost_text: Optional[str] = None
    deadline_text: Optional[str] = None
    status_text: Optional[str] = None
    event_date: Optional[str] = None
    application_url: Optional[str] = None
    official_source: Optional[str] = None
    notes: Optional[str] = None
    why: Optional[str] = None
    description: Optional[str] = None
    unlabelled_urls: list[str] = Field(default_factory=list)
    raw_text: str = ""

    def has_content(self) -> bool:
        fields = self.model_dump(exclude={"raw_text", "unlabelled_urls", "category_hint"})
        return any(v for v in fields.values())


FIELD_ALIASES: dict[str, list[str]] = {
    "title": [
        "title", "opportunity", "opportunity title", "opportunity name", "name",
        "programme name", "program name", "programme title", "program title",
    ],
    "institution": [
        "organizer", "organiser", "organizing institution", "organising institution",
        "organization", "organisation", "institution", "host", "hosted by", "host organization",
        "host organisation", "provider", "offered by", "sponsor", "sponsored by", "funder",
        "funded by", "company", "organizer/institution", "awarding body", "by", "organizers", "organisers",
    ],
    "category_hint": ["category", "type", "opportunity type", "opportunity category", "section"],
    "country": ["country", "host country", "country of study", "nationality"],
    "location": ["location", "venue", "where", "city", "mode", "format", "delivery mode", "region", "delivery"],
    "who_can_apply": [
        "who can apply", "eligibility", "eligible applicants", "eligibility criteria",
        "requirements", "criteria", "target audience", "audience", "open to", "applicants",
        "who is eligible", "who should apply", "eligibility requirements", "requirement",
        "who it is for", "who it's for", "for", "target group", "eligible candidates", "eligible",
    ],
    "levels_text": [
        "level", "levels", "education level", "educational level", "eligible levels",
        "academic level", "study level", "eligible educational levels", "class", "year of study",
    ],
    "disciplines_text": [
        "discipline", "disciplines", "field", "fields", "field of study", "fields of study",
        "eligible disciplines", "course of study", "focus area", "focus areas", "area of study", "sector",
    ],
    "age_text": ["age", "age limit", "age requirement", "age range", "age bracket"],
    "offers": [
        "what it offers", "offers", "benefits", "benefit", "what you get", "value", "award",
        "prize", "prizes", "reward", "rewards", "coverage", "what is offered", "perks",
        "package", "stipend", "amount", "award amount", "prize money", "what it provides",
        "what you will get", "what you'll get", "grant amount", "worth",
    ],
    "cost_text": [
        "cost", "cost/funding", "cost / funding", "cost & funding", "cost and funding",
        "cost or funding", "funding", "fee", "fees", "price", "funding type", "funding status",
        "application fee", "registration fee", "tuition", "funded", "financial coverage",
    ],
    "deadline_text": [
        "deadline", "application deadline", "closing date", "closes", "close date", "due date",
        "apply by", "deadline date", "last date", "applications close", "submission deadline",
        "registration deadline", "deadline to apply", "closing", "application closes",
    ],
    "status_text": ["status", "opportunity status", "application status", "current status"],
    "event_date": [
        "event date", "event dates", "dates", "date", "duration", "start date", "programme dates",
        "program dates", "when", "timeline", "event period",
    ],
    "application_url": [
        "application link", "apply link", "apply", "apply here", "link", "application url", "url",
        "apply at", "registration link", "register", "register here", "apply now", "application page",
        "application portal", "portal", "sign up", "enrol", "enroll", "application form",
        "direct link", "direct application link", "how to apply", "application", "link to apply",
        "registration", "apply online", "form",
    ],
    "official_source": [
        "official source", "source", "official website", "website", "official site", "more info",
        "more information", "learn more", "official link", "source link", "reference",
        "homepage", "site", "read more", "official page", "source url", "official url", "web",
        "details", "info",
    ],
    "notes": [
        "notes", "note", "additional notes", "remarks", "comments", "comment", "additional info",
        "additional information", "other info", "important", "nb", "n.b", "tip", "tips", "extra",
    ],
    "why": [
        "why it is worth exploring", "why it's worth exploring", "why worth exploring", "why apply",
        "why it matters", "why", "why you should apply", "why explore", "relevance",
    ],
    "description": [
        "description", "about", "summary", "overview", "what it is", "programme description",
        "program description", "brief", "details of the opportunity", "about the opportunity",
    ],
}

# Table / CSV column names that name the opportunity itself.
_TABLE_TITLE_ALIASES = {
    "scholarship", "internship", "competition", "course", "event", "programme", "program",
    "opportunity", "name", "fellowship", "award", "conference", "resource", "scholarship name",
    "internship name", "competition name", "course name", "event name",
}

LABEL_TO_FIELD: dict[str, str] = {}
for _field, _aliases in FIELD_ALIASES.items():
    for _a in _aliases:
        LABEL_TO_FIELD.setdefault(_a, _field)

_URL_FIELDS = {"application_url", "official_source"}
_TEXT_FIELDS = {"who_can_apply", "offers", "notes", "why", "description", "cost_text", "levels_text", "disciplines_text"}
# Fields where a continuation line (no label) is appended.
_CONTINUABLE = _TEXT_FIELDS | {"institution", "location", "deadline_text", "event_date"}

OPPORTUNITY_KEYWORDS = re.compile(
    r"\b(scholarships?|bursar(?:y|ies)|grants?|fellowships?|internships?|industrial training|siwes|"
    r"trainee|apprenticeships?|competitions?|contests?|challenge|hackathons?|olympiads?|awards?|prizes?|"
    r"courses?|bootcamps?|academy|training|programmes?|programs?|certifications?|mooc|conferences?|"
    r"summits?|webinars?|workshops?|forums?|summer schools?|camps?|leadership|volunteer(?:ing)?|"
    r"ambassadors?|initiatives?|accelerators?|incubators?|mentorship|exchange|fund)\b",
    re.I,
)

_NOISE_TITLES = re.compile(
    r"^(summary|introduction|intro|overview|notes?|conclusion|sources?|references?|disclaimer|"
    r"tips?|key takeaways?|next steps|final thoughts|important notes?|how to apply|"
    r"here are .*|below are .*|opportunities( list)?|research( notes)?|results?|"
    r"weekly (?:research|opportunities).*|table of contents|contents|dashboard|opportunity dashboard|"
    r"mpc ummah opportunity|weekly opportunities report|reporting period.*|week \d+.*|skill of the week)$",
    re.I,
)

_LEADING_SERIAL = re.compile(r"^\(?\d{1,3}\s*[.)\]:]\s+")
_SEPARATOR = re.compile(r"^\s*(?:[-*_=~]\s*){3,}\s*$")
_NUMBERED = re.compile(r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*\(?(\d{1,3})\s*[.)\]:]\s*(?:\*\*|__)?\s*(.+?)\s*$")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")
_BOLD_LINE = re.compile(r"^\s*(?:[-*•]\s*)?(?:\*\*|__)(.+?)(?:\*\*|__)\s*:?\s*$")
_BULLET = re.compile(r"^\s*(?:[-*•▪◦·➤►✓✔]|\d{1,2}[.)])\s+")
_LABEL_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z /&()'’.,-]{0,45}?)\s*[:：]\s*(.*)$")
_DASH_LABEL = re.compile(r"^\s*([A-Za-z][A-Za-z /&'’]{1,30}?)\s+[–—-]\s+(.+)$")
_INLINE_SPLIT = re.compile(r"\s+[|–—]\s+|\s+-\s+(?=[A-Z][A-Za-z /]{1,30}:)")
_TABLE_LINE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_ORG_BY = re.compile(
    r"\b(?:organi[sz]ed|offered|hosted|sponsored|funded|run|provided|powered|administered|managed|convened)"
    r"\s+by\s+(?:the\s+)?([A-Z][\w&.'’-]*(?:\s+(?:(?:of|for|and|the|de|&)\s+)*[A-Z][\w&.'’-]*)*)"
)
_TITLE_IN_SENTENCE = re.compile(
    r"((?:(?:[A-Z][\w&'’.-]*|of|for|and|the|in|&|\d{4})\s+){1,9}"
    r"(?:Scholarships?|Fellowships?|Internships?|Programmes?|Programs?|Awards?|Prizes?|Challenge|"
    r"Competition|Hackathon|Olympiad|Conference|Summit|Bootcamp|Course|Academy|Initiative|Grant|"
    r"Fund|Contest|Camp|Forum|School|Accelerator)(?:\s+(?:\d{4}(?:/\d{2,4})?|Programme|Program))?)"
)


def label_field(label: str) -> Optional[str]:
    key = clean_whitespace(label).lower().strip(" .-*_")
    key = re.sub(r"\s+", " ", key)
    if key in LABEL_TO_FIELD:
        return LABEL_TO_FIELD[key]
    # tolerate "Application Deadline (WAT)", "Who Can Apply?"
    key2 = re.sub(r"\(.*?\)|\?", "", key).strip()
    return LABEL_TO_FIELD.get(key2)


_LABEL_WORDS = set(LABEL_TO_FIELD)


def _prep_line(line: str) -> str:
    return replace_markdown_links(line, _LABEL_WORDS)


def match_label(line: str) -> Optional[tuple[str, str]]:
    """Return (field, value) if the line is a ``Label: value`` line with a known label."""
    plain = strip_markdown(_prep_line(line))
    plain = _BULLET.sub("", plain, count=1).strip()
    m = _LABEL_LINE.match(plain)
    if m and not m.group(1).lower().startswith(("http", "www")):
        f = label_field(m.group(1))
        if f:
            return f, m.group(2).strip()
    m = _DASH_LABEL.match(plain)
    if m:
        f = label_field(m.group(1))
        if f and f not in {"title", "institution", "description"}:
            return f, m.group(2).strip()
    return None


class _Block:
    def __init__(self, category_hint: Optional[str]) -> None:
        self.data: dict[str, str] = {}
        self.desc: list[str] = []
        self.urls: list[str] = []
        self.lines: list[str] = []
        self.category_hint = category_hint
        self.last_field: Optional[str] = None
        self.open_list_field: Optional[str] = None

    def set(self, field: str, value: str) -> None:
        value = value.strip()
        if field in self.data and self.data[field]:
            if value and value not in self.data[field]:
                sep = " " if field in _CONTINUABLE else "; "
                self.data[field] = self.data[field] + sep + value
        else:
            self.data[field] = value
        self.last_field = field

    @property
    def has_title(self) -> bool:
        return bool(self.data.get("title"))

    def empty(self) -> bool:
        return not (self.data or self.desc or self.urls)


def _category_heading(text: str) -> Optional[str]:
    from mpc_oma.categorize import category_from_hint

    t = strip_markdown(text).strip(" :#*-")
    t = re.sub(r"^(?:category\s*)?\d{1,2}\s*[.):-]?\s*", "", t, flags=re.I)
    t = re.sub(r"\(\s*\d+\s*\)$", "", t).strip()
    if len(t) > 70:
        return None
    cat = category_from_hint(t, strict=True)
    return t if cat else None


def _looks_like_title(text: str) -> bool:
    words = text.split()
    if not words or len(words) > 18 or len(text) > 160:
        return False
    if text.rstrip().endswith((".", ";", ",")) and not OPPORTUNITY_KEYWORDS.search(text):
        return False
    if text[0].islower() and not OPPORTUNITY_KEYWORDS.search(text):
        return False
    return True


def _split_inline(title_text: str, block: _Block) -> str:
    """``Title – Deadline: x – https://...`` -> title, with the rest parsed as fields."""
    title_text = _prep_line(title_text)
    for u in extract_urls(title_text):
        block.urls.append(u)
    title_text = re.sub(r"\(?\s*(?:https?://|www\.)\S+\s*\)?", " ", title_text)
    segments = [s for s in _INLINE_SPLIT.split(title_text) if s and s.strip()] or [""]
    title = strip_markdown(segments[0]).strip(" :-–—*")
    title = _LEADING_SERIAL.sub("", title).strip(" :-–—*")
    for seg in segments[1:]:
        lm = match_label(seg)
        if lm:
            block.set(lm[0], lm[1])
        else:
            block.desc.append(strip_markdown(seg).strip())
    block.last_field = None
    return clean_whitespace(title)


def parse_text(text: str, default_category: Optional[str] = None) -> tuple[list[ExtractedOpportunity], int]:
    """Extract opportunities from free text. Returns (opportunities, skipped_segments)."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    results: list[ExtractedOpportunity] = []
    skipped = 0
    category_hint = default_category
    block: Optional[_Block] = None
    prev_blank = True
    i = 0

    def finish() -> None:
        nonlocal block, skipped
        if block is not None and not block.empty():
            opp = _block_to_opportunity(block)
            if opp is None:
                skipped += 1
            else:
                results.append(opp)
        block = None

    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()

        # Markdown table
        if _TABLE_LINE.match(line) and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1].strip()):
            finish()
            j = i
            table_lines = []
            while j < len(lines) and _TABLE_LINE.match(lines[j].rstrip()):
                table_lines.append(lines[j])
                j += 1
            results.extend(parse_markdown_table(table_lines, category_hint))
            i = j
            prev_blank = True
            continue

        if not line.strip():
            if block is not None:
                block.open_list_field = None
                block.last_field = None if block.last_field not in _CONTINUABLE else block.last_field
            prev_blank = True
            i += 1
            continue
        if _SEPARATOR.match(line):
            finish()
            prev_blank = True
            i += 1
            continue

        if block is not None:
            block.lines.append(raw)

        lm = match_label(line)
        if lm:
            field, value = lm
            if field == "title":
                if block is not None and block.has_title:
                    finish()
                if block is None:
                    block = _Block(category_hint)
                    block.lines.append(raw)
                block.data["title"] = _split_inline(value, block) if value else ""
                block.last_field = "title" if not value else None
            else:
                if field == "category_hint" and block is None:
                    ch = _category_heading(value)
                    if ch:
                        category_hint = ch
                        prev_blank = False
                        i += 1
                        continue
                if block is None:
                    block = _Block(category_hint)
                    block.lines.append(raw)
                if field in _URL_FIELDS:
                    urls = extract_urls(_prep_line(value))
                    if urls:
                        block.set(field, urls[0])
                        block.urls.extend(urls[1:])
                    elif value:
                        prefix = "How to apply" if field == "application_url" else "Source"
                        block.set("notes", f"{prefix}: {strip_markdown(value)}")
                        block.last_field = field
                    else:
                        block.last_field = field
                        block.open_list_field = field
                else:
                    block.set(field, strip_markdown(_prep_line(value)))
                    if not value:
                        block.open_list_field = field
            prev_blank = False
            i += 1
            continue

        heading = _HEADING.match(line)
        numbered = _NUMBERED.match(line)
        bold = _BOLD_LINE.match(line)
        candidate: Optional[str] = None
        if heading:
            candidate = heading.group(1)
        elif bold and not (block is not None and block.open_list_field):
            candidate = bold.group(1)
        elif numbered and not (block is not None and block.open_list_field):
            candidate = numbered.group(2)

        if candidate is not None:
            cat = _category_heading(candidate)
            plain_candidate = strip_markdown(_prep_line(candidate)).strip()
            if cat:
                finish()
                category_hint = cat
                prev_blank = False
                i += 1
                continue
            if _NOISE_TITLES.match(plain_candidate.strip(" :*#")) or re.match(
                r"^(reporting period|week|weekly)\b", plain_candidate, re.I
            ):
                finish()
                block = _Block(category_hint)
                block.data["__noise__"] = "1"
                prev_blank = False
                i += 1
                continue
            if _looks_like_title(plain_candidate) or heading:
                finish()
                block = _Block(category_hint)
                block.lines.append(raw)
                block.data["title"] = _split_inline(candidate, block)
                prev_blank = False
                i += 1
                continue

        # Value line following a label that had no value ("Who Can Apply:" newline "...").
        content = strip_markdown(_prep_line(line)).strip()
        urls = extract_urls(_prep_line(line))
        if block is None:
            block = _Block(category_hint)
            block.lines.append(raw)
        target = block.open_list_field or (block.last_field if not prev_blank else None)
        if target == "title" and not block.data.get("title"):
            block.data["title"] = _split_inline(line, block)
            block.last_field = None
        elif target in _URL_FIELDS:
            if urls:
                if not block.data.get(target):
                    block.set(target, urls[0])
                    block.urls.extend(urls[1:])
                else:
                    block.urls.extend(urls)
                block.open_list_field = None
                block.last_field = None
            else:
                block.set("notes", content)
        elif target in _CONTINUABLE:
            block.set(target, _BULLET.sub("", content).strip())
        else:
            # Blank-line separated paragraphs with no titles at all become separate blocks.
            if prev_blank and block.desc and not block.has_title and not block.data:
                finish()
                block = _Block(category_hint)
                block.lines.append(raw)
            block.desc.append(content)
            block.urls.extend(urls)
        prev_blank = False
        i += 1

    finish()
    return results, skipped


def _block_to_opportunity(block: _Block) -> Optional[ExtractedOpportunity]:
    if block.data.pop("__noise__", None):
        # Noise sections (introductions, summaries) are skipped unless they carry fields.
        if not any(k in block.data for k in ("deadline_text", "application_url", "who_can_apply", "offers")):
            return None
    data = {k: clean_whitespace(v) for k, v in block.data.items() if v and clean_whitespace(v)}
    desc_lines = [d for d in block.desc if d]
    desc = clean_whitespace(" ".join(desc_lines)) if desc_lines else None
    # URLs mentioned in description text are not labelled; keep them separate.
    desc_no_urls = clean_whitespace(re.sub(r"\(?\s*(?:https?://|www\.)\S+\s*\)?", " ", desc)) if desc else None
    title = data.pop("title", None)
    opp = ExtractedOpportunity(**data)
    opp.description = desc_no_urls or None
    opp.category_hint = data.get("category_hint") or block.category_hint
    opp.unlabelled_urls = list(dict.fromkeys(u for u in block.urls if u not in (opp.application_url, opp.official_source)))
    opp.raw_text = "\n".join(block.lines).strip()

    if not title:
        title = _title_from_text(desc or "")
    opp.title = title or None
    if not opp.institution:
        m = _ORG_BY.search(" ".join(filter(None, [desc, opp.offers, opp.who_can_apply])))
        if m:
            opp.institution = m.group(1).strip(" .,")
    if not opp.deadline_text and desc:
        m = re.search(
            r"(?:deadline|apply by|applications? close[sd]?(?: on)?|closing date|closes(?: on)?|before)\s*(?:is|:|-|on)?\s*([^.;\n]{3,40})",
            desc,
            re.I,
        )
        if m:
            opp.deadline_text = m.group(1).strip(" ,")

    has_fields = any(
        getattr(opp, f) for f in ("deadline_text", "application_url", "official_source", "who_can_apply", "offers", "cost_text")
    )
    keyworded = bool(OPPORTUNITY_KEYWORDS.search(" ".join(filter(None, [opp.title, desc]))))
    if not (has_fields or opp.unlabelled_urls or (opp.title and keyworded) or (desc and keyworded and len(desc) > 60)):
        return None
    return opp


def _title_from_text(text: str) -> Optional[str]:
    m = _TITLE_IN_SENTENCE.search(text)
    if not m:
        return None
    t = m.group(1).strip()
    t = re.sub(r"^(?:The|A|An|Our|This)\s+", "", t)
    return t if len(t.split()) >= 2 else None


# ---------------------------------------------------------------------------
# Structured inputs: Markdown tables, CSV, JSON
# ---------------------------------------------------------------------------


def _column_field(header: str) -> Optional[str]:
    h = clean_whitespace(strip_markdown(header).replace("_", " ")).lower().strip(" :#")
    if h in {"#", "s/n", "sn", "no", "no.", "s.n", "serial", "serial number", "id", "number"}:
        return "__serial__"
    if h in _TABLE_TITLE_ALIASES:
        return "title"
    return label_field(h)


def record_from_mapping(row: dict[str, Any], category_hint: Optional[str] = None, raw: str = "") -> Optional[ExtractedOpportunity]:
    data: dict[str, str] = {}
    urls: list[str] = []
    extras: list[str] = []
    for key, value in row.items():
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            value = "; ".join(str(v) for v in value if v is not None and not isinstance(v, (dict, list)))
        elif isinstance(value, dict):
            value = "; ".join(f"{k}: {v}" for k, v in value.items() if v not in (None, "", []))
        sval = clean_whitespace(strip_markdown(replace_markdown_links(str(value), _LABEL_WORDS)))
        if not sval or sval.lower() in {"n/a", "na", "none", "-", "—", "null", "nil"}:
            continue
        field = _column_field(str(key))
        if field == "__serial__":
            continue
        if field == "title" and not category_hint:
            from mpc_oma.categorize import category_from_hint

            if category_from_hint(str(key).strip(), strict=True):
                category_hint = str(key).strip()
        if field is None:
            extras.append(f"{clean_whitespace(str(key))}: {sval}")
            urls.extend(extract_urls(sval))
            continue
        if field in _URL_FIELDS:
            found = extract_urls(sval)
            if found:
                data.setdefault(field, found[0])
                urls.extend(found[1:])
            else:
                extras.append(f"{clean_whitespace(str(key))}: {sval}")
            continue
        if field in data:
            data[field] = data[field] + "; " + sval
        else:
            data[field] = sval
    if extras:
        data["notes"] = "; ".join(filter(None, [data.get("notes"), *extras]))
    opp = ExtractedOpportunity(**data)
    if not opp.category_hint:
        opp.category_hint = category_hint
    opp.unlabelled_urls = [u for u in dict.fromkeys(urls) if u not in (opp.application_url, opp.official_source)]
    opp.raw_text = raw or json.dumps(row, ensure_ascii=False, default=str)
    if not opp.has_content():
        return None
    if not opp.title and opp.description:
        opp.title = _title_from_text(opp.description)
    return opp


def _split_table_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def parse_markdown_table(lines: list[str], category_hint: Optional[str] = None) -> list[ExtractedOpportunity]:
    if len(lines) < 3:
        return []
    headers = _split_table_row(lines[0])
    out: list[ExtractedOpportunity] = []
    if not any(_column_field(h) not in (None, "__serial__") for h in headers):
        return out
    for line in lines[2:]:
        cells = _split_table_row(line)
        if not any(c.strip() for c in cells):
            continue
        row = {headers[k] if k < len(headers) else f"Column {k + 1}": v for k, v in enumerate(cells)}
        rec = record_from_mapping(row, category_hint, raw=line.strip())
        if rec is not None:
            out.append(rec)
    return out


def parse_csv(text: str) -> list[ExtractedOpportunity]:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    out: list[ExtractedOpportunity] = []
    for row in reader:
        clean = {k: v for k, v in row.items() if k is not None}
        raw = ", ".join(f"{k}={v}" for k, v in clean.items() if v)
        rec = record_from_mapping(clean, raw=raw)
        if rec is not None:
            out.append(rec)
    return out


def _collect_json(obj: Any, hint: Optional[str], depth: int = 0) -> Iterable[tuple[dict[str, Any], Optional[str]]]:
    from mpc_oma.categorize import category_from_hint

    if depth > 6:
        return
    if isinstance(obj, list):
        for item in obj:
            yield from _collect_json(item, hint, depth + 1)
    elif isinstance(obj, dict):
        known = sum(1 for k in obj if _column_field(str(k)) not in (None, "__serial__"))
        if known >= 2 or (known >= 1 and any(_column_field(str(k)) == "title" for k in obj)):
            yield obj, hint
            return
        for k, v in obj.items():
            if isinstance(v, (list, dict)):
                sub_hint = str(k) if category_from_hint(str(k), strict=True) else hint
                yield from _collect_json(v, sub_hint, depth + 1)
    elif isinstance(obj, str) and depth > 0 and len(obj) > 40:
        # A list of free-text strings: treat each as text research.
        yield {"description": obj}, hint


def parse_json(text: str) -> tuple[list[ExtractedOpportunity], int]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Not valid JSON (e.g. AI output with commentary): fall back to text parsing.
        return parse_text(text)
    out: list[ExtractedOpportunity] = []
    for row, hint in _collect_json(data, None):
        if list(row.keys()) == ["description"]:
            ops, _ = parse_text(row["description"], hint)
            out.extend(ops)
            continue
        rec = record_from_mapping(row, hint)
        if rec is not None:
            out.append(rec)
    return out, 0


def extract(content: str, source_type: str) -> tuple[list[ExtractedOpportunity], int]:
    """Dispatch on source type. Returns (opportunities, skipped_text_segments)."""
    if source_type == "csv":
        return parse_csv(content), 0
    if source_type == "json":
        return parse_json(content)
    return parse_text(content)
