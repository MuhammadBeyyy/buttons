"""CSV opportunity tracker for a publication."""

from __future__ import annotations

import csv
from pathlib import Path

from sqlalchemy.orm import Session

from mpc_oma.db import Opportunity
from mpc_oma.enums import Discipline, NigeriaEligibility, level_summary
from mpc_oma.publish.builder import PublicationPlan

TRACKER_COLUMNS = [
    "Serial", "Category", "Opportunity Title", "Organizing Institution", "Who Can Apply", "What It Offers",
    "Cost/Funding", "Deadline", "Deadline (ISO)", "Open to Nigerians", "Audience", "Disciplines",
    "Application Link", "Official Source", "Week", "Record ID",
]


def safe_cell(value: object) -> str:
    """Neutralise spreadsheet formula injection (=, +, -, @ at the start)."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def write_tracker(plan: PublicationPlan, session: Session, path: Path) -> Path:
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(TRACKER_COLUMNS)
        for it in plan.items:
            o = session.get(Opportunity, it.opportunity_id)
            w.writerow([safe_cell(x) for x in [
                it.serial, it.category.value, it.title, o.institution_name or "", it.fields["who"], it.fields["offers"],
                it.fields["cost"], it.fields["deadline"], o.deadline.isoformat() if o.deadline else "",
                NigeriaEligibility[o.nigeria_eligibility].value, level_summary(o.eligible_levels or []),
                ", ".join(Discipline[d].value for d in (o.disciplines or []) if d in Discipline.__members__),
                it.fields["link"], it.fields["source"], plan.week_id, o.id,
            ]])
    return path
