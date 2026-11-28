"""End-to-end CLI workflow: import -> process -> review -> approve -> publish."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from mpc_oma import cli

runner = CliRunner()


@pytest.fixture(autouse=True)
def fresh_state(home):
    cli._state.clear()
    yield
    if "db" in cli._state:
        cli._state["db"].dispose()
    cli._state.clear()


def run(*args, input=None):
    result = runner.invoke(cli.app, list(args), input=input, env={"COLUMNS": "200"})
    return result


def test_help_lists_commands():
    r = run("help")
    assert r.exit_code == 0
    for c in ("oma import", "oma paste", "oma review", "oma publish", "oma backup", "oma check-links"):
        assert c in r.output


def test_full_workflow(fixtures, home):
    r = run("import", str(fixtures))
    assert r.exit_code == 0, r.output
    assert "Processing summary" in r.output
    r = run("review", "--list")
    assert r.exit_code == 0 and "need review" in r.output
    r = run("duplicates")
    assert "Global Futures" in r.output
    r = run("resolve", "1", "update")
    assert r.exit_code == 0, r.output
    r = run("approve", "1", "4", "5")
    assert r.exit_code == 0, r.output
    r = run("approve", "11")  # expired Kestrel bursary is blocked without --force
    assert r.exit_code == 1 and "--force" in r.output
    r = run("reject", "9", "--reason", "Only open to US citizens")
    assert r.exit_code == 0
    r = run("edit", "4", "--set", "category=3", "--set", "source=https://lumen-science.example.org")
    assert r.exit_code == 0, r.output
    r = run("show", "4", "--sources")
    assert "Original source material" in r.output
    r = run("search", "northstar")
    assert "Northstar" in r.output
    r = run("dashboard")
    assert "APPROVED FOR PUBLICATION" in r.output
    r = run("publish", "--week", "2026-W03", "--preview")
    assert r.exit_code == 0 and "Opportunity dashboard" in r.output
    assert not (home / "output" / "2026-W03").exists()
    r = run("publish", "--week", "2026-W03", "--yes")
    assert r.exit_code == 0, r.output
    assert (home / "output" / "2026-W03" / "MPC_Ummah_Opportunity_2026-W03.docx").exists()
    r = run("publish", "--week", "2026-W03", "--yes")  # never overwrite silently
    assert r.exit_code == 1 and "already exists" in r.output
    r = run("history")
    assert "2026-W03" in r.output
    r = run("history", "2026-W03")
    assert "Northstar" in r.output
    r = run("export", "--format", "json", "--out", str(home / "export.json"))
    assert r.exit_code == 0 and (home / "export.json").exists()
    r = run("backup")
    assert r.exit_code == 0 and "Backup written" in r.output


def test_paste_command(home):
    text = "### Sample Pasted Webinar\nWho can apply: Nigerian students\nDeadline: 3 May 2026\nEND\n"
    r = run("paste", input=text)
    assert r.exit_code == 0, r.output
    r = run("list")
    assert "Sample Pasted Webinar" in r.output


def test_link_check_disabled_by_default(home):
    r = run("check-links")
    assert r.exit_code == 1 and "disabled" in r.output
