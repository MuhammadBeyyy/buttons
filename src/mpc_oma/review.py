"""Review and approval workflow: approve, reject, edit, notes, cycles, duplicates."""

from __future__ import annotations

import re
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from mpc_oma.categorize import category_from_hint
from mpc_oma.config import AppContext
from mpc_oma.db import DuplicateFlag, Opportunity, SourceRecord, add_event, get_or_create_institution, utcnow
from mpc_oma.enums import Discipline, Funding, Level, NigeriaEligibility, QualityStatus
from mpc_oma.normalize import clean_url, clean_whitespace, is_valid_url
from mpc_oma.pipeline import analyse, revalidate
from mpc_oma.validation import approval_blockers


class ReviewError(Exception):
    pass


def get_opportunity(session: Session, opp_id: int) -> Opportunity:
    opp = session.get(Opportunity, opp_id)
    if opp is None:
        raise ReviewError(f"No opportunity with ID {opp_id}")
    return opp


def approve(session: Session, ctx: AppContext, opp: Opportunity, force: bool = False, note: Optional[str] = None) -> list[str]:
    """Approve for publication. Returns warnings. Raises if blocked without --force."""
    if opp.merged_into_id:
        raise ReviewError(f"#{opp.id} was consolidated into #{opp.merged_into_id}; approve that record instead")
    revalidate(session, opp, ctx)
    blockers = approval_blockers(opp)
    if blockers and not force:
        raise ReviewError("Cannot approve without --force:\n  - " + "\n  - ".join(blockers))
    warnings = [i["message"] for i in opp.quality_issues if i["severity"] == "verify"]
    opp.quality_status = QualityStatus.APPROVED.value
    opp.approved_at = utcnow()
    opp.last_reviewed_at = utcnow()
    opp.rejection_reason = None
    if note:
        add_note(session, opp, note)
    add_event(session, opp, "approved", ("forced past: " + "; ".join(blockers)) if blockers else "")
    return warnings


def reject(session: Session, opp: Opportunity, reason: str) -> None:
    reason = clean_whitespace(reason)
    if not reason:
        raise ReviewError("A rejection reason is required")
    opp.quality_status = QualityStatus.REJECTED.value
    opp.rejection_reason = reason
    opp.last_reviewed_at = utcnow()
    add_event(session, opp, "rejected", reason)


def reopen(session: Session, ctx: AppContext, opp: Opportunity) -> None:
    """Return an approved/rejected record to automatic status (e.g. to re-review)."""
    opp.quality_status = QualityStatus.READY_FOR_REVIEW.value
    revalidate(session, opp, ctx)
    add_event(session, opp, "reopened", "returned to review")


def add_note(session: Session, opp: Opportunity, note: str) -> None:
    note = clean_whitespace(note)
    if not note:
        return
    stamp = utcnow().strftime("%Y-%m-%d")
    opp.review_notes = (opp.review_notes + "\n" if opp.review_notes else "") + f"[{stamp}] {note}"
    opp.last_reviewed_at = utcnow()
    add_event(session, opp, "note", note)


# --- Editing -----------------------------------------------------------------

EDITABLE_FIELDS: dict[str, str] = {
    "title": "Opportunity title",
    "institution": "Organizing institution",
    "category": "Category (1-6 or name)",
    "country": "Country",
    "location": "Location",
    "who": "Who can apply",
    "levels": "Eligible levels (ss3, awaiting, 100l, 200l, other; comma separated)",
    "disciplines": "Disciplines (stem, business, arts, technology, creative, general)",
    "nigeria": "Open to Nigerians? (yes / no / likely / unknown)",
    "offers": "What it offers",
    "funding": "Funding (fully funded / partially funded / free / paid / unknown)",
    "cost": "Cost/funding details",
    "deadline": "Deadline (e.g. 30 June 2026, ongoing, rolling)",
    "link": "Application link",
    "source": "Official source",
    "why": "Why it is worth exploring",
    "notes": "Additional notes",
    "description": "Short description",
    "cycle": "Application cycle label (e.g. 2026)",
}
FIELD_ALIASES = {
    "who_can_apply": "who", "eligibility": "who", "application_url": "link", "apply": "link",
    "official_source": "source", "why_worth_exploring": "why", "cost_details": "cost",
    "organizer": "institution", "organiser": "institution", "cycle_label": "cycle", "level": "levels",
    "discipline": "disciplines", "deadline_text": "deadline", "offer": "offers",
}

