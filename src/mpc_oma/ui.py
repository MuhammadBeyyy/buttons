"""Rich terminal rendering helpers."""

from __future__ import annotations

from typing import Iterable, Optional

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from mpc_oma.dates import format_deadline
from mpc_oma.db import Opportunity
from mpc_oma.enums import CATEGORY_ORDER, Category, Discipline, Funding, NigeriaEligibility, QualityStatus, level_summary

console = Console()

STATUS_STYLE = {
    QualityStatus.READY_FOR_REVIEW.value: "bold cyan",
    QualityStatus.INCOMPLETE.value: "yellow",
    QualityStatus.DUPLICATE_SUSPECTED.value: "magenta",
    QualityStatus.EXPIRED.value: "dim red",
    QualityStatus.NOT_ELIGIBLE.value: "red",
    QualityStatus.REQUIRES_VERIFICATION.value: "dark_orange",
    QualityStatus.APPROVED.value: "bold green",
    QualityStatus.REJECTED.value: "dim",
}
SEVERITY_STYLE = {
    "expired": "red", "ineligible": "red", "duplicate": "magenta", "incomplete": "yellow",
    "verify": "dark_orange", "warning": "yellow", "info": "dim",
}


def status_text(status: str) -> Text:
    return Text(status, style=STATUS_STYLE.get(status, ""))


def short_deadline(o: Opportunity) -> str:
    if o.deadline:
        return o.deadline.isoformat() + ("?" if o.deadline_type == "ambiguous" else "")
    if o.deadline_type in ("ongoing", "rolling"):
        return o.deadline_type
    return (o.deadline_text or "—")[:14]


def opportunity_table(rows: Iterable[Opportunity], title: Optional[str] = None) -> Table:
    t = Table(title=title, show_lines=False, header_style="bold", expand=True)
    t.add_column("ID", justify="right", style="bold", no_wrap=True)
    t.add_column("Title", ratio=4)
    t.add_column("Cat", justify="center", no_wrap=True)
    t.add_column("Deadline", no_wrap=True)
    t.add_column("NG", justify="center", no_wrap=True)
    t.add_column("Status", ratio=2)
    for o in rows:
        ng = {"ELIGIBLE": "[green]yes[/]", "LIKELY": "[yellow]?[/]", "NOT_ELIGIBLE": "[red]no[/]"}.get(o.nigeria_eligibility, "[dim]–[/]")
        t.add_row(str(o.id), o.title, str(Category[o.category].number), short_deadline(o), ng, status_text(o.quality_status))
    return t


def detail_panel(o: Opportunity, show_sources: bool = False) -> Panel:
    cat = Category[o.category]
    g = Table.grid(padding=(0, 2))
    g.add_column(style="bold", no_wrap=True)
    g.add_column()

    def row(label: str, value: Optional[str], missing_style: str = "dim italic") -> None:
        g.add_row(label, value if value else Text("missing", style=missing_style))

    g.add_row("Status", status_text(o.quality_status))
    g.add_row("Category", f"{cat.number}. {cat.value}" + ("  [dim](set by reviewer)[/]" if o.category_overridden
                                                           else f"  [dim](suggested, confidence {o.category_confidence:.2f})[/]"))
    row("Institution", o.institution_name)
    row("Country", o.country)
    row("Location", o.location)
    row("Who can apply", o.who_can_apply, "bold yellow")
    g.add_row("Open to Nigerians", f"{NigeriaEligibility[o.nigeria_eligibility].value}  [dim]{o.nigeria_basis or ''}[/]")
    g.add_row("Audience", f"{level_summary(o.eligible_levels or [])}  [dim]{o.levels_basis or ''}[/]")
    g.add_row("Disciplines", ", ".join(Discipline[d].value for d in (o.disciplines or []) if d in Discipline.__members__) or "[dim]not specified[/]")
    if o.restrictions:
        g.add_row("Restrictions", "; ".join(o.restrictions))
    row("What it offers", o.offers, "bold yellow")
    g.add_row("Cost/Funding", Funding[o.funding].value + (f": {o.cost_details}" if o.cost_details else ""))
    g.add_row("Deadline", format_deadline(o.deadline, o.deadline_type, o.deadline_text, o.deadline_note)
              + (f"  [dim]({o.deadline_note})[/]" if o.deadline_note and o.deadline_type != "fixed" else ""))
    g.add_row("Opportunity status", o.opportunity_status.title())
    row("Application link", o.application_url, "bold yellow")
    row("Official source", o.official_source)
    row("Why worth exploring", o.why_worth_exploring)
    if o.description:
        g.add_row("Description", Text(o.description, style="dim"))
    if o.notes:
        g.add_row("Notes", o.notes)
    if o.cycle_label or o.previous_cycle_id:
        g.add_row("Cycle", f"{o.cycle_label or ''}" + (f"  (previous cycle #{o.previous_cycle_id})" if o.previous_cycle_id else ""))
    if o.review_notes:
        g.add_row("Review notes", o.review_notes)
    if o.rejection_reason:
        g.add_row("Rejection reason", Text(o.rejection_reason, style="red"))
    if o.merged_into_id:
        g.add_row("Consolidated into", f"#{o.merged_into_id}")
    if o.republish_reason:
        g.add_row("Republish reason", o.republish_reason)

    parts: list = [g]
    if o.quality_issues:
        it = Table.grid(padding=(0, 1))
        it.add_column(no_wrap=True)
        it.add_column()
        for i in o.quality_issues:
            it.add_row(Text(f"[{i['severity']}]", style=SEVERITY_STYLE.get(i["severity"], "")), i["message"])
        parts += [Text("\nQuality checks", style="bold underline"), it]
    if show_sources and o.sources:
        parts.append(Text("\nOriginal source material", style="bold underline"))
        for s in o.sources:
            origin = s.raw_import.source_name if s.raw_import else "?"
            label = f"import #{s.raw_import_id} · {origin} · {s.disposition}"
            if s.raw_import and s.raw_import.origin_label:
                label += f" · collected via {s.raw_import.origin_label}"
            parts.append(Panel(Text(s.block_text[:2500]), title=label, title_align="left", border_style="dim"))
    return Panel(Group(*parts), title=f"[bold]#{o.id}  {o.title}[/]", title_align="left", border_style="cyan")


def category_counts_table(counts: dict[str, int], title: str = "By category") -> Table:
    t = Table(title=title, header_style="bold")
    t.add_column("#", justify="right")
    t.add_column("Category")
    t.add_column("Count", justify="right")
    total = 0
    for cat in CATEGORY_ORDER:
        n = counts.get(cat.name, 0)
        total += n
        t.add_row(str(cat.number), cat.value, str(n))
    t.add_row("", "[bold]Total[/]", f"[bold]{total}[/]")
    return t
