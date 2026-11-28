"""Duplicate detection and application cycles."""

from __future__ import annotations

from datetime import date

from mpc_oma.config import DuplicateConfig
from mpc_oma.dedupe import Candidate, compare

CFG = DuplicateConfig()


def C(title, inst=None, app=None, src=None, deadline=None):
    return Candidate(title=title, institution=inst, application_url=app, official_source=src, deadline=deadline)


def test_exact_duplicate():
    a = C("Northstar Undergraduate Scholarship 2026", "Northstar Trust", "https://x.example.org/apply?utm_source=chatgpt", deadline=date(2026, 6, 30))
    b = C("1. Northstar Undergraduate Scholarship 2026", None, "https://www.x.example.org/apply/", deadline=date(2026, 6, 30))
    assert compare(b, a, 1, CFG).kind == "exact"


def test_reordered_title_is_likely_not_exact():
    a = C("Google Africa Developer Scholarship", "Google")
    b = C("Google Developer Scholarship Africa", "Google")
    m = compare(b, a, 1, CFG)
    assert m.kind == "likely"


def test_related_programme_is_only_possible():
    a = C("Google Africa Developer Scholarship", "Google")
    b = C("Google Africa Developer Training Programme", "Google")
    m = compare(b, a, 1, CFG)
    assert m is not None and m.kind == "possible"


def test_unrelated_titles_not_matched():
    assert compare(C("Sample Writing Prize"), C("Sample Engineering Internship"), 1, CFG) is None


def test_different_cycles_by_year_are_not_merged():
    old = C("Sample STEM Scholarship 2025", "Sample Trust", "https://s.example.org/apply", deadline=date(2025, 6, 1))
    new = C("Sample STEM Scholarship 2026", "Sample Trust", "https://s.example.org/apply", deadline=date(2026, 6, 1))
    assert compare(new, old, 1, CFG).kind == "new_cycle"
    assert compare(old, new, 2, CFG).kind == "older_cycle"


def test_different_cycles_by_deadline_gap():
    old = C("Sample STEM Scholarship", "Sample Trust", deadline=date(2025, 6, 1))
    new = C("Sample STEM Scholarship", "Sample Trust", deadline=date(2026, 6, 1))
    assert compare(new, old, 1, CFG).kind == "new_cycle"


def test_deadline_extension_flagged_as_likely():
    old = C("Sample STEM Scholarship", "Sample Trust", deadline=date(2026, 3, 15))
    new = C("Sample STEM Scholarship", "Sample Trust", deadline=date(2026, 4, 30))
    m = compare(new, old, 1, CFG)
    assert m.kind == "likely"
    assert any("possible extension" in r for r in m.reasons)


def test_changed_link_is_flagged():
    old = C("Sample STEM Scholarship", "Sample Trust", "https://a.example.org/apply")
    new = C("Sample STEM Scholarship", "Sample Trust", "https://b.example.org/apply")
    m = compare(new, old, 1, CFG)
    assert m.kind == "likely" and any("link differs" in r for r in m.reasons)


def test_different_institutions_block_merge():
    a = C("Women in Tech Scholarship", "Org One")
    b = C("Women in Tech Scholarship", "Completely Different Body")
    m = compare(b, a, 1, CFG)
    assert m is None or m.kind not in ("exact", "likely")
