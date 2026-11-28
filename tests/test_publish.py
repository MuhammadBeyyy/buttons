"""Weekly publication: selection, serial numbering, DOCX/Markdown/CSV output."""

from __future__ import annotations

import csv
import zipfile

import pytest
from docx import Document
from sqlalchemy import select

from mpc_oma.db import Opportunity, Publication
from mpc_oma.enums import QualityStatus
from mpc_oma.pipeline import import_paths, process_pending
from mpc_oma.publish import PublicationExistsError, plan_publication, write_publication
from mpc_oma.review import approve, edit_field, set_republish

APPROVE_TITLES = [
    "Northstar Undergraduate Scholarship 2026",
    "Global Futures Scholarship for African Students",
    "Brightpath Tech Internship Programme",
    "Young Innovators Science Challenge",
    "West Africa Youth Tech Conference",
    "Harbour Youth Leadership Fellowship",
]


@pytest.fixture
def loaded(ctx, db, fixtures):
    import_paths(ctx, db, [fixtures])
    process_pending(ctx, db)
    with db.session() as s:
        for t in APPROVE_TITLES:
            o = s.scalar(select(Opportunity).where(Opportunity.title == t, Opportunity.merged_into_id.is_(None)))
            approve(s, ctx, o, force=True)
        s.commit()
    return db


def test_only_approved_and_continuous_serials(ctx, loaded):
    with loaded.session() as s:
        plan = plan_publication(s, ctx, "2026-W03")
        assert [i.serial for i in plan.items] == list(range(1, 7))
        cats = [i.category.number for i in plan.items]
        assert cats == sorted(cats)  # category order 1..6, numbering never restarts
        assert {i.title for i in plan.items} == set(APPROVE_TITLES)
        assert plan.counts[next(iter(plan.counts))] == 2  # two scholarships
        assert plan.period_label == "12–18 January 2026"
        approved_ids = {o.id for o in s.scalars(select(Opportunity).where(
            Opportunity.quality_status == QualityStatus.APPROVED.value))}
        assert {i.opportunity_id for i in plan.items} <= approved_ids


def test_docx_generation_with_hyperlinks(ctx, loaded):
    with loaded.session() as s:
        plan = plan_publication(s, ctx, "2026-W03")
        files = write_publication(s, ctx, plan)
        s.commit()
    out = ctx.output_dir / "2026-W03"
    assert {f.name for f in files} == {
        "MPC_Ummah_Opportunity_2026-W03.docx", "MPC_Ummah_Opportunity_2026-W03.md",
        "Opportunity_Tracker_2026-W03.csv", "Publication_Summary_2026-W03.md",
    }
    docx_path = out / "MPC_Ummah_Opportunity_2026-W03.docx"
    doc = Document(str(docx_path))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "MPC Ummah Opportunity" in text and "Weekly Opportunities Report" in text
    assert "Reporting period:" in text and "2026-W03" in text
    for label in ("Who Can Apply:", "What It Offers:", "Cost/Funding:", "Deadline:",
                  "Why It Is Worth Exploring:", "Application Link:", "Official Source:"):
        assert label in text
    # field order inside the first opportunity
    first = text.split("1. ")[1]
    order = [first.index(l) for l in ("Who Can Apply:", "What It Offers:", "Cost/Funding:", "Deadline:",
                                       "Application Link:", "Official Source:")]
    assert order == sorted(order)
    assert "6. Harbour Youth Leadership Fellowship" in text
    # labels are bold
    label_runs = [r for p in doc.paragraphs for r in p.runs if r.text == "Who Can Apply:"]
    assert label_runs and all(r.bold for r in label_runs)
    # dashboard table with all six categories + total
    rows = [[c.text for c in r.cells] for r in doc.tables[0].rows]
    assert rows[-1] == ["Total approved opportunities", "6"]
    assert len(rows) == 8
    # clickable hyperlinks with external relationships
    with zipfile.ZipFile(docx_path) as z:
        xml = z.read("word/document.xml").decode()
        rels = z.read("word/_rels/document.xml.rels").decode()
        footer = "".join(z.read(n).decode() for n in z.namelist() if n.startswith("word/footer"))
    assert xml.count("<w:hyperlink") >= 9
    assert 'TargetMode="External"' in rels and "https://northstar-trust.example.org/apply" in rels
    assert "PAGE" in footer and "NUMPAGES" in footer
    # never mention research tools
    assert "chatgpt" not in xml.lower() and "chatgpt" not in rels.lower()


def test_markdown_and_csv(ctx, loaded):
    with loaded.session() as s:
        write_publication(s, ctx, plan_publication(s, ctx, "2026-W03"))
        s.commit()
    out = ctx.output_dir / "2026-W03"
    md = (out / "MPC_Ummah_Opportunity_2026-W03.md").read_text()
    assert "### 1. " in md and "### 6. " in md and "**Who Can Apply:**" in md
    with (out / "Opportunity_Tracker_2026-W03.csv").open(encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["Serial"] for r in rows] == [str(i) for i in range(1, 7)]
    assert rows[0]["Category"] == "Scholarships"


def test_overwrite_protection_and_history(ctx, loaded):
    with loaded.session() as s:
        write_publication(s, ctx, plan_publication(s, ctx, "2026-W03"))
        s.commit()
        with pytest.raises(PublicationExistsError):
            write_publication(s, ctx, plan_publication(s, ctx, "2026-W03"))
        write_publication(s, ctx, plan_publication(s, ctx, "2026-W03"), overwrite=True)
        s.commit()
        assert len(s.scalars(select(Publication)).all()) == 1


def test_published_items_not_repeated_next_week_unless_reason(ctx, loaded, db):
    with loaded.session() as s:
        write_publication(s, ctx, plan_publication(s, ctx, "2026-W03"))
        s.commit()
        nxt = plan_publication(s, ctx, "2026-W04")
        assert nxt.total == 0 and len(nxt.excluded) == 6
        o = s.scalar(select(Opportunity).where(Opportunity.title == "Harbour Youth Leadership Fellowship"))
        set_republish(s, o, "Deadline extended")
        s.commit()
        nxt = plan_publication(s, ctx, "2026-W04")
        assert [i.serial for i in nxt.items] == [1]  # numbering restarts each week
        write_publication(s, ctx, nxt)
        s.commit()
        assert o.republish_reason is None


def test_expired_approved_records_excluded(ctx, loaded, db):
    with loaded.session() as s:
        o = s.scalar(select(Opportunity).where(Opportunity.title == "Brightpath Tech Internship Programme"))
        edit_field(s, ctx, o, "deadline", "2 January 2026")
        s.commit()
        plan = plan_publication(s, ctx, "2026-W03")
        assert o.id not in {i.opportunity_id for i in plan.items}
        assert any(e[0] == o.id for e in plan.excluded)


def test_nothing_to_publish(ctx, db):
    with db.session() as s:
        plan = plan_publication(s, ctx, "2026-W03")
        with pytest.raises(ValueError):
            write_publication(s, ctx, plan)
