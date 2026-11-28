"""MPC OMA command-line interface (``oma``)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import typer
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
from sqlalchemy import func, or_, select

from mpc_oma import __version__
from mpc_oma.backup import BackupError, create_backup, list_backups, restore_backup, verify_backup
from mpc_oma.categorize import category_from_hint, suggest_category
from mpc_oma.config import AppContext, load_context
from mpc_oma.db import Database, DuplicateFlag, Institution, LinkCheck, Opportunity, Publication, RawImport, add_event
from mpc_oma.enums import CATEGORY_ORDER, Category, QualityStatus
from mpc_oma.export import EXPORT_FORMATS, export_records
from mpc_oma.logging_setup import setup_logging
from mpc_oma.pipeline import ImportReport, ProcessReport, import_paths, import_text, pending_count, process_pending
from mpc_oma.publish import PublicationExistsError, plan_publication, write_publication
from mpc_oma.publish.builder import publication_dir
from mpc_oma.review import (
    EDITABLE_FIELDS,
    RESOLUTIONS,
    ReviewError,
    add_note,
    approve,
    current_value,
    edit_field,
    get_opportunity,
    mark_new_cycle,
    reject,
    reopen,
    resolve_flag,
    set_republish,
)
from mpc_oma.ui import category_counts_table, console, detail_panel, opportunity_table, status_text

app = typer.Typer(
    name="oma",
    help="MPC Ummah Opportunity Manager: import research → process → review → approve → publish.",
    add_completion=False,
    no_args_is_help=False,
    rich_markup_mode="rich",
    context_settings={"help_option_names": ["-h", "--help"]},
)

REVIEW_STATUSES = [
    QualityStatus.READY_FOR_REVIEW.value,
    QualityStatus.REQUIRES_VERIFICATION.value,
    QualityStatus.INCOMPLETE.value,
    QualityStatus.DUPLICATE_SUSPECTED.value,
]

_state: dict[str, object] = {}


def ctx() -> AppContext:
    if "ctx" not in _state:
        c = load_context()
        setup_logging(c.logs_dir)
        _state["ctx"] = c
    return _state["ctx"]  # type: ignore[return-value]


def db() -> Database:
    if "db" not in _state:
        _state["db"] = Database(ctx().db_path)
    return _state["db"]  # type: ignore[return-value]


def fail(msg: str, code: int = 1) -> None:
    console.print(f"[bold red]Error:[/] {msg}")
    raise typer.Exit(code)


@app.callback(invoke_without_command=True)
def _main(
    typer_ctx: typer.Context,
    version: bool = typer.Option(False, "--version", help="Show the version and exit."),
) -> None:
    if version:
        console.print(f"MPC OMA {__version__}")
        raise typer.Exit()
    if typer_ctx.invoked_subcommand is None:
        show_help()


# ---------------------------------------------------------------------------
# Help / init
# ---------------------------------------------------------------------------

HELP_SECTIONS = [
    ("Collect", [
        ("oma import FILE|FOLDER ...", "Import research (TXT, MD, CSV, JSON, DOCX, PDF). Folders are scanned."),
        ("oma import", "With no path: import everything in input/incoming/."),
        ("oma paste", "Paste research straight into the terminal (finish with END on its own line)."),
        ("oma add", "Type in one opportunity field by field."),
        ("oma process", "Extract, normalise, classify and deduplicate pending imports (runs automatically)."),
    ]),
    ("Review", [
        ("oma review", "Walk through records needing review: approve / reject / edit / note."),
        ("oma review --list", "Only list them."),
        ("oma list [--status S] [--category N]", "List records."),
        ("oma show ID [--sources]", "Full record, quality checks and original source text."),
        ("oma approve ID [ID ...]", "Approve for publication (--force past blocking issues)."),
        ("oma reject ID -r REASON", "Reject with a reason (kept in history)."),
        ("oma edit ID [--set field=value]", "Edit fields (interactive without --set)."),
        ("oma category ID N", "Change category (1-6)."),
        ("oma note ID TEXT", "Add a review note."),
        ("oma duplicates", "Suspected duplicates; resolve with 'oma resolve FLAG ACTION'."),
        ("oma new-cycle ID --previous OLD_ID", "Mark a record as a new application cycle."),
        ("oma reopen ID", "Send an approved/rejected record back to review."),
    ]),
    ("Publish", [
        ("oma publish [--week 2026-W48]", "Preview and generate DOCX, Markdown, CSV and summary."),
        ("oma history [WEEK]", "Previous publications."),
        ("oma republish ID -r REASON", "Allow a published record to appear again (e.g. deadline extended)."),
    ]),
    ("Data", [
        ("oma dashboard", "Statistics and processing summary."),
        ("oma search QUERY", "Search all records, including rejected and published ones."),
        ("oma export [--format csv|json|md]", "Export records."),
        ("oma backup / oma restore [FILE]", "Back up or restore the database, config and publications."),
        ("oma check-links", "OPTIONAL network check that links respond (off by default)."),
        ("oma init", "Create folders, database and default config."),
    ]),
]


def show_help() -> None:
    console.print(Panel.fit(
        "[bold]MPC Ummah Opportunity Manager[/]  (MPC OMA "
        f"{__version__})\nWorks fully offline. Workflow: [cyan]import → process → review → approve → publish[/]",
        border_style="cyan",
    ))
    for section, cmds in HELP_SECTIONS:
        t = Table(title=section, title_justify="left", show_header=False, box=None, padding=(0, 2))
        t.add_column(style="bold green", no_wrap=True)
        t.add_column()
        for c, d in cmds:
            t.add_row(c, d)
        console.print(t)
    console.print("\nRun [bold]oma COMMAND --help[/] for options of any command.")


@app.command("help")
def help_cmd() -> None:
    """Show the available commands grouped by workflow step."""
    show_help()


@app.command()
def init() -> None:
    """Create the folders, database and default configuration."""
    c = ctx()
    db()
    console.print(f"[green]✓[/] MPC OMA is ready in [bold]{c.home}[/]")
    for label, p in (("Database", c.db_path), ("Incoming", c.incoming_dir), ("Output", c.output_dir),
                     ("Archive", c.archive_dir), ("Backups", c.backups_dir), ("Config", c.config_path)):
        console.print(f"  {label:9} {p}")
    if not c.config_path.exists():
        console.print("[yellow]No oma.yaml found; defaults are in use.[/]")


# ---------------------------------------------------------------------------
# Collect
# ---------------------------------------------------------------------------


def _print_import(rep: ImportReport) -> None:
    for rid, name in rep.imported:
        console.print(f"[green]✓[/] Imported [bold]{name}[/] (import #{rid})")
    for name, prior in rep.repeats:
        console.print(f"[yellow]↺[/] {name}: identical to import #{prior}, recorded as a repeated submission (not reprocessed)")
    for e in rep.errors:
        console.print(f"[red]✗[/] {e}")


def _print_process(rep: ProcessReport) -> None:
    t = Table(title="Processing summary", show_header=False, title_justify="left")
    t.add_column(style="bold")
    t.add_column(justify="right")
    rows = [
        ("Imports processed", rep.imports_processed),
        ("Opportunities extracted", rep.extracted),
        ("New records created", len(rep.created)),
        ("Exact duplicates consolidated", rep.exact_duplicates),
        ("  of which previously published", rep.previously_published),
        ("  of which previously rejected", rep.previously_rejected),
        ("New application cycles", rep.new_cycles),
        ("  of which reopened", rep.reopened),
        ("Earlier cycles linked as history", rep.earlier_cycles),
        ("Likely duplicates flagged", rep.likely_duplicates),
        ("Possible related flagged", rep.possible_related),
        ("Possible deadline extensions", rep.extended_deadlines),
        ("Possibly updated links", rep.updated_links),
        ("Non-opportunity text skipped", rep.skipped_segments),
    ]
    for label, n in rows:
        t.add_row(label, str(n))
    console.print(t)
    if rep.status_counts:
        s = Table(title="New records by status", title_justify="left", header_style="bold")
        s.add_column("Status")
        s.add_column("Count", justify="right")
        for st in QualityStatus:
            if rep.status_counts.get(st.value):
                s.add_row(status_text(st.value), str(rep.status_counts[st.value]))
        console.print(s)
    for f in rep.failures:
        console.print(f"[red]✗[/] {f}")
    if rep.created or rep.exact_duplicates:
        console.print("Next: [bold]oma review[/] to inspect and approve, or [bold]oma duplicates[/] for suspected duplicates.")


def _maybe_process(no_process: bool) -> None:
    if no_process or not ctx().settings.import_.process_after_import:
        n = pending_count(db())
        if n:
            console.print(f"{n} import(s) waiting. Run [bold]oma process[/].")
        return
    with console.status("Processing imported research..."):
        rep = process_pending(ctx(), db())
    _print_process(rep)


@app.command("import")
def import_cmd(
    paths: Optional[list[Path]] = typer.Argument(None, help="Files and/or folders. Default: input/incoming/"),
    source: Optional[str] = typer.Option(None, "--source", "-s", help="Where the research came from (kept internally, never published)."),
    force: bool = typer.Option(False, "--force", help="Re-import content even if it was imported before."),
    no_process: bool = typer.Option(False, "--no-process", help="Only store the files; process later."),
) -> None:
    """Import research files (TXT, Markdown, CSV, JSON, DOCX, PDF) or whole folders."""
    targets = list(paths or [])
    if not targets:
        targets = [ctx().incoming_dir]
        console.print(f"Importing from [bold]{ctx().incoming_dir}[/]")
    rep = import_paths(ctx(), db(), targets, origin=source, force=force)
    _print_import(rep)
    if rep.imported:
        _maybe_process(no_process)
    elif not rep.repeats:
        raise typer.Exit(1)


def read_pasted(stream=None) -> str:
    stream = stream or sys.stdin
    lines = []
    for line in stream:
        if line.strip().upper() == "END":
            break
        lines.append(line.rstrip("\n"))
    return "\n".join(lines)


@app.command()
def paste(
    source: Optional[str] = typer.Option(None, "--source", "-s", help="Where the research came from (internal only)."),
    name: str = typer.Option("pasted text", "--name", help="Label for this paste."),
    no_process: bool = typer.Option(False, "--no-process"),
) -> None:
    """Paste research (one or many opportunities, any format) into the terminal."""
    if sys.stdin.isatty():
        console.print(Panel(
            "Paste your research below. It can contain many opportunities, links, tables or notes.\n"
            "When finished, type [bold]END[/] on its own line and press Enter (or press Ctrl-D).",
            title="oma paste", border_style="cyan",
        ))
    text = read_pasted()
    rep = import_text(ctx(), db(), text, name=name, origin=source)
    _print_import(rep)
    if rep.imported:
        _maybe_process(no_process)


@app.command()
def add() -> None:
    """Enter one opportunity manually, field by field (blank = missing)."""
    console.print("[bold]Add an opportunity[/]. Leave a field blank if the information is not available.")
    title = Prompt.ask("[bold]Opportunity title[/]").strip()
    if not title:
        fail("A title is required")
    fields = [
        ("Organizer", "Organizing institution"), ("Who can apply", "Who can apply"),
        ("What it offers", "What it offers"), ("Cost/Funding", "Cost/funding (e.g. Free, Fully funded, ₦5,000 fee)"),
        ("Deadline", "Deadline (e.g. 30 June 2026, ongoing)"), ("Country", "Country"), ("Location", "Location"),
        ("Application link", "Application link"), ("Official source", "Official source"),
        ("Why it is worth exploring", "Why it is worth exploring (optional)"), ("Notes", "Notes"),
    ]
    lines = [f"Title: {title}"]
    for label, prompt in fields:
        v = Prompt.ask(prompt, default="", show_default=False).strip()
        if v:
            lines.append(f"{label}: {v}")
    cat, conf, _ = suggest_category(title, None, None, None)
    console.print("Categories: " + "  ".join(f"{c.number}. {c.value}" for c in CATEGORY_ORDER))
    choice = Prompt.ask("Category", default=str(cat.number))
    chosen = category_from_hint(choice)
    rep = import_text(ctx(), db(), "\n".join(lines), name="manual entry", force=True)
    if not rep.imported:
        fail("Nothing was saved")
    prep = process_pending(ctx(), db())
    _print_process(prep)
    if chosen and prep.created:
        with db().session() as s:
            opp = s.get(Opportunity, prep.created[-1])
            edit_field(s, ctx(), opp, "category", str(chosen.number))
            s.commit()
            console.print(detail_panel(opp))


@app.command()
def process() -> None:
    """Extract, normalise, categorise, assess and deduplicate pending imports."""
    n = pending_count(db())
    if not n:
        console.print("No pending imports. Use [bold]oma import[/] or [bold]oma paste[/] first.")
        return
    with console.status(f"Processing {n} import(s)..."):
        rep = process_pending(ctx(), db())
    _print_process(rep)


# ---------------------------------------------------------------------------
# Review
# ---------------------------------------------------------------------------


def _query(s, statuses: Optional[list[str]] = None, category: Optional[str] = None, include_merged: bool = False):
    q = select(Opportunity)
    if not include_merged:
        q = q.where(Opportunity.merged_into_id.is_(None))
    if statuses:
        q = q.where(Opportunity.quality_status.in_(statuses))
    if category:
        cat = category_from_hint(category)
        if cat is None:
            fail("Category must be 1-6 or an official category name")
        q = q.where(Opportunity.category == cat.name)
    return q.order_by(Opportunity.id)


def _cat_sorted(rows):
    return sorted(rows, key=lambda o: (CATEGORY_ORDER.index(Category[o.category]), o.id))


def _status_arg(status: Optional[str]) -> Optional[list[str]]:
    if not status:
        return None
    s = status.strip().upper().replace("-", " ").replace("_", " ")
    aliases = {"READY": "READY FOR REVIEW", "INCOMPLETE": "INCOMPLETE INFORMATION", "DUPLICATE": "DUPLICATE SUSPECTED",
               "NOT ELIGIBLE": "NOT ELIGIBLE FOR TARGET AUDIENCE", "VERIFY": "REQUIRES VERIFICATION",
               "APPROVED": "APPROVED FOR PUBLICATION", "PENDING": None}
    if s == "PENDING":
        return REVIEW_STATUSES
    s = aliases.get(s, s)
    valid = [q.value for q in QualityStatus]
    if s not in valid:
        fail(f"Unknown status '{status}'. Use one of: ready, verify, incomplete, duplicate, expired, not-eligible, approved, rejected, pending")
    return [s]


@app.command("list")
def list_cmd(
    status: Optional[str] = typer.Option(None, "--status", "-s", help="ready, verify, incomplete, duplicate, expired, not-eligible, approved, rejected, pending"),
    category: Optional[str] = typer.Option(None, "--category", "-c", help="1-6 or category name"),
    limit: int = typer.Option(200, "--limit", "-n"),
) -> None:
    """List stored opportunities."""
    with db().session() as s:
        rows = _cat_sorted(s.scalars(_query(s, _status_arg(status), category).limit(limit)).all())
        if not rows:
            console.print("No matching records.")
            return
        console.print(opportunity_table(rows, title=f"{len(rows)} record(s)"))


@app.command()
def show(
    opp_id: int = typer.Argument(..., metavar="ID"),
    sources: bool = typer.Option(False, "--sources", help="Include the original imported text."),
) -> None:
    """Show a complete opportunity record with its quality checks."""
    with db().session() as s:
        try:
            o = get_opportunity(s, opp_id)
        except ReviewError as e:
            fail(str(e))
        console.print(detail_panel(o, show_sources=sources))
        flags = s.scalars(select(DuplicateFlag).where(
            DuplicateFlag.status == "open", or_(DuplicateFlag.opportunity_id == o.id, DuplicateFlag.other_id == o.id))).all()
        for f in flags:
            other = f.other if f.opportunity_id == o.id else f.opportunity
            console.print(f"[magenta]Duplicate flag {f.id}[/]: {f.classification.lower()} of #{other.id} "
                          f"'{other.title}' ({f.score:.0f}) – {'; '.join(f.reasons)}")


@app.command("approve")
def approve_cmd(
    ids: list[int] = typer.Argument(..., metavar="ID..."),
    force: bool = typer.Option(False, "--force", help="Approve despite blocking issues (expired, incomplete, ...)."),
    note: Optional[str] = typer.Option(None, "--note", "-n", help="Review note to attach."),
) -> None:
    """Approve one or more opportunities for publication."""
    failed = False
    with db().session() as s:
        for i in ids:
            try:
                o = get_opportunity(s, i)
                warnings = approve(s, ctx(), o, force=force, note=note)
                s.commit()
                console.print(f"[green]✓[/] #{i} approved: {o.title}")
                for w in warnings:
                    console.print(f"   [dark_orange]check:[/] {w}")
            except ReviewError as e:
                s.rollback()
                failed = True
                console.print(f"[red]✗[/] #{i}: {e}")
    if failed:
        raise typer.Exit(1)


@app.command("reject")
def reject_cmd(
    opp_id: int = typer.Argument(..., metavar="ID"),
    reason: Optional[str] = typer.Option(None, "--reason", "-r", help="Why it is rejected."),
) -> None:
    """Reject an opportunity (it stays in the database with the reason)."""
    reason = reason or Prompt.ask("Reason for rejection")
    with db().session() as s:
        try:
            o = get_opportunity(s, opp_id)
            reject(s, o, reason)
            s.commit()
        except ReviewError as e:
            fail(str(e))
        console.print(f"[yellow]✓[/] #{opp_id} rejected: {reason}")


@app.command("reopen")
def reopen_cmd(opp_id: int = typer.Argument(..., metavar="ID")) -> None:
    """Return an approved or rejected record to the review queue."""
    with db().session() as s:
        try:
            o = get_opportunity(s, opp_id)
        except ReviewError as e:
            fail(str(e))
        reopen(s, ctx(), o)
        s.commit()
        console.print(f"#{opp_id} is now ", status_text(o.quality_status))


def _interactive_edit(s, o: Opportunity) -> None:
    keys = list(EDITABLE_FIELDS)
    while True:
        t = Table(show_header=False, box=None)
        for n, k in enumerate(keys, 1):
            t.add_row(f"[bold]{n:>2}[/]", EDITABLE_FIELDS[k], (current_value(o, k) or "[dim]—[/]")[:70])
        console.print(t)
        choice = Prompt.ask("Field number to edit (Enter to finish)", default="", show_default=False).strip()
        if not choice:
            return
        try:
            key = keys[int(choice) - 1] if choice.isdigit() else choice
            new = Prompt.ask(f"New value for {EDITABLE_FIELDS.get(key, key)} (blank clears)", default="", show_default=False)
            detail = edit_field(s, ctx(), o, key, new)
            s.commit()
            console.print(f"[green]✓[/] {detail}")
        except (ReviewError, IndexError, ValueError) as e:
            s.rollback()
            console.print(f"[red]✗[/] {e}")


@app.command()
def edit(
    opp_id: int = typer.Argument(..., metavar="ID"),
    sets: Optional[list[str]] = typer.Option(None, "--set", help="field=value (repeatable). Fields: " + ", ".join(EDITABLE_FIELDS)),
) -> None:
    """Edit an opportunity: details, category, eligibility, deadline, links, why-worth-exploring..."""
    with db().session() as s:
        try:
            o = get_opportunity(s, opp_id)
        except ReviewError as e:
            fail(str(e))
        if not sets:
            _interactive_edit(s, o)
        else:
            for item in sets:
                if "=" not in item:
                    fail(f"--set needs field=value (got '{item}')")
                k, v = item.split("=", 1)
                try:
                    console.print(f"[green]✓[/] {edit_field(s, ctx(), o, k, v)}")
                except ReviewError as e:
                    s.rollback()
                    fail(str(e))
            s.commit()
        console.print(detail_panel(o))


@app.command()
def category(opp_id: int = typer.Argument(..., metavar="ID"), number: str = typer.Argument(..., help="1-6 or name")) -> None:
    """Change an opportunity's category."""
    with db().session() as s:
        try:
            o = get_opportunity(s, opp_id)
            edit_field(s, ctx(), o, "category", number)
            s.commit()
        except ReviewError as e:
            fail(str(e))
        console.print(f"[green]✓[/] #{opp_id} → {Category[o.category].value}")


