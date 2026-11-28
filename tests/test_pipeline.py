"""Import -> process pipeline, validation statuses and database persistence."""

from __future__ import annotations

from sqlalchemy import select

from mpc_oma.db import Database, DuplicateFlag, Opportunity, RawImport, SourceRecord
from mpc_oma.enums import NigeriaEligibility, QualityStatus
from mpc_oma.pipeline import import_paths, import_text, process_pending

from conftest import write


def _by_title(s, title):
    return s.scalar(select(Opportunity).where(Opportunity.title == title, Opportunity.merged_into_id.is_(None)))


def test_full_fixture_import(ctx, db, fixtures):
    rep = import_paths(ctx, db, [fixtures])
    assert len(rep.imported) == 5 and not rep.errors
    pr = process_pending(ctx, db)
    assert pr.extracted == 18
    assert pr.exact_duplicates == 2          # Northstar (Grok) and Brightpath (CSV) consolidated
    assert pr.likely_duplicates == 1         # Global Futures with a moved deadline
    assert pr.extended_deadlines == 1
    assert pr.earlier_cycles == 1            # Brightpath 2025 linked as history
    with db.session() as s:
        assert _by_title(s, "Kestrel STEM Bursary").quality_status == QualityStatus.EXPIRED.value
        assert _by_title(s, "Redwood Graduate Fellowship").quality_status == QualityStatus.NOT_ELIGIBLE.value
        assert _by_title(s, "Unnamed Webinar").quality_status == QualityStatus.INCOMPLETE.value
        assert _by_title(s, "Harbour Youth Leadership Fellowship").quality_status == QualityStatus.READY_FOR_REVIEW.value
        ns = _by_title(s, "Northstar Undergraduate Scholarship 2026")
        assert len(ns.sources) == 2                       # both research sources kept
        assert "utm_source" not in ns.application_url     # tracking (and AI tool name) removed
        bp = _by_title(s, "Brightpath Tech Internship Programme")
        assert bp.previous_cycle_id == _by_title(s, "Brightpath Tech Internship Programme 2025").id


def test_repeated_submission_not_reprocessed(ctx, db, tmp_path):
    p = write(tmp_path, "r.txt", "### Sample Debate Contest\nDeadline: 2 May 2026\n")
    import_paths(ctx, db, [p])
    process_pending(ctx, db)
    rep = import_paths(ctx, db, [p])
    assert rep.repeats and not rep.imported
    with db.session() as s:
        assert s.scalar(select(RawImport).where(RawImport.status == "repeat")) is not None
        assert len(s.scalars(select(Opportunity)).all()) == 1


def test_incoming_folder_files_are_archived(ctx, db):
    f = ctx.incoming_dir / "new.md"
    f.write_text("### Sample Robotics Camp\nDeadline: 3 May 2026\n", encoding="utf-8")
    rep = import_paths(ctx, db, [ctx.incoming_dir])
    assert rep.imported
    assert not f.exists()  # moved out of incoming
    assert list((ctx.archive_dir / "originals").rglob("*new.md"))


def test_missing_information_and_expired(ctx, db):
    import_text(ctx, db, """### Sample Old Scholarship
Who can apply: Nigerian 100-level students
What it offers: Tuition support
Deadline: 1 December 2025
Apply: https://old.example.org/apply

### Sample Vague Opportunity
Some information without details about a programme.
""")
    process_pending(ctx, db)
    with db.session() as s:
        old = _by_title(s, "Sample Old Scholarship")
        assert old.quality_status == QualityStatus.EXPIRED.value
        assert old.opportunity_status == "CLOSED"
        vague = _by_title(s, "Sample Vague Opportunity")
        assert vague.quality_status == QualityStatus.INCOMPLETE.value
        assert {"Deadline", "Application link", "Who can apply"} <= set(vague.missing_fields)


def test_international_eligibility_flags(ctx, db):
    import_text(ctx, db, """### Sample Global Prize
Who can apply: International students aged 16-20
What it offers: A cash prize
Deadline: 1 June 2026
Apply: https://prize.example.org/apply
""")
    process_pending(ctx, db)
    with db.session() as s:
        o = _by_title(s, "Sample Global Prize")
        assert o.nigeria_eligibility == NigeriaEligibility.LIKELY.name
        assert o.quality_status == QualityStatus.REQUIRES_VERIFICATION.value


def test_database_persists_between_sessions(ctx, fixtures):
    d1 = Database(ctx.db_path)
    import_paths(ctx, d1, [fixtures / "chatgpt_research.md"])
    process_pending(ctx, d1)
    d1.dispose()
    d2 = Database(ctx.db_path)
    with d2.session() as s:
        assert len(s.scalars(select(Opportunity)).all()) == 5
        assert len(s.scalars(select(SourceRecord)).all()) == 5
    # next week's research is compared against history
    import_paths(ctx, d2, [fixtures / "grok_paragraphs.txt"])
    pr = process_pending(ctx, d2)
    assert pr.exact_duplicates == 1
    d2.dispose()


def test_ai_tool_names_never_reach_records(ctx, db):
    import_text(ctx, db, """### Sample Coding Course
What it offers: Free training in Python (found via ChatGPT).
Who can apply: Open to all Nigerian youths. According to Perplexity, no fee is required.
Deadline: Ongoing
Link: https://code.example.org/?utm_source=chatgpt.com
Source: Claude
""", origin="Claude")
    process_pending(ctx, db)
    with db.session() as s:
        o = _by_title(s, "Sample Coding Course")
        blob = " ".join(str(getattr(o, f) or "") for f in (
            "offers", "who_can_apply", "application_url", "official_source", "notes", "why_worth_exploring", "description"))
        for tool in ("ChatGPT", "chatgpt", "Perplexity", "Claude"):
            assert tool not in blob


def test_malformed_content_does_not_crash(ctx, db, tmp_path):
    p = write(tmp_path, "weird.json", '{"opportunities": [1, 2, null, {"x": {"y": [}}]}')
    import_paths(ctx, db, [p])
    pr = process_pending(ctx, db)
    assert pr.imports_processed + len(pr.failures) == 1
