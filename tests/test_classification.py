"""Categories, deadlines, eligibility, funding and publication wording."""

from __future__ import annotations

from datetime import date

import pytest

from mpc_oma.categorize import category_from_hint, suggest_category
from mpc_oma.dates import parse_deadline
from mpc_oma.eligibility import assess, assess_funding
from mpc_oma.enums import CATEGORY_ORDER, Category, DeadlineType, Funding, Level, NigeriaEligibility
from mpc_oma.writing import clean_text, strip_ai_mentions, why_worth_exploring


@pytest.mark.parametrize("title,expected", [
    ("Sample Undergraduate Scholarship", Category.SCHOLARSHIPS),
    ("Sample Bursary for Engineering Students", Category.SCHOLARSHIPS),
    ("Sample SIWES Industrial Training Placement", Category.INTERNSHIPS),
    ("Sample Summer Internship", Category.INTERNSHIPS),
    ("Sample National Mathematics Olympiad", Category.COMPETITIONS),
    ("Sample Startup Pitch Competition", Category.COMPETITIONS),
    ("Sample Free Python Course", Category.COURSES),
    ("Sample Data Science Bootcamp", Category.COURSES),
    ("Sample Youth Tech Summit", Category.CONFERENCES),
    ("Sample Career Webinar", Category.CONFERENCES),
    ("Sample Youth Leadership Programme", Category.LEADERSHIP),
    ("Sample Community Volunteer Corps", Category.LEADERSHIP),
])
def test_category_suggestions(title, expected):
    cat, conf, _ = suggest_category(title)
    assert cat == expected
    assert conf > 0


def test_financial_assistance_maps_to_scholarships():
    assert category_from_hint("Financial Assistance") == Category.SCHOLARSHIPS
    cat, _, _ = suggest_category("Sample Student Support", "Financial assistance for 100-level students", hint="Financial assistance")
    assert cat == Category.SCHOLARSHIPS


def test_only_six_categories_and_skill_of_the_week_is_not_one():
    assert len(CATEGORY_ORDER) == 6
    assert category_from_hint("Skill of the Week", strict=True) is None
    assert category_from_hint("3") == Category.COMPETITIONS
    cat, conf, _ = suggest_category("Untitled thing")
    assert cat in CATEGORY_ORDER and conf == 0


@pytest.mark.parametrize("text,dtype,expected", [
    ("30th June 2026", DeadlineType.FIXED, date(2026, 6, 30)),
    ("June 30, 2026", DeadlineType.FIXED, date(2026, 6, 30)),
    ("2026-06-30", DeadlineType.FIXED, date(2026, 6, 30)),
    ("30/06/2026", DeadlineType.FIXED, date(2026, 6, 30)),
    ("05/06/2026", DeadlineType.AMBIGUOUS, date(2026, 6, 5)),
    ("June 2026", DeadlineType.AMBIGUOUS, date(2026, 6, 30)),
    ("30 June", DeadlineType.AMBIGUOUS, None),
    ("Ongoing", DeadlineType.ONGOING, None),
    ("Rolling admissions", DeadlineType.ROLLING, None),
    ("TBA", DeadlineType.UNKNOWN, None),
    ("", DeadlineType.UNKNOWN, None),
    ("Applications open 1 March 2026", DeadlineType.UNKNOWN, None),
])
def test_deadline_parsing(text, dtype, expected):
    info = parse_deadline(text)
    assert info.type == dtype
    assert info.date == expected


@pytest.mark.parametrize("who,expected", [
    ("Open to Nigerian undergraduates", NigeriaEligibility.ELIGIBLE),
    ("Open to students from all African countries", NigeriaEligibility.ELIGIBLE),
    ("Open to applicants from all countries", NigeriaEligibility.ELIGIBLE),
    ("Only open to US citizens and permanent residents", NigeriaEligibility.NOT_ELIGIBLE),
    ("Open to all African countries except Nigeria", NigeriaEligibility.NOT_ELIGIBLE),
    ("International students may apply", NigeriaEligibility.LIKELY),
    ("Students with good grades", NigeriaEligibility.UNKNOWN),
])
def test_nigerian_eligibility(who, expected):
    assert assess(who).nigeria == expected


def test_location_in_nigeria_counts_as_open():
    assert assess("Students", location="Lagos, Nigeria").nigeria == NigeriaEligibility.ELIGIBLE


def test_audience_levels():
    r = assess("SS3 students and secondary school graduates awaiting admission")
    assert set(r.levels) == {Level.SS3.name, Level.AWAITING_ADMISSION.name}
    r = assess("Nigerian undergraduates in any university")
    assert set(r.levels) == {Level.L100.name, Level.L200.name}
    r = assess("Open to 300 level and final year students only")
    assert r.levels == [Level.OTHER.name] and r.upper_level_only
    r = assess("Postgraduate students with 3 years of work experience")
    assert Level.OTHER.name in r.levels and not ({Level.L100.name, Level.L200.name} & set(r.levels))
    r = assess("Young people aged 16-24")
    assert {Level.SS3.name, Level.L200.name} <= set(r.levels)
    assert r.age_min == 16 and r.age_max == 24


def test_disciplines_and_restrictions():
    r = assess("Female students of University of Lagos only studying Computer Science",
               disciplines_text="Computer Science")
    assert "TECHNOLOGY" in r.disciplines
    assert any("Gender-specific" in x for x in r.restrictions)
    assert any("Restricted to students of" in x for x in r.restrictions)


@pytest.mark.parametrize("cost,offers,expected", [
    ("Fully funded", None, Funding.FULLY_FUNDED),
    ("Partial scholarship", None, Funding.PARTIALLY_FUNDED),
    ("Free", None, Funding.FREE),
    ("Registration fee of ₦5,000", None, Funding.PAID),
    (None, "Access to a free online course", Funding.FREE),
    (None, "Mentorship and networking", Funding.UNKNOWN),  # silence is not "free"
    (None, None, Funding.UNKNOWN),
])
def test_funding_never_assumed(cost, offers, expected):
    assert assess_funding(cost, offers)[0] == expected


def test_ai_tool_mentions_removed():
    assert strip_ai_mentions("Great programme (found via ChatGPT). Deadline soon.") == "Great programme. Deadline soon."
    assert "Perplexity" not in strip_ai_mentions("According to Perplexity, it is open to all.")
    assert clean_text("**Amazing** opportunity!!!").lower().startswith("opportunity")


def test_why_worth_exploring_requires_information():
    assert why_worth_exploring(None, None, Category.SCHOLARSHIPS, [], Funding.UNKNOWN) is None
    assert why_worth_exploring("An interesting thing", None, Category.SCHOLARSHIPS, [], Funding.UNKNOWN) is None
    why = why_worth_exploring("A 3-month internship with mentorship", None, Category.INTERNSHIPS,
                              [Level.L200.name], Funding.UNKNOWN)
    assert "hands-on experience" in why and "mentorship" in why


def test_why_wording_matches_category():
    why = why_worth_exploring("Winners receive $2,000", None, Category.COMPETITIONS, [], Funding.UNKNOWN)
    assert "cash prize" in why and "cost of education" not in why
    why = why_worth_exploring("₦300,000 towards tuition", None, Category.SCHOLARSHIPS, [Level.L100.name], Funding.UNKNOWN)
    assert "cost of education" in why