@app.command()
def note(opp_id: int = typer.Argument(..., metavar="ID"), text: list[str] = typer.Argument(...)) -> None:
    """Add a review note to an opportunity."""
    with db().session() as s:
        try:
            o = get_opportunity(s, opp_id)
        except ReviewError as e:
            fail(str(e))
        add_note(s, o, " ".join(text))
        s.commit()
        console.print(f"[green]✓[/] Note added to #{opp_id}")


@app.command("new-cycle")
def new_cycle(
    opp_id: int = typer.Argument(..., metavar="ID"),
    previous: Optional[int] = typer.Option(None, "--previous", "-p", help="ID of the earlier cycle."),
    label: Optional[str] = typer.Option(None, "--label", "-l", help="Cycle label, e.g. 2026 or 'Cohort 5'."),
) -> None:
    """Mark an opportunity as a new application cycle (eligible for publication again)."""
    with db().session() as s:
        try:
            o = get_opportunity(s, opp_id)
            mark_new_cycle(s, ctx(), o, previous, label)
            s.commit()
        except ReviewError as e:
            fail(str(e))
        console.print(f"[green]✓[/] #{opp_id} marked as a new cycle" + (f" of #{previous}" if previous else ""))


@app.command()
def republish(
    opp_id: int = typer.Argument(..., metavar="ID"),
    reason: str = typer.Option(..., "--reason", "-r", help="e.g. 'deadline extended'"),
) -> None:
    """Allow an already-published opportunity into the next publication."""
    with db().session() as s:
        try:
            o = get_opportunity(s, opp_id)
            set_republish(s, o, reason)
            s.commit()
        except ReviewError as e:
            fail(str(e))
        console.print(f"[green]✓[/] #{opp_id} may be published again: {reason}")


