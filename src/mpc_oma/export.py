"""Export stored opportunity records (all statuses) to CSV, JSON or Markdown."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Iterable

from mpc_oma.db import Opportunity
from mpc_oma.enums import Category, Discipline, Funding, NigeriaEligibility, level_summary
from mpc_oma.publish.csv_writer import safe_cell

EXPORT_FORMATS = ("csv", "json", "md")


def record_dict(o: Opportunity) -> dict:
    return {
        "id": o.id,
        "title": o.title,
        "institution": o.institution_name,
        "category": Category[o.category].value,
        "quality_status": o.quality_status,
        "country": o.country,
        "location": o.location,
        "who_can_apply": o.who_can_apply,
        "eligible_levels": level_summary(o.eligible_levels or []),
        "disciplines": ", ".join(Discipline[d].value for d in (o.disciplines or []) if d in Discipline.__members__),
        "open_to_nigerians": NigeriaEligibility[o.nigeria_eligibility].value,
        "nigeria_basis": o.nigeria_basis,
        "restrictions": "; ".join(o.restrictions or []),
        "offers": o.offers,
        "funding": Funding[o.funding].value,
        "cost_details": o.cost_details,
        "deadline": o.deadline.isoformat() if o.deadline else None,
        "deadline_text": o.deadline_text,
        "deadline_type": o.deadline_type,
        "opportunity_status": o.opportunity_status,
        "application_url": o.application_url,
        "official_source": o.official_source,
        "why_worth_exploring": o.why_worth_exploring,
        "notes": o.notes,
        "review_notes": o.review_notes,
        "rejection_reason": o.rejection_reason,
        "issues": "; ".join(i["message"] for i in (o.quality_issues or [])),
        "missing_fields": ", ".join(o.missing_fields or []),
        "cycle_label": o.cycle_label,
        "previous_cycle_id": o.previous_cycle_id,
        "merged_into_id": o.merged_into_id,
        "imported_at": o.created_at.isoformat() if o.created_at else None,
        "last_reviewed_at": o.last_reviewed_at.isoformat() if o.last_reviewed_at else None,
    }


def export_records(records: Iterable[Opportunity], fmt: str, path: Path) -> int:
    rows = [record_dict(o) for o in records]
    if fmt == "json":
        path.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    elif fmt == "csv":
        with path.open("w", newline="", encoding="utf-8-sig") as fh:
            cols = list(rows[0].keys()) if rows else ["id", "title"]
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow({k: safe_cell(v) for k, v in r.items()})
    elif fmt == "md":
        lines = ["# MPC OMA records export", ""]
        for r in rows:
            lines += [f"## #{r['id']} {r['title']}", ""]
            for k, v in r.items():
                if k not in ("id", "title") and v not in (None, ""):
                    lines.append(f"- **{k.replace('_', ' ').title()}:** {v}")
            lines.append("")
        path.write_text("\n".join(lines), encoding="utf-8")
    else:
        raise ValueError(f"Format must be one of {EXPORT_FORMATS}")
    return len(rows)
