"""Markdown publication and publication summary."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from mpc_oma.config import AppContext
from mpc_oma.enums import CATEGORY_ORDER
from mpc_oma.normalize import is_valid_url
from mpc_oma.publish.builder import FIELD_ORDER, LINK_FIELDS, NOT_PROVIDED, PublicationPlan


def render_markdown(plan: PublicationPlan, ctx: AppContext) -> str:
    out: list[str] = [
        f"# {ctx.settings.organisation_name}",
        f"## {ctx.settings.publication_title}",
        "",
        f"**Reporting period:** {plan.period_label}  ",
        f"**Week:** {plan.week_id}",
        "",
        "## Opportunity Dashboard",
        "",
        "| Category | Opportunities |",
        "|---|---:|",
    ]
    counts = plan.counts
    for cat in CATEGORY_ORDER:
        out.append(f"| {cat.number}. {cat.value} | {counts[cat]} |")
    out += [f"| **Total approved opportunities** | **{plan.total}** |", ""]
    for cat, items in plan.by_category():
        out += [f"## {cat.value}", ""]
        for it in items:
            out += [f"### {it.serial}. {it.title}", ""]
            for key, label in FIELD_ORDER:
                value = it.fields.get(key) or ""
                if key == "why" and not value:
                    continue
                if key in LINK_FIELDS and value != NOT_PROVIDED and is_valid_url(value):
                    value = f"<{value}>"
                out += [f"**{label}:**  ", value, ""]
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def write_markdown(plan: PublicationPlan, ctx: AppContext, path: Path) -> Path:
    path.write_text(render_markdown(plan, ctx), encoding="utf-8")
    return path


def write_summary(plan: PublicationPlan, ctx: AppContext, path: Path) -> Path:
    lines = [
        f"# Publication summary: {plan.week_id}",
        "",
        f"- Reporting period: {plan.period_label}",
        f"- Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"- Approved opportunities published: {plan.total}",
        "",
        "## By category",
        "",
    ]
    for cat, n in plan.counts.items():
        lines.append(f"- {cat.number}. {cat.value}: {n}")
    lines += ["", "## Published items", "", "| # | Category | Title | Record ID |", "|---:|---|---|---:|"]
    for it in plan.items:
        lines.append(f"| {it.serial} | {it.category.value} | {it.title} | {it.opportunity_id} |")
    if plan.excluded:
        lines += ["", "## Approved but not included", ""]
        for oid, title, reason in plan.excluded:
            lines.append(f"- #{oid} {title}: {reason}")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