def _review_one(s, o: Opportunity) -> str:
    console.print(detail_panel(o))
    flags = s.scalars(select(DuplicateFlag).where(
        DuplicateFlag.status == "open", or_(DuplicateFlag.opportunity_id == o.id, DuplicateFlag.other_id == o.id))).all()
    for f in flags:
        other = f.other if f.opportunity_id == o.id else f.opportunity
        console.print(f"[magenta]Duplicate flag {f.id}[/]: {f.classification.lower()} of #{other.id} '{other.title}' – {'; '.join(f.reasons)}")
    while True:
        action = Prompt.ask(
            "[bold]a[/]pprove  [bold]r[/]eject  [bold]e[/]dit  [bold]c[/]ategory  [bold]n[/]ote  "
            + ("[bold]d[/]uplicate  " if flags else "") + "[bold]s[/]ources  [bold]k[/] skip  [bold]q[/]uit",
            default="k",
        ).strip().lower()
        try:
            if action in ("a", "approve"):
                try:
                    warnings = approve(s, ctx(), o)
                except ReviewError as e:
                    console.print(f"[red]{e}[/]")
                    if Confirm.ask("Approve anyway?", default=False):
                        warnings = approve(s, ctx(), o, force=True)
                    else:
                        continue
                s.commit()
                console.print(f"[green]✓ Approved[/]")
                for w in warnings:
                    console.print(f"   [dark_orange]check:[/] {w}")
                return "next"
            if action in ("r", "reject"):
                reject(s, o, Prompt.ask("Reason"))
                s.commit()
                console.print("[yellow]✓ Rejected[/]")
                return "next"
            if action in ("e", "edit"):
                _interactive_edit(s, o)
                console.print(detail_panel(o))
            elif action in ("c", "category"):
                console.print("  ".join(f"{c.number}. {c.value}" for c in CATEGORY_ORDER))
                edit_field(s, ctx(), o, "category", Prompt.ask("Category number"))
                s.commit()
                console.print(f"[green]✓[/] {Category[o.category].value}")
            elif action in ("n", "note"):
                add_note(s, o, Prompt.ask("Note"))
                s.commit()
            elif action in ("d", "duplicate") and flags:
                fid = int(Prompt.ask("Flag ID", default=str(flags[0].id)))
                act = Prompt.ask("Resolution", choices=list(RESOLUTIONS), default="distinct")
                console.print(resolve_flag(s, ctx(), s.get(DuplicateFlag, fid), act))
                s.commit()
                return "next"
            elif action in ("s", "sources"):
                console.print(detail_panel(o, show_sources=True))
            elif action in ("k", "skip", ""):
                return "next"
            elif action in ("q", "quit"):
                return "quit"
        except (ReviewError, ValueError) as e:
            s.rollback()
            console.print(f"[red]✗[/] {e}")


