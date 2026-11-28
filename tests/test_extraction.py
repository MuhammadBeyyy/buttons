"""Opportunity extraction from unstructured research text."""

from __future__ import annotations

from mpc_oma.extraction import parse_text


def test_multiple_opportunities_in_one_input():
    text = """
1. **Sample Science Olympiad** – Deadline: 3 March 2026 – https://olympiad.example.org
2. **Sample Leadership Camp**
Who can apply: SS3 students
Deadline: 9 April 2026
3) Sample Startup Grant
Offers: ₦500,000 seed grant
"""
    ops, _ = parse_text(text)
    assert [o.title for o in ops] == ["Sample Science Olympiad", "Sample Leadership Camp", "Sample Startup Grant"]
    assert ops[0].deadline_text == "3 March 2026"
    assert ops[0].unlabelled_urls == ["https://olympiad.example.org"]
    assert ops[1].who_can_apply == "SS3 students"
    assert ops[2].offers == "₦500,000 seed grant"


def test_publication_format_label_then_value_lines():
    text = """1. Sample Writing Prize

Who Can Apply:
Secondary school students in Nigeria.

What It Offers:
A cash prize and a certificate.

Deadline:
30 June 2026

Application Link:
https://prize.example.org/apply
"""
    ops, _ = parse_text(text)
    assert len(ops) == 1
    o = ops[0]
    assert o.title == "Sample Writing Prize"
    assert o.who_can_apply == "Secondary school students in Nigeria."
    assert o.offers == "A cash prize and a certificate."
    assert o.deadline_text == "30 June 2026"
    assert o.application_url == "https://prize.example.org/apply"


def test_missing_fields_are_left_empty_not_invented():
    ops, _ = parse_text("## Sample Mentorship Programme\nA programme for students.\n")
    assert len(ops) == 1
    o = ops[0]
    assert o.title == "Sample Mentorship Programme"
    assert o.deadline_text is None
    assert o.application_url is None
    assert o.official_source is None
    assert o.institution is None
    assert o.cost_text is None


def test_paragraph_research_with_title_inference():
    text = ("The Sample Youth Innovation Challenge is organised by Sample Labs Nigeria and is open to 200-level "
            "students. Apply by 14 August 2026 at https://labs.example.org/challenge")
    ops, _ = parse_text(text)
    assert len(ops) == 1
    o = ops[0]
    assert o.title == "Sample Youth Innovation Challenge"
    assert o.institution == "Sample Labs Nigeria"
    assert o.deadline_text.startswith("14 August 2026")
    assert o.unlabelled_urls == ["https://labs.example.org/challenge"]


def test_introductions_and_summaries_are_skipped():
    text = """Here are some opportunities for you!

## Summary
These are great options.

1. **Sample Data Fellowship**
Deadline: 1 May 2026
"""
    ops, skipped = parse_text(text)
    assert [o.title for o in ops] == ["Sample Data Fellowship"]
    assert skipped >= 1


def test_numbered_requirements_do_not_become_titles():
    text = """### Sample Engineering Scholarship
Requirements:
1. Must be a Nigerian citizen
2. Must be in 100 level
Deadline: 2 July 2026
"""
    ops, _ = parse_text(text)
    assert len(ops) == 1
    assert "Must be a Nigerian citizen" in ops[0].who_can_apply
    assert "100 level" in ops[0].who_can_apply


def test_markdown_link_labels_become_fields():
    ops, _ = parse_text("### Sample Hackathon\n- [Apply here](https://hack.example.org/apply)\n"
                        "- [Official website](https://hack.example.org)\n")
    assert ops[0].application_url == "https://hack.example.org/apply"
    assert ops[0].official_source == "https://hack.example.org"


def test_category_heading_hint_applies_to_following_items():
    ops, _ = parse_text("## Internships\n### Sample Bank Placement\nDeadline: 1 June 2026\n")
    assert ops[0].category_hint == "Internships"


def test_original_text_preserved():
    ops, _ = parse_text("### Sample Debate Contest\nDeadline: 2 May 2026\n")
    assert "Sample Debate Contest" in ops[0].raw_text
    assert "Deadline: 2 May 2026" in ops[0].raw_text
