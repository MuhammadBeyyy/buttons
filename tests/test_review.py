"""Approval, rejection, editing, cycles and duplicate resolution."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from mpc_oma.db import DuplicateFlag, Opportunity
from mpc_oma.enums import Category, QualityStatus
from mpc_oma.pipeline import import_text, process_pending
from mpc_oma.review import ReviewError, approve, edit_field, mark_new_cycle, reject, resolve_flag

GOOD = """### Sample Engineering Scholarship
Organizer: Sample Engineering Trust
Who can apply: Nigerian 100-level engineering students
What it offers: Tuition support and mentorship
Cost: Fully funded
Deadline: 30 June 2026
Apply: https://eng.example.org/apply
Official source: https://eng.example.org
"""


def _load(ctx, db, text):
    import_text(ctx, db, text, force=True)
    return process_pending(ctx, db)


def test_approve_and_reject(ctx, db):
    _load(ctx, db, GOOD)
    with db.session() as s:
        o = s.scalar(select(Opportunity))
        assert o.quality_status == QualityStatus.READY_FOR_REVIEW.value
        approve(s, ctx, o)
        s.commit()
        assert o.quality_status == QualityStatus.APPROVED.value and o.approved_at
        with pytest.raises(ReviewError):
            reject(s, o, "   ")
        reject(s, o, "Organiser could not be verified")
        s.commit()
        assert o.quality_status == QualityStatus.REJECTED.value
        assert o.rejection_reason == "Organiser could not be verified"
    with db.session() as s:  # kept in database, not discarded
        assert s.scalar(select(Opportunity)).quality_status == QualityStatus.REJECTED.value


def test_expired_requires_force(ctx, db):
    _load(ctx, db, GOOD.replace("30 June 2026", "1 January 2026"))
    with db.session() as s:
        o = s.scalar(select(Opportunity))
        assert o.quality_status == QualityStatus.EXPIRED.value
        with pytest.raises(ReviewError):
            approve(s, ctx, o)
        approve(s, ctx, o, force=True)
        assert o.quality_status == QualityStatus.APPROVED.value


def test_edit_fields_revalidate(ctx, db):
    _load(ctx, db, GOOD.replace("30 June 2026", "1 January 2026"))
    with db.session() as s:
        o = s.scalar(select(Opportunity))
        edit_field(s, ctx, o, "deadline", "15 July 2026")
        assert o.quality_status == QualityStatus.READY_FOR_REVIEW.value
        edit_field(s, ctx, o, "category", "6")
        assert o.category == Category.LEADERSHIP.name and o.category_overridden
        edit_field(s, ctx, o, "deadline", "20 July 2026")  # category override survives re-analysis
        assert o.category == Category.LEADERSHIP.name
        edit_field(s, ctx, o, "link", "https://eng.example.org/new-apply")
        assert o.application_url == "https://eng.example.org/new-apply"
        with pytest.raises(ReviewError):
            edit_field(s, ctx, o, "link", "not a url")
        edit_field(s, ctx, o, "nigeria", "no")
        assert o.quality_status == QualityStatus.NOT_ELIGIBLE.value
        edit_field(s, ctx, o, "levels", "ss3, 100l")
        assert o.eligible_levels == ["SS3", "L100"]
        with pytest.raises(ReviewError):
            edit_field(s, ctx, o, "category", "Skill of the Week")


def test_new_cycle_marking(ctx, db):
    _load(ctx, db, GOOD)
    _load(ctx, db, GOOD.replace("Sample Engineering Scholarship", "Sample Engineering Scholarship Cohort Two")
          .replace("eng.example.org", "eng2.example.org"))
    with db.session() as s:
        a, b = s.scalars(select(Opportunity).order_by(Opportunity.id)).all()
        mark_new_cycle(s, ctx, b, a.id, "2026")
        assert b.previous_cycle_id == a.id and b.cycle_label == "2026"
        assert b.republish_reason == "New application cycle"


def test_resolve_update_merges_and_applies_new_deadline(ctx, db):
    _load(ctx, db, GOOD)
    _load(ctx, db, GOOD.replace("30 June 2026", "31 July 2026"))
    with db.session() as s:
        flag = s.scalar(select(DuplicateFlag))
        assert flag.classification == "LIKELY"
        resolve_flag(s, ctx, flag, "update")
        s.commit()
        keep = s.get(Opportunity, flag.other_id)
        gone = s.get(Opportunity, flag.opportunity_id)
        assert keep.deadline.isoformat() == "2026-07-31"
        assert gone.merged_into_id == keep.id and gone.quality_status == QualityStatus.REJECTED.value
        assert keep.quality_status == QualityStatus.READY_FOR_REVIEW.value
        assert len(keep.sources) == 2


def test_resolve_distinct_keeps_both(ctx, db):
    _load(ctx, db, GOOD)
    _load(ctx, db, GOOD.replace("30 June 2026", "31 July 2026"))
    with db.session() as s:
        flag = s.scalar(select(DuplicateFlag))
        resolve_flag(s, ctx, flag, "distinct")
        s.commit()
        assert all(o.quality_status == QualityStatus.READY_FOR_REVIEW.value for o in s.scalars(select(Opportunity)))
        with pytest.raises(ReviewError):
            resolve_flag(s, ctx, flag, "merge")