@app.command()
def review(
    list_only: bool = typer.Option(False, "--list", "-l", help="Only list records needing review."),
    status: Optional[str] = typer.Option(None, "--status", "-s", help="Limit to one status."),
    category: Optional[str] = typer.Option(None, "--category", "-c"),
) -> None:
    """Review records that need attention (interactive)."""
    statuses = _status_arg(status) or REVIEW_STATUSES
    with db().session() as s:
        rows = s.scalars(_query(s, statuses, category)).all()
        order = {st: n for n, st in enumerate(REVIEW_STATUSES)}
        rows = sorted(rows, key=lambda o: (order.get(o.quality_status, 9), CATEGORY_ORDER.index(Category[o.category]), o.id))
        if not rows:
            console.print("[green]Nothing needs review.[/] Approved records are ready for [bold]oma publish[/].")
            return
        console.print(opportunity_table(rows, title=f"{len(rows)} record(s) need review"))
        if list_only or not sys.stdin.isatty():
            console.print("Use [bold]oma review[/] (interactive), [bold]oma show ID[/], [bold]oma approve ID[/].")
            return
        for n, o in enumerate(rows, 1):
            console.rule(f"Record {n} of {len(rows)}")
            if _review_one(s, o) == "quit":
                break


@app.command()
def duplicates(all_flags: bool = typer.Option(False, "--all", help="Include resolved flags.")) -> None:
    """Show suspected duplicates and related opportunities."""
    with db().session() as s:
        q = select(DuplicateFlag).order_by(DuplicateFlag.id)
        if not all_flags:
            q = q.where(DuplicateFlag.status == "open")
        flags = s.scalars(q).all()
        if not flags:
            console.print("[green]No open duplicate flags.[/]")
            return
        t = Table(title="Duplicate flags", header_style="bold", show_lines=True, expand=True)
        for col, kw in (("Flag", {"justify": "right"}), ("Type", {}), ("New record", {"ratio": 3}),
                        ("Matches existing", {"ratio": 3}), ("Score", {"justify": "right"}), ("Why", {"ratio": 3}), ("State", {})):
            t.add_column(col, **kw)
        for f in flags:
            a, b = f.opportunity, f.other
            t.add_row(str(f.id), f.classification.title(), f"#{a.id} {a.title}\n[dim]{a.deadline_text or ''}[/]",
                      f"#{b.id} {b.title}\n[dim]{b.quality_status}[/]", f"{f.score:.0f}", "; ".join(f.reasons),
                      f.resolution or f.status)
        console.print(t)
        console.print("Resolve with: [bold]oma resolve FLAG distinct|merge|update|new-cycle[/]\n"
                      "  distinct = different opportunities · merge = duplicate, consolidate into the existing record\n"
                      "  update = duplicate with a newer deadline/link (applies them) · new-cycle = new application cycle")