_LEVEL_INPUT = {
    "ss3": Level.SS3, "awaiting": Level.AWAITING_ADMISSION, "awaiting admission": Level.AWAITING_ADMISSION,
    "graduates": Level.AWAITING_ADMISSION, "100": Level.L100, "100l": Level.L100, "100 level": Level.L100,
    "200": Level.L200, "200l": Level.L200, "200 level": Level.L200, "other": Level.OTHER,
}
_DISC_INPUT = {
    "stem": Discipline.STEM, "science": Discipline.STEM, "business": Discipline.BUSINESS, "commercial": Discipline.BUSINESS,
    "arts": Discipline.ARTS, "humanities": Discipline.ARTS, "technology": Discipline.TECHNOLOGY, "tech": Discipline.TECHNOLOGY,
    "creative": Discipline.CREATIVE, "general": Discipline.GENERAL, "multidisciplinary": Discipline.GENERAL,
}
_FUNDING_INPUT = {
    "fully funded": Funding.FULLY_FUNDED, "full": Funding.FULLY_FUNDED, "partially funded": Funding.PARTIALLY_FUNDED,
    "partial": Funding.PARTIALLY_FUNDED, "free": Funding.FREE, "paid": Funding.PAID, "unknown": Funding.UNKNOWN,
}
_NIGERIA_INPUT = {
    "yes": NigeriaEligibility.ELIGIBLE, "y": NigeriaEligibility.ELIGIBLE, "eligible": NigeriaEligibility.ELIGIBLE,
    "no": NigeriaEligibility.NOT_ELIGIBLE, "n": NigeriaEligibility.NOT_ELIGIBLE, "likely": NigeriaEligibility.LIKELY,
    "unknown": NigeriaEligibility.UNKNOWN,
}


def canonical_field(name: str) -> str:
    key = name.strip().lower().replace("-", "_")
    key = FIELD_ALIASES.get(key, key)
    if key not in EDITABLE_FIELDS:
        raise ReviewError(f"Unknown field '{name}'. Editable fields: {', '.join(EDITABLE_FIELDS)}")
    return key


def current_value(opp: Opportunity, field: str) -> str:
    return {
        "title": opp.title, "institution": opp.institution_name, "category": opp.category,
        "country": opp.country, "location": opp.location, "who": opp.who_can_apply,
        "levels": ", ".join(opp.eligible_levels or []), "disciplines": ", ".join(opp.disciplines or []),
        "nigeria": opp.nigeria_eligibility, "offers": opp.offers, "funding": opp.funding, "cost": opp.cost_details,
        "deadline": opp.deadline_text, "link": opp.application_url, "source": opp.official_source,
        "why": opp.why_worth_exploring, "notes": opp.notes, "description": opp.description, "cycle": opp.cycle_label,
    }.get(field) or ""


def edit_field(session: Session, ctx: AppContext, opp: Opportunity, field: str, value: str) -> str:
    """Set one field from user input. Returns a short description of the change."""
    field = canonical_field(field)
    raw = value.strip()
    v: Optional[str] = clean_whitespace(raw) or None
    old = current_value(opp, field)
    if field == "title":
        if not v:
            raise ReviewError("Title cannot be empty")
        opp.title = v
    elif field == "institution":
        inst = get_or_create_institution(session, v)
        opp.institution_id = inst.id if inst else None
        session.flush()
        session.refresh(opp, ["institution"])
    elif field == "category":
        cat = category_from_hint(v or "")
        if cat is None:
            raise ReviewError("Category must be 1-6 or one of the six official category names")
        opp.category, opp.category_overridden, opp.category_confidence = cat.name, True, 1.0
    elif field == "levels":
        levels = []
        for part in re.split(r"[,;/]", v or ""):
            p = part.strip().lower()
            if not p:
                continue
            lv = _LEVEL_INPUT.get(p) or next((l for l in Level if l.name.lower() == p), None)
            if lv is None:
                raise ReviewError(f"Unknown level '{part}'. Use: ss3, awaiting, 100l, 200l, other")
            levels.append(lv.name)
        opp.eligible_levels = list(dict.fromkeys(levels))
        opp.levels_basis = "Set by reviewer"
        opp.eligibility_overridden = True
    elif field == "disciplines":
        ds = []
        for part in re.split(r"[,;/]", v or ""):
            p = part.strip().lower()
            if not p:
                continue
            d = _DISC_INPUT.get(p) or next((x for x in Discipline if x.name.lower() == p), None)
            if d is None:
                raise ReviewError(f"Unknown discipline '{part}'")
            ds.append(d.name)
        opp.disciplines = ds
        opp.eligibility_overridden = True
    elif field == "nigeria":
        n = _NIGERIA_INPUT.get((v or "").lower())
        if n is None:
            raise ReviewError("Use yes, no, likely or unknown")
        opp.nigeria_eligibility = n.name
        opp.nigeria_basis = "Set by reviewer"
        opp.eligibility_overridden = True
    elif field == "funding":
        f = _FUNDING_INPUT.get((v or "").lower())
        if f is None:
            raise ReviewError("Use fully funded, partially funded, free, paid or unknown")
        opp.funding, opp.funding_overridden = f.name, True
    elif field in ("link", "source"):
        url = clean_url(v) if v else None
        if v and (not url or not is_valid_url(url)):
            raise ReviewError(f"'{v}' is not a valid http(s) URL")
        if field == "link":
            opp.application_url, opp.application_url_labelled = url, True
        else:
            opp.official_source = url
    elif field == "why":
        opp.why_worth_exploring, opp.why_generated = v, False
    elif field == "deadline":
        opp.deadline_text = v
    else:
        attr = {"who": "who_can_apply", "cost": "cost_details", "cycle": "cycle_label"}.get(field, field)
        setattr(opp, attr, v)
    analyse(opp)
    revalidate(session, opp, ctx)
    opp.last_reviewed_at = utcnow()
    detail = f"{field}: {old!r} -> {current_value(opp, field)!r}"
    add_event(session, opp, "edit", detail[:1000])
    return detail


