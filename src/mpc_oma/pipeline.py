"""Import and processing pipeline.

import  : files / pasted text are validated, archived and stored verbatim
          (``raw_imports``). Identical content imported before is recorded as a
          repeated submission and not processed twice.
process : each pending import is split into opportunities, normalised,
          categorised, assessed, deduplicated against the whole history and
          validated. Every extracted block is kept as a ``SourceRecord``.
"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from mpc_oma.categorize import category_from_hint, suggest_category
from mpc_oma.config import AppContext
from mpc_oma.dates import parse_deadline
from mpc_oma.db import (
    Database,
    DuplicateFlag,
    Opportunity,
    PublicationItem,
    RawImport,
    SourceRecord,
    add_event,
    get_or_create_institution,
    utcnow,
)
from mpc_oma.dedupe import Candidate, find_matches
from mpc_oma.eligibility import assess, assess_funding
from mpc_oma.enums import HUMAN_STATUSES, Category, DeadlineType, Funding, NigeriaEligibility, QualityStatus
from mpc_oma.extraction import ExtractedOpportunity, extract
from mpc_oma.normalize import clean_url, clean_whitespace, cycle_markers, extract_urls, normalize_title
from mpc_oma.parsers import ImportFileError, iter_importable, load_file
from mpc_oma.validation import evaluate, opportunity_state
from mpc_oma.writing import clean_text, ensure_sentence, shorten, strip_ai_mentions, why_worth_exploring

log = logging.getLogger("mpc_oma")

UNTITLED = "[Untitled opportunity]"


# ---------------------------------------------------------------------------
# Import
# ---------------------------------------------------------------------------


@dataclass
class ImportReport:
    imported: list[tuple[int, str]] = field(default_factory=list)
    repeats: list[tuple[str, int]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _hash(content: str) -> str:
    return hashlib.sha256(clean_whitespace(content).encode("utf-8")).hexdigest()


def _archive_copy(ctx: AppContext, src: Path, digest: str) -> Path:
    dest_dir = ctx.archive_dir / "originals" / ctx.today().isoformat()
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", src.name)[:120]
    dest = dest_dir / f"{digest[:10]}_{safe}"
    if not dest.exists():
        shutil.copy2(src, dest)
    return dest


def _store_raw(
    session: Session, name: str, stype: str, content: str, size: int, origin: Optional[str],
    archived: Optional[str], force: bool, report: ImportReport,
) -> Optional[RawImport]:
    digest = _hash(content)
    prior = session.scalar(
        select(RawImport).where(RawImport.content_hash == digest, RawImport.status != "repeat").order_by(RawImport.id)
    )
    raw = RawImport(
        source_name=name, source_type=stype, origin_label=origin, content_hash=digest, content=content,
        size_bytes=size, archived_copy=archived,
    )
    if prior is not None and not force:
        raw.status = "repeat"
        raw.repeat_of_id = prior.id
        session.add(raw)
        report.repeats.append((name, prior.id))
        return None
    session.add(raw)
    session.flush()
    report.imported.append((raw.id, name))
    return raw


def import_paths(ctx: AppContext, db: Database, paths: list[Path], origin: Optional[str] = None, force: bool = False) -> ImportReport:
    report = ImportReport()
    max_bytes = int(ctx.settings.import_.max_file_size_mb * 1024 * 1024)
    files: list[Path] = []
    for p in paths:
        p = p.expanduser()
        if p.is_dir():
            found = iter_importable(p)
            if not found:
                report.errors.append(f"{p}: no supported files found")
            files.extend(found)
        elif p.exists():
            files.append(p)
        else:
            report.errors.append(f"{p}: not found")
    incoming = ctx.incoming_dir.resolve()
    with db.session() as s:
        for f in files:
            try:
                loaded = load_file(f, max_bytes)
            except ImportFileError as exc:
                report.errors.append(str(exc))
                log.warning("import refused: %s", exc)
                continue
            digest = _hash(loaded.content)
            archived = _archive_copy(ctx, f, digest)
            _store_raw(s, f.name, loaded.source_type, loaded.content, loaded.size_bytes, origin, str(archived), force, report)
            if ctx.settings.import_.move_from_incoming_after_import:
                try:
                    if f.resolve().is_relative_to(incoming):
                        f.unlink()
                except OSError as exc:
                    log.warning("could not remove %s from incoming: %s", f.name, exc)
        s.commit()
    log.info("imported %d file(s), %d repeat(s), %d error(s)", len(report.imported), len(report.repeats), len(report.errors))
    return report


def import_text(ctx: AppContext, db: Database, text: str, name: str = "pasted text",
                origin: Optional[str] = None, force: bool = False) -> ImportReport:
    report = ImportReport()
    if not text.strip():
        report.errors.append("Nothing was pasted")
        return report
    if len(text.encode("utf-8")) > ctx.settings.import_.max_file_size_mb * 1024 * 1024:
        report.errors.append("Pasted text is larger than the configured size limit")
        return report
    digest = _hash(text)
    dest_dir = ctx.archive_dir / "originals" / ctx.today().isoformat()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{digest[:10]}_pasted.txt"
    dest.write_text(text, encoding="utf-8")
    with db.session() as s:
        _store_raw(s, name, "text", text, len(text.encode("utf-8")), origin, str(dest), force, report)
        s.commit()
    return report


# ---------------------------------------------------------------------------
# Building / analysing opportunity records
# ---------------------------------------------------------------------------

_OFFER_SENT = re.compile(
    r"\b(provides?|offers?|covers?|includes?|receives?|will (?:get|receive|win)|awarded|prizes?|stipend|"
    r"worth|access to|certificates?|mentorship|win(?:ners)?|benefits?|funding of|grant of)\b", re.I)
_WHO_SENT = re.compile(
    r"\b(open to|eligible|eligibility|must be|applicants? (?:must|should)|is for|are for|targets?|"
    r"designed for|students who|candidates (?:must|should))\b", re.I)


def _sentences_matching(text: Optional[str], rx: re.Pattern[str], title: Optional[str] = None,
                        exclude: Optional[re.Pattern[str]] = None) -> Optional[str]:
    """Sentences of ``text`` matching ``rx`` (the title itself is ignored when matching)."""
    if not text:
        return None
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    hits = []
    for s in sents:
        probe = s.replace(title, " ") if title else s
        if rx.search(probe) and not (exclude and exclude.search(probe)):
            hits.append(s)
    return " ".join(hits[:3]) or None


def _compose_who(ext: ExtractedOpportunity) -> Optional[str]:
    parts = []
    if ext.who_can_apply:
        parts.append(ensure_sentence(clean_text(ext.who_can_apply)))
    if ext.levels_text and (not ext.who_can_apply or ext.levels_text.lower() not in ext.who_can_apply.lower()):
        parts.append(f"Educational level: {ensure_sentence(clean_text(ext.levels_text))}")
    if ext.disciplines_text and (not ext.who_can_apply or ext.disciplines_text.lower() not in ext.who_can_apply.lower()):
        parts.append(f"Fields: {ensure_sentence(clean_text(ext.disciplines_text))}")
    if ext.age_text and (not ext.who_can_apply or ext.age_text.lower() not in ext.who_can_apply.lower()):
        parts.append(f"Age: {ensure_sentence(clean_text(ext.age_text))}")
    return " ".join(p for p in parts if p) or None


def populate(opp: Opportunity, ext: ExtractedOpportunity, session: Session) -> tuple[list[str], Optional[str]]:
    """Copy cleaned values from an extraction into a new record.

    Returns (info notes, institution name). Only ``institution_id`` is set (not the
    relationship) so an unsaved duplicate is never cascaded into the session.
    """
    notes_info: list[str] = []
    opp.title = clean_text(ext.title) or UNTITLED
    opp.title = opp.title.strip(" .:-")
    inst = get_or_create_institution(session, clean_text(ext.institution))
    opp.institution_id = inst.id if inst else None
    opp.country = clean_text(ext.country)
    opp.location = clean_text(ext.location)
    opp.description = shorten(ext.description, 600)
    opp.who_can_apply = _compose_who(ext)
    if not opp.who_can_apply and (derived := _sentences_matching(ext.description, _WHO_SENT, ext.title)):
        opp.who_can_apply = clean_text(derived)
        notes_info.append("'Who Can Apply' was taken from the description text. Check the wording")
    opp.offers = shorten(ext.offers, 500)
    if not opp.offers and (derived := _sentences_matching(ext.description, _OFFER_SENT, ext.title, _WHO_SENT)):
        opp.offers = shorten(derived, 500)
        notes_info.append("'What It Offers' was taken from the description text. Check the wording")
    opp.offers = ensure_sentence(opp.offers)
    opp.cost_details = clean_text(ext.cost_text)
    opp.deadline_text = clean_whitespace(strip_ai_mentions(ext.deadline_text)) or None

    app = clean_url(ext.application_url)
    src = clean_url(ext.official_source)
    others = [u for u in (clean_url(u) for u in ext.unlabelled_urls) if u and u not in (app, src)]
    opp.application_url_labelled = True
    if not app and others:
        app = others.pop(0)
        opp.application_url_labelled = False
    opp.application_url = app
    opp.official_source = src

    note_parts = [clean_text(ext.notes)]
    if ext.event_date:
        note_parts.append(f"Event date: {clean_text(ext.event_date)}")
    if ext.status_text:
        note_parts.append(f"Status in source: {clean_text(ext.status_text)}")
    if others:
        note_parts.append("Other links in source: " + ", ".join(others))
    opp.notes = " | ".join(p for p in note_parts if p) or None
    if ext.why and clean_text(ext.why):
        opp.why_worth_exploring = ensure_sentence(shorten(ext.why, 400))
        opp.why_generated = False
    else:
        opp.why_generated = True
    return notes_info, (inst.name if inst else None)


def analyse(opp: Opportunity, category_hint: Optional[str] = None) -> None:
    """(Re)derive normalised and assessed fields, respecting manual overrides."""
    opp.normalized_title = normalize_title(opp.title)
    info = parse_deadline(opp.deadline_text)
    opp.deadline, opp.deadline_type, opp.deadline_note = info.date, info.type.value, info.note
    if not opp.cycle_label:
        marks = sorted(m for m in cycle_markers(opp.title) if m[:4].isdigit())
        opp.cycle_label = marks[-1] if marks else None

    if not opp.eligibility_overridden:
        res = assess(
            opp.who_can_apply, None, None, opp.description, opp.location, opp.country, None, opp.title, opp.notes
        )
        opp.nigeria_eligibility = res.nigeria.name
        opp.nigeria_basis = res.nigeria_basis
        opp.eligible_levels = res.levels
        opp.levels_basis = res.levels_basis
        opp.disciplines = res.disciplines
        opp.restrictions = res.restrictions

    if not opp.funding_overridden:
        funding, _basis = assess_funding(opp.cost_details, opp.offers, opp.description)
        opp.funding = funding.name

    if not opp.category_overridden:
        hint = category_hint or opp.category_hint
        cat, conf, _why = suggest_category(opp.title, opp.description, opp.offers, hint, opp.who_can_apply)
        opp.category = cat.name
        opp.category_confidence = conf

    if opp.why_generated or not opp.why_worth_exploring:
        opp.why_worth_exploring = why_worth_exploring(
            opp.offers, opp.description, Category[opp.category], opp.eligible_levels or [], Funding[opp.funding]
        )
        opp.why_generated = True


def open_flag_count(session: Session, opp_id: int) -> int:
    return session.scalar(
        select(func.count(DuplicateFlag.id)).where(
            DuplicateFlag.status == "open",
            (DuplicateFlag.opportunity_id == opp_id) | (DuplicateFlag.other_id == opp_id),
        )
    ) or 0


def revalidate(session: Session, opp: Opportunity, ctx: AppContext, extra_issues: Optional[list[dict[str, str]]] = None) -> None:
    today = ctx.today()
    status, issues, missing = evaluate(opp, today, ctx.settings.validation, open_flag_count(session, opp.id))
    if opp.notes and re.search(r"status in source: (?:closed|expired|ended)", opp.notes, re.I) and status != QualityStatus.EXPIRED:
        issues.insert(0, {"code": "closed_in_source", "severity": "expired", "message": "Source says applications are closed"})
        status = QualityStatus.EXPIRED
    kept = [i for i in (opp.quality_issues or []) if i.get("code") == "derived_text"]
    if extra_issues:
        kept += extra_issues
    opp.quality_issues = kept + issues
    opp.missing_fields = missing
    opp.opportunity_status = opportunity_state(opp, today).name
    if opp.quality_status not in {s.value for s in HUMAN_STATUSES}:
        opp.quality_status = status.value


# ---------------------------------------------------------------------------
# Processing
# ---------------------------------------------------------------------------


@dataclass
class ProcessReport:
    imports_processed: int = 0
    extracted: int = 0
    skipped_segments: int = 0
    created: list[int] = field(default_factory=list)
    exact_duplicates: int = 0
    previously_published: int = 0
    previously_rejected: int = 0
    new_cycles: int = 0
    reopened: int = 0
    earlier_cycles: int = 0
    likely_duplicates: int = 0
    possible_related: int = 0
    extended_deadlines: int = 0
    updated_links: int = 0
    failures: list[str] = field(default_factory=list)
    status_counts: dict[str, int] = field(default_factory=dict)


_FILLABLE = [
    "who_can_apply", "offers", "cost_details", "deadline_text", "application_url", "official_source",
    "country", "location", "description", "notes",
]


def _consolidate(session: Session, existing: Opportunity, new: Opportunity) -> list[str]:
    """Fill empty fields of an existing record from an exact duplicate (never overwrite)."""
    filled = []
    for f in _FILLABLE:
        if not getattr(existing, f) and getattr(new, f):
            setattr(existing, f, getattr(new, f))
            if f == "application_url":
                existing.application_url_labelled = new.application_url_labelled
            filled.append(f)
    if not existing.institution_id and new.institution_id:
        existing.institution_id = new.institution_id
        filled.append("institution")
    if (not existing.why_worth_exploring or existing.why_generated) and new.why_worth_exploring and not new.why_generated:
        existing.why_worth_exploring = new.why_worth_exploring
        existing.why_generated = False
        filled.append("why_worth_exploring")
    return filled


def _was_published(session: Session, opp_id: int) -> bool:
    return session.scalar(select(func.count(PublicationItem.id)).where(PublicationItem.opportunity_id == opp_id)) > 0


def process_pending(ctx: AppContext, db: Database) -> ProcessReport:
    report = ProcessReport()
    with db.session() as s:
        pending = s.scalars(select(RawImport).where(RawImport.status == "pending").order_by(RawImport.id)).all()
        existing = list(s.scalars(select(Opportunity).where(Opportunity.merged_into_id.is_(None))).all())
        touched: dict[int, Opportunity] = {}
        derived_notes: dict[int, list[str]] = {}
        for raw in pending:
            try:
                extracted, skipped = extract(raw.content, raw.source_type)
            except Exception as exc:  # malformed content must not stop the run
                raw.status, raw.error = "failed", f"{type(exc).__name__}: {exc}"
                report.failures.append(f"{raw.source_name}: {raw.error}")
                log.exception("processing failed for raw import %s", raw.id)
                continue
            report.imports_processed += 1
            report.extracted += len(extracted)
            report.skipped_segments += skipped
            created_here = 0
            for ext in extracted:
                created_here += _handle_one(s, ctx, raw, ext, existing, touched, derived_notes, report)
            raw.status = "processed"
            raw.processed_at = utcnow()
            raw.stats = {"extracted": len(extracted), "created": created_here, "skipped_segments": skipped}
            add_event(s, None, "processed", f"import #{raw.id} {raw.source_name}: {len(extracted)} extracted, {created_here} new")
        s.flush()
        for opp in touched.values():
            extra = [{"code": "derived_text", "severity": "warning", "message": m} for m in derived_notes.get(opp.id, [])]
            revalidate(s, opp, ctx, extra or None)
        s.commit()
        for opp_id in report.created:
            st = s.get(Opportunity, opp_id).quality_status
            report.status_counts[st] = report.status_counts.get(st, 0) + 1
    return report


def _handle_one(
    s: Session, ctx: AppContext, raw: RawImport, ext: ExtractedOpportunity, existing: list[Opportunity],
    touched: dict[int, Opportunity], derived_notes: dict[int, list[str]], report: ProcessReport,
) -> int:
    new = Opportunity(quality_status=QualityStatus.READY_FOR_REVIEW.value, category=Category.LEADERSHIP.name,
                      funding_overridden=False, eligibility_overridden=False, category_overridden=False)
    info, inst_name = populate(new, ext, s)
    new.category_hint = (ext.category_hint or "")[:200] or None
    analyse(new, ext.category_hint)
    if ext.category_hint and category_from_hint(ext.category_hint) and Category[new.category] == category_from_hint(ext.category_hint):
        new.category_confidence = max(new.category_confidence, 0.5)
    cand = Candidate(
        title=new.title, institution=inst_name,
        application_url=new.application_url, official_source=new.official_source,
        deadline=new.deadline, cycle_label=new.cycle_label,
    )
    matches = find_matches(cand, existing, ctx.settings.duplicates) if new.title != UNTITLED else []
    extracted_json = ext.model_dump(exclude={"raw_text"})
    block = ext.raw_text or ext.model_dump_json()

    if matches and matches[0].kind == "exact":
        target = s.get(Opportunity, matches[0].other_id)
        filled = _consolidate(s, target, new)
        published = _was_published(s, target.id)
        rejected = target.quality_status == QualityStatus.REJECTED.value
        disposition = "previously_published" if published else "previously_rejected" if rejected else "consolidated"
        s.add(SourceRecord(raw_import_id=raw.id, opportunity_id=target.id, block_text=block,
                           extracted=extracted_json, disposition=disposition))
        detail = f"exact duplicate from import #{raw.id} ({raw.source_name})"
        if filled:
            detail += "; filled missing: " + ", ".join(filled)
            analyse(target)
        add_event(s, target, "consolidated", detail)
        report.exact_duplicates += 1
        report.previously_published += int(published)
        report.previously_rejected += int(rejected)
        touched[target.id] = target
        return 0

    s.add(new)
    s.flush()
    existing.append(new)
    touched[new.id] = new
    if info:
        derived_notes[new.id] = info
    report.created.append(new.id)
    s.add(SourceRecord(raw_import_id=raw.id, opportunity_id=new.id, block_text=block,
                       extracted=extracted_json, disposition="created"))
    add_event(s, new, "created", f"from import #{raw.id} ({raw.source_name})")

    for m in matches[:5]:
        other = s.get(Opportunity, m.other_id)
        if m.kind == "new_cycle":
            if new.previous_cycle_id is None:
                new.previous_cycle_id = other.id
                if not new.cycle_label and new.deadline:
                    new.cycle_label = str(new.deadline.year)
                report.new_cycles += 1
                if other.deadline and other.deadline < ctx.today() and (new.deadline is None or new.deadline >= ctx.today()):
                    report.reopened += 1
                add_event(s, new, "new_cycle", f"new application cycle of #{other.id}: {'; '.join(m.reasons)}")
            continue
        if m.kind == "older_cycle":
            if other.previous_cycle_id is None:
                other.previous_cycle_id = new.id
                add_event(s, other, "new_cycle", f"#{new.id} recorded as an earlier cycle of this opportunity")
            report.earlier_cycles += 1
            continue
        flag = DuplicateFlag(opportunity_id=new.id, other_id=other.id,
                             classification=m.classification.name if m.classification else "POSSIBLE",
                             score=round(m.score, 1), reasons=m.reasons)
        s.add(flag)
        touched[other.id] = other
        if m.kind == "likely":
            report.likely_duplicates += 1
        else:
            report.possible_related += 1
        joined = " ".join(m.reasons)
        if "possible extension" in joined:
            report.extended_deadlines += 1
        if "link differs" in joined:
            report.updated_links += 1
    return 1


def pending_count(db: Database) -> int:
    with db.session() as s:
        return s.scalar(select(func.count(RawImport.id)).where(RawImport.status == "pending")) or 0


def today_of(ctx: AppContext) -> date:
    return ctx.today()