@app.command()
def resolve(flag_id: int = typer.Argument(..., metavar="FLAG"), action: str = typer.Argument(..., help="distinct | merge | update | new-cycle")) -> None:
    """Resolve a duplicate flag."""
    with db().session() as s:
        flag = s.get(DuplicateFlag, flag_id)
        if flag is None:
            fail(f"No duplicate flag {flag_id}")
        try:
            msg = resolve_flag(s, ctx(), flag, action.lower())
            s.commit()
        except ReviewError as e:
            fail(str(e))
        console.print(f"[green]✓[/] {msg}")


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------


@app.command()
def search(
    query: list[str] = typer.Argument(...),
    status: Optional[str] = typer.Option(None, "--status", "-s"),
    limit: int = typer.Option(50, "--limit", "-n"),
) -> None:
    """Search all opportunities (title, institution, eligibility, links, notes)."""
    from rapidfuzz import fuzz

    text = " ".join(query).strip()
    like = f"%{text}%"
    with db().session() as s:
        q = select(Opportunity).outerjoin(Institution).where(or_(
            Opportunity.title.ilike(like), Opportunity.who_can_apply.ilike(like), Opportunity.offers.ilike(like),
            Opportunity.description.ilike(like), Opportunity.application_url.ilike(like),
            Opportunity.official_source.ilike(like), Opportunity.notes.ilike(like), Institution.name.ilike(like),
        ))
        sts = _status_arg(status)
        if sts:
            q = q.where(Opportunity.quality_status.in_(sts))
        rows = list(s.scalars(q).all())
        if len(rows) < limit:  # fuzzy title matches for typos / word order
            seen = {r.id for r in rows}
            for o in s.scalars(select(Opportunity)).all():
                if o.id not in seen and fuzz.token_set_ratio(text.lower(), o.title.lower()) >= 75 and (not sts or o.quality_status in sts):
                    rows.append(o)
        rows = rows[:limit]
        if not rows:
            console.print("No matches.")
            return
        console.print(opportunity_table(rows, title=f"Search: {text}"))