# --- Cycles & duplicates -------------------------------------------------------


def mark_new_cycle(session: Session, ctx: AppContext, opp: Opportunity, previous_id: Optional[int], label: Optional[str]) -> None:
    if previous_id is not None:
        prev = get_opportunity(session, previous_id)
        if prev.id == opp.id:
            raise ReviewError("An opportunity cannot be its own previous cycle")
        opp.previous_cycle_id = prev.id
        for flag in session.scalars(select(DuplicateFlag).where(
            DuplicateFlag.status == "open",
            or_((DuplicateFlag.opportunity_id == opp.id) & (DuplicateFlag.other_id == prev.id),
                (DuplicateFlag.opportunity_id == prev.id) & (DuplicateFlag.other_id == opp.id)),
        )):
            flag.status, flag.resolution, flag.resolved_at = "resolved", "new_cycle", utcnow()
    if label:
        opp.cycle_label = clean_whitespace(label)
    elif opp.deadline and not opp.cycle_label:
        opp.cycle_label = str(opp.deadline.year)
    opp.republish_reason = opp.republish_reason or "New application cycle"
    add_event(session, opp, "new_cycle", f"marked as new cycle (previous #{previous_id}, label {opp.cycle_label})")
    revalidate(session, opp, ctx)
    if previous_id is not None:
        revalidate(session, session.get(Opportunity, previous_id), ctx)


RESOLUTIONS = ("distinct", "merge", "update", "new-cycle")


def resolve_flag(session: Session, ctx: AppContext, flag: DuplicateFlag, action: str) -> str:
    """Resolve a duplicate flag.

    distinct  : they are different opportunities (keep both)
    merge     : the flagged record is a duplicate; consolidate it into the other
    update    : like merge, but the flagged record's deadline/link replace the other's
                (deadline extension / updated link)
    new-cycle : the flagged record is a new application cycle of the other
    """
    if action not in RESOLUTIONS:
        raise ReviewError(f"Action must be one of: {', '.join(RESOLUTIONS)}")
    if flag.status != "open":
        raise ReviewError(f"Flag {flag.id} is already resolved ({flag.resolution})")
    new, old = flag.opportunity, flag.other
    if action == "distinct":
        msg = f"#{new.id} and #{old.id} kept as different opportunities"
    elif action == "new-cycle":
        mark_new_cycle(session, ctx, new, old.id, None)
        return f"#{new.id} recorded as a new application cycle of #{old.id}"
    else:
        changed = []
        if action == "update":
            for attr in ("deadline_text", "application_url"):
                nv = getattr(new, attr)
                if nv and nv != getattr(old, attr):
                    setattr(old, attr, nv)
                    changed.append(attr)
            if "application_url" in changed:
                old.application_url_labelled = new.application_url_labelled
        for attr in ("who_can_apply", "offers", "cost_details", "official_source", "country", "location", "description"):
            if not getattr(old, attr) and getattr(new, attr):
                setattr(old, attr, getattr(new, attr))
                changed.append(attr)
        for src in session.scalars(select(SourceRecord).where(SourceRecord.opportunity_id == new.id)):
            src.opportunity_id, src.disposition = old.id, "merged"
        new.merged_into_id = old.id
        new.quality_status = QualityStatus.REJECTED.value
        new.rejection_reason = f"Consolidated into #{old.id} (duplicate)"
        if old.quality_status == QualityStatus.APPROVED.value and "deadline_text" in changed:
            old.republish_reason = "Deadline extended"
        analyse(old)
        add_event(session, old, "merged", f"#{new.id} consolidated ({action}); updated: {', '.join(changed) or 'nothing'}")
        add_event(session, new, "merged", f"consolidated into #{old.id}")
        # Other open flags on the merged record are now moot.
        for other_flag in session.scalars(select(DuplicateFlag).where(
            DuplicateFlag.status == "open", DuplicateFlag.id != flag.id,
            or_(DuplicateFlag.opportunity_id == new.id, DuplicateFlag.other_id == new.id),
        )):
            other_flag.status, other_flag.resolution, other_flag.resolved_at = "resolved", "merged", utcnow()
        msg = f"#{new.id} consolidated into #{old.id}" + (f" (updated {', '.join(changed)})" if changed else "")
    flag.status, flag.resolution, flag.resolved_at = "resolved", action, utcnow()
    session.flush()
    revalidate(session, new, ctx)
    revalidate(session, old, ctx)
    return msg


def set_republish(session: Session, opp: Opportunity, reason: str) -> None:
    reason = clean_whitespace(reason)
    if not reason:
        raise ReviewError("Give a reason for publishing again (e.g. 'deadline extended')")
    opp.republish_reason = reason
    add_event(session, opp, "republish", reason)
