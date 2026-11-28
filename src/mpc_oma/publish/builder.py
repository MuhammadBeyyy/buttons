"""Selects approved opportunities, assigns continuous serial numbers and
writes all publication files into ``output/<week id>/``."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from mpc_oma.config import AppContext
from mpc_oma.dates import format_deadline
from mpc_oma.db import Opportunity, Publication, PublicationItem, add_event, utcnow
from mpc_oma.enums import CATEGORY_ORDER, Category, DeadlineType, Funding, QualityStatus
from mpc_oma.writing import clean_text, ensure_sentence, funding_line


class PublicationExistsError(Exception):
    pass


FIELD_ORDER = [
    ("who", "Who Can Apply"),
    ("offers", "What It Offers"),
    ("cost", "Cost/Funding"),
    ("deadline", "Deadline"),
    ("why", "Why It Is Worth Exploring"),
    ("link", "Application Link"),
    ("source", "Official Source"),
]
LINK_FIELDS = {"link", "source"}
NOT_PROVIDED = "Not provided"


@dataclass
class PubItem:
    serial: int
    category: Category
    opportunity_id: int
    title: str
    fields: dict[str, str]
    institution: Optional[str] = None


@dataclass
class PublicationPlan:
    week_id: str
    period_start: date
    period_end: date
    items: list[PubItem] = field(default_factory=list)
    excluded: list[tuple[int, str, str]] = field(default_factory=list)  # (id, title, reason)

    @property
    def counts(self) -> dict[Category, int]:
        c = {cat: 0 for cat in CATEGORY_ORDER}
        for it in self.items:
            c[it.category] += 1
        return c

    @property
    def total(self) -> int:
        return len(self.items)

    def by_category(self) -> list[tuple[Category, list[PubItem]]]:
        return [(cat, [i for i in self.items if i.category == cat]) for cat in CATEGORY_ORDER
                if any(i.category == cat for i in self.items)]

    @property
    def period_label(self) -> str:
        s, e = self.period_start, self.period_end
        if s.year == e.year:
            if s.month == e.month:
                return f"{s.day}–{e.day} {e.strftime('%B %Y')}"
            return f"{s.day} {s.strftime('%B')} – {e.day} {e.strftime('%B %Y')}"
        return f"{s.day} {s.strftime('%B %Y')} – {e.day} {e.strftime('%B %Y')}"


def week_id_for(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def parse_week_id(week_id: str) -> tuple[date, date]:
    m = re.fullmatch(r"(\d{4})-W(\d{1,2})", week_id.strip().upper())
    if not m:
        raise ValueError("Week must look like 2026-W48")
    y, w = int(m.group(1)), int(m.group(2))
    start = date.fromisocalendar(y, w, 1)
    return start, start + timedelta(days=6)


def render_fields(opp: Opportunity) -> dict[str, str]:
    who = ensure_sentence(clean_text(opp.who_can_apply)) or "Not stated. Check the official source."
    offers = ensure_sentence(clean_text(opp.offers)) or "Not stated. Check the official source."
    cost = funding_line(Funding[opp.funding], opp.cost_details)
    deadline = format_deadline(opp.deadline, opp.deadline_type, opp.deadline_text, opp.deadline_note)
    why = ensure_sentence(clean_text(opp.why_worth_exploring)) or ""
    return {
        "who": who,
        "offers": offers,
        "cost": ensure_sentence(cost) or cost,
        "deadline": deadline,
        "why": why,
        "link": opp.application_url or NOT_PROVIDED,
        "source": opp.official_source or NOT_PROVIDED,
    }


def _sort_key(o: Opportunity) -> tuple:
    if o.deadline and o.deadline_type == DeadlineType.FIXED.value:
        return (0, o.deadline, o.title.lower())
    return (1, date.max, o.title.lower())


def plan_publication(session: Session, ctx: AppContext, week_id: Optional[str] = None) -> PublicationPlan:
    today = ctx.today()
    week_id = (week_id or week_id_for(today)).upper()
    start, end = parse_week_id(week_id)
    plan = PublicationPlan(week_id=week_id, period_start=start, period_end=end)

    approved = session.scalars(
        select(Opportunity).where(
            Opportunity.quality_status == QualityStatus.APPROVED.value, Opportunity.merged_into_id.is_(None)
        )
    ).all()
    published_elsewhere: dict[int, str] = {}
    for item, wk in session.execute(
        select(PublicationItem, Publication.week_id).join(Publication).where(Publication.week_id != week_id)
    ):
        published_elsewhere.setdefault(item.opportunity_id, wk)

    selected: list[Opportunity] = []
    for o in approved:
        if ctx.settings.publication.exclude_expired and o.deadline and o.deadline < today and o.deadline_type in (
            DeadlineType.FIXED.value, DeadlineType.AMBIGUOUS.value,
        ):
            plan.excluded.append((o.id, o.title, f"Deadline {o.deadline.isoformat()} has passed"))
            continue
        if o.id in published_elsewhere and not o.republish_reason:
            plan.excluded.append((o.id, o.title, f"Already published in {published_elsewhere[o.id]} "
                                  f"(use 'oma republish {o.id}' with a reason to include again)"))
            continue
        selected.append(o)

    serial = 0
    for cat in CATEGORY_ORDER:
        for o in sorted((x for x in selected if x.category == cat.name), key=_sort_key):
            serial += 1
            plan.items.append(PubItem(serial=serial, category=cat, opportunity_id=o.id, title=o.title,
                                      fields=render_fields(o), institution=o.institution_name))
    return plan


def publication_dir(ctx: AppContext, week_id: str) -> Path:
    return ctx.output_dir / week_id


def write_publication(session: Session, ctx: AppContext, plan: PublicationPlan, overwrite: bool = False) -> list[Path]:
    from mpc_oma.publish.csv_writer import write_tracker
    from mpc_oma.publish.docx_writer import write_docx
    from mpc_oma.publish.markdown_writer import write_markdown, write_summary

    if plan.total == 0:
        raise ValueError("There are no approved opportunities to publish. Approve records with 'oma approve'.")
    out = publication_dir(ctx, plan.week_id)
    existing = session.scalar(select(Publication).where(Publication.week_id == plan.week_id))
    if (existing is not None or (out.exists() and any(out.iterdir()))) and not overwrite:
        raise PublicationExistsError(f"A publication for {plan.week_id} already exists in {out}")
    out.mkdir(parents=True, exist_ok=True)

    base = f"MPC_Ummah_Opportunity_{plan.week_id}"
    files = [
        write_docx(plan, ctx, out / f"{base}.docx"),
        write_markdown(plan, ctx, out / f"{base}.md"),
        write_tracker(plan, session, out / f"Opportunity_Tracker_{plan.week_id}.csv"),
        write_summary(plan, ctx, out / f"Publication_Summary_{plan.week_id}.md"),
    ]

    if existing is not None:
        existing.items.clear()
        session.flush()
        pub = existing
    else:
        pub = Publication(week_id=plan.week_id, period_start=plan.period_start, period_end=plan.period_end, output_dir="")
        session.add(pub)
    pub.period_start, pub.period_end = plan.period_start, plan.period_end
    pub.generated_at = utcnow()
    pub.output_dir = str(out)
    pub.total = plan.total
    pub.counts = {c.name: n for c, n in plan.counts.items()}
    pub.files = [str(f) for f in files]
    for it in plan.items:
        pub.items.append(PublicationItem(opportunity_id=it.opportunity_id, serial=it.serial,
                                         category=it.category.name, title_snapshot=it.title))
        opp = session.get(Opportunity, it.opportunity_id)
        opp.republish_reason = None
        add_event(session, opp, "published", f"{plan.week_id} as #{it.serial}")
    session.flush()
    return files