@app.command()
def dashboard() -> None:
    """Statistics: records by status and category, imports and publications."""
    with db().session() as s:
        total = s.scalar(select(func.count(Opportunity.id)).where(Opportunity.merged_into_id.is_(None))) or 0
        by_status = dict(s.execute(select(Opportunity.quality_status, func.count()).where(
            Opportunity.merged_into_id.is_(None)).group_by(Opportunity.quality_status)).all())
        approved_cat = dict(s.execute(select(Opportunity.category, func.count()).where(
            Opportunity.quality_status == QualityStatus.APPROVED.value, Opportunity.merged_into_id.is_(None)
        ).group_by(Opportunity.category)).all())
        imports = s.scalar(select(func.count(RawImport.id))) or 0
        repeats = s.scalar(select(func.count(RawImport.id)).where(RawImport.status == "repeat")) or 0
        pending = s.scalar(select(func.count(RawImport.id)).where(RawImport.status == "pending")) or 0
        flags = s.scalar(select(func.count(DuplicateFlag.id)).where(DuplicateFlag.status == "open")) or 0
        pubs = s.scalars(select(Publication).order_by(Publication.week_id.desc()).limit(5)).all()

        st = Table(title=f"Records by status ({total} total)", header_style="bold", title_justify="left")
        st.add_column("Status")
        st.add_column("Count", justify="right")
        for q in QualityStatus:
            st.add_row(status_text(q.value), str(by_status.get(q.value, 0)))
        console.print(st)
        console.print(category_counts_table(approved_cat, "Approved for publication, by category"))
        console.print(f"Imports: {imports} ({repeats} repeated submissions, {pending} pending) · open duplicate flags: {flags}")
        if pubs:
            console.print("Recent publications: " + ", ".join(f"{p.week_id} ({p.total})" for p in pubs))


@app.command()
def publish(
    week: Optional[str] = typer.Option(None, "--week", "-w", help="ISO week, e.g. 2026-W48 (default: this week)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Generate without asking for confirmation."),
    preview: bool = typer.Option(False, "--preview", help="Only show the preview; write nothing."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Replace an existing publication for this week."),
) -> None:
    """Preview, then generate the weekly publication (DOCX, Markdown, CSV tracker, summary)."""
    with db().session() as s:
        try:
            plan = plan_publication(s, ctx(), week)
        except ValueError as e:
            fail(str(e))
        console.print(Panel.fit(f"[bold]{ctx().settings.organisation_name}[/]\n{ctx().settings.publication_title}\n"
                                f"Reporting period: {plan.period_label}   Week: {plan.week_id}", border_style="cyan"))
        console.print(category_counts_table({c.name: n for c, n in plan.counts.items()}, "Opportunity dashboard"))
        if plan.items:
            t = Table(header_style="bold", expand=True)
            t.add_column("#", justify="right")
            t.add_column("Category", ratio=2)
            t.add_column("Title", ratio=4)
            t.add_column("Deadline", ratio=2)
            t.add_column("Gaps", ratio=2)
            for it in plan.items:
                gaps = [k for k in ("why", "link", "source") if not it.fields.get(k) or it.fields[k] == "Not provided"]
                t.add_row(str(it.serial), it.category.value, it.title, it.fields["deadline"],
                          ("[yellow]missing: " + ", ".join(gaps) + "[/]") if gaps else "[green]complete[/]")
            console.print(t)
        for oid, title, reason in plan.excluded:
            console.print(f"[yellow]Not included[/] #{oid} {title}: {reason}")
        if not plan.items:
            fail("There are no approved opportunities to publish. Approve records with 'oma approve ID'.")
        if preview:
            return
        out = publication_dir(ctx(), plan.week_id)
        exists = s.scalar(select(Publication).where(Publication.week_id == plan.week_id)) is not None or (
            out.exists() and any(out.iterdir()))
        if exists and not overwrite:
            if yes or not Confirm.ask(f"[yellow]A publication for {plan.week_id} already exists in {out}. Overwrite it?[/]", default=False):
                fail(f"Publication for {plan.week_id} already exists. Use --overwrite to replace it.")
            overwrite = True
        if not yes and not Confirm.ask(f"Generate the publication with {plan.total} opportunities?", default=True):
            console.print("Cancelled.")
            return
        try:
            files = write_publication(s, ctx(), plan, overwrite=overwrite)
            s.commit()
        except PublicationExistsError as e:
            fail(str(e))
        console.print(f"[green]✓ Publication {plan.week_id} generated:[/]")
        for f in files:
            console.print(f"  {f}")


@app.command()
def history(week: Optional[str] = typer.Argument(None, help="Show the items of one week, e.g. 2026-W48.")) -> None:
    """Show previous weekly publications."""
    with db().session() as s:
        if week:
            pub = s.scalar(select(Publication).where(Publication.week_id == week.upper()))
            if pub is None:
                fail(f"No publication for {week}")
            t = Table(title=f"{pub.week_id} · {pub.period_start} to {pub.period_end} · {pub.total} opportunities", header_style="bold")
            t.add_column("#", justify="right")
            t.add_column("Category")
            t.add_column("Title")
            t.add_column("Record", justify="right")
            for it in pub.items:
                t.add_row(str(it.serial), Category[it.category].value, it.title_snapshot, str(it.opportunity_id))
            console.print(t)
            console.print("Files:\n  " + "\n  ".join(pub.files))
            return
        pubs = s.scalars(select(Publication).order_by(Publication.week_id.desc())).all()
        if not pubs:
            console.print("No publications yet. Generate one with [bold]oma publish[/].")
            return
        t = Table(title="Publication history", header_style="bold")
        for c in ("Week", "Period", "Opportunities", "Generated", "Folder"):
            t.add_column(c)
        for p in pubs:
            t.add_row(p.week_id, f"{p.period_start} – {p.period_end}", str(p.total), p.generated_at.strftime("%Y-%m-%d %H:%M"), p.output_dir)
        console.print(t)


@app.command()
def export(
    fmt: str = typer.Option("csv", "--format", "-f", help="csv, json or md"),
    status: Optional[str] = typer.Option(None, "--status", "-s"),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output file (default: output/exports/...)"),
) -> None:
    """Export stored records (all statuses by default)."""
    fmt = fmt.lower()
    if fmt not in EXPORT_FORMATS:
        fail(f"Format must be one of: {', '.join(EXPORT_FORMATS)}")
    from datetime import datetime

    if out is None:
        d = ctx().output_dir / "exports"
        d.mkdir(parents=True, exist_ok=True)
        out = d / f"oma-records-{datetime.now().strftime('%Y%m%d-%H%M%S')}.{fmt}"
    if out.exists() and not Confirm.ask(f"{out} exists. Overwrite?", default=False):
        fail("Export cancelled")
    with db().session() as s:
        rows = s.scalars(_query(s, _status_arg(status), include_merged=True)).all()
        n = export_records(rows, fmt, out)
    console.print(f"[green]✓[/] Exported {n} record(s) to {out}")


@app.command()
def backup() -> None:
    """Back up the database, configuration and publications to backups/."""
    path = create_backup(ctx())
    console.print(f"[green]✓[/] Backup written to {path}")


@app.command()
def restore(
    file: Optional[Path] = typer.Argument(None, help="Backup zip (omit to list available backups)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Restore without asking."),
) -> None:
    """Restore from a backup (the current state is backed up first)."""
    if file is None:
        backups = list_backups(ctx())
        if not backups:
            console.print("No backups found. Create one with [bold]oma backup[/].")
            return
        for b in backups:
            console.print(f"  {b}")
        console.print("Restore with: [bold]oma restore PATH[/]")
        return
    try:
        manifest = verify_backup(file)
    except BackupError as e:
        fail(str(e))
    console.print(f"Backup created {manifest['created']} with {len(manifest['files'])} file(s); checksums OK.")
    if not yes and not Confirm.ask("Replace the current database with this backup?", default=False):
        console.print("Cancelled.")
        return
    if "db" in _state:
        db().dispose()
        _state.pop("db")
    try:
        _, safety = restore_backup(ctx(), file)
    except BackupError as e:
        fail(str(e))
    console.print(f"[green]✓[/] Restored. The previous state was saved to {safety}")


@app.command("check-links")
def check_links(
    ids: Optional[list[int]] = typer.Argument(None, metavar="[ID...]", help="Records to check (default: approved + ready)."),
    allow_network: bool = typer.Option(False, "--allow-network", help="Allow network access for this run even if disabled in oma.yaml."),
    yes: bool = typer.Option(False, "--yes", "-y"),
) -> None:
    """OPTIONAL: check that application/source links respond. Off by default.

    Only the URL is requested. A working link does not prove an opportunity is genuine.
    """
    from mpc_oma.linkcheck import PoliteChecker

    cfg = ctx().settings.link_check
    if not (cfg.enabled or allow_network):
        fail("Link checking is disabled (no network access). Enable it with 'link_check: enabled: true' in oma.yaml "
             "or run 'oma check-links --allow-network'.")
    with db().session() as s:
        if ids:
            rows = [s.get(Opportunity, i) for i in ids]
            rows = [r for r in rows if r is not None]
        else:
            rows = s.scalars(select(Opportunity).where(Opportunity.quality_status.in_(
                [QualityStatus.APPROVED.value, QualityStatus.READY_FOR_REVIEW.value, QualityStatus.REQUIRES_VERIFICATION.value]),
                Opportunity.merged_into_id.is_(None))).all()
        urls = [(o, f, getattr(o, a)) for o in rows for f, a in (("application", "application_url"), ("source", "official_source")) if getattr(o, a)]
        if not urls:
            console.print("No links to check.")
            return
        console.print(f"This will request {min(len(urls), cfg.max_links_per_run)} URL(s) (only the URL is sent; "
                      f"timeout {cfg.timeout_seconds}s, {cfg.delay_between_requests_seconds}s between requests to the same site).")
        if not yes and not Confirm.ask("Continue?", default=True):
            return
        checker = PoliteChecker(cfg)
        t = Table(title="Link check (reachable ≠ verified genuine)", header_style="bold", expand=True)
        for c in ("ID", "Link", "Result", "Note"):
            t.add_column(c)
        with console.status("Checking links..."):
            for o, field, url in urls:
                res = checker.check(url)
                if res is None:
                    console.print(f"[yellow]Stopped at the limit of {cfg.max_links_per_run} links per run.[/]")
                    break
                s.add(LinkCheck(opportunity_id=o.id, field=field, url=url, reachable=res.reachable,
                                status_code=res.status_code, final_url=res.final_url, note=res.note))
                add_event(s, o, "link_check", f"{field}: {'reachable' if res.reachable else 'NOT reachable'} ({res.note})")
                t.add_row(str(o.id), f"{field}: {url}", "[green]reachable[/]" if res.reachable else "[red]not reachable[/]",
                          f"{res.status_code or ''} {res.note}")
        s.commit()
        console.print(t)
        console.print("[dim]A reachable link only shows that the page responds. It does not confirm the opportunity, "
                      "the organiser or eligibility; verify those on the official website.[/]")


def main() -> None:
    try:
        app()
    except KeyboardInterrupt:
        console.print("\nCancelled.")
        sys.exit(130)


if __name__ == "__main__":
    main()
