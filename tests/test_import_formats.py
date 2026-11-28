"""Importing every supported format and handling unsafe / malformed input."""

from __future__ import annotations

import pytest

from mpc_oma.extraction import extract
from mpc_oma.parsers import ImportFileError, iter_importable, load_file

from helpers import make_docx, make_pdf
from conftest import write

MAX = 20 * 1024 * 1024


def _titles(path):
    src = load_file(path, MAX)
    ops, _ = extract(src.content, src.source_type)
    return src, ops, [o.title for o in ops]


def test_txt_import(fixtures):
    src, ops, titles = _titles(fixtures / "grok_paragraphs.txt")
    assert src.source_type == "text"
    assert "Atlas Global Writing Prize" in titles
    assert "Redwood Graduate Fellowship" in titles
    assert len(ops) == 3


def test_markdown_import(fixtures):
    src, ops, titles = _titles(fixtures / "chatgpt_research.md")
    assert src.source_type == "markdown"
    assert titles == [
        "Northstar Undergraduate Scholarship 2026",
        "Global Futures Scholarship for African Students",
        "Brightpath Tech Internship Programme",
        "Young Innovators Science Challenge",
        "Harbour Youth Leadership Fellowship",
    ]
    first = ops[0]
    assert first.institution == "Northstar Education Trust"
    assert first.deadline_text == "30th June 2026"
    assert first.category_hint == "Scholarships"


def test_markdown_tables(fixtures):
    _, ops, titles = _titles(fixtures / "perplexity_table.md")
    assert titles == ["Data Analysis Foundations", "Introduction to Accounting", "Lagos Student Career Summit 2026"]
    assert ops[0].application_url == "https://openskills.example.org/data"
    assert ops[0].cost_text == "Free"


def test_csv_import(fixtures):
    src, ops, titles = _titles(fixtures / "opportunities.csv")
    assert src.source_type == "csv"
    assert "Kestrel STEM Bursary" in titles
    kestrel = next(o for o in ops if o.title == "Kestrel STEM Bursary")
    assert kestrel.institution == "Kestrel Foundation"
    assert kestrel.official_source == "https://kestrel.example.org"
    assert kestrel.category_hint == "Scholarship"


def test_json_import(fixtures):
    src, ops, titles = _titles(fixtures / "deepseek.json")
    assert src.source_type == "json"
    conf = next(o for o in ops if o.title == "West Africa Youth Tech Conference")
    assert conf.application_url == "https://saheltech.example.org/conference/register"
    assert conf.category_hint == "Conferences, Events and Networking"
    assert len(ops) == 2


def test_invalid_json_falls_back_to_text(tmp_path):
    p = write(tmp_path, "bad.json", "Here you go:\n1. **Sample Coding Bootcamp**\nDeadline: 1 May 2026\n")
    _, ops, titles = _titles(p)
    assert titles == ["Sample Coding Bootcamp"]


def test_docx_import(tmp_path):
    p = make_docx(tmp_path / "research.docx")
    src, ops, titles = _titles(p)
    assert src.source_type == "docx"
    assert titles == ["Crescent Merit Scholarship", "Intro to Statistics"]
    assert ops[0].application_url == "https://crescent-fund.example.org/apply"  # hyperlink preserved
    assert ops[1].application_url == "https://openskills.example.org/stats"  # table parsed


def test_pdf_import(tmp_path):
    p = make_pdf(tmp_path / "research.pdf", [
        "Title: Horizon STEM Camp", "Organizer: Horizon Learning", "Who Can Apply: SS3 students in Nigeria",
        "Deadline: 12 June 2026", "Apply: https://horizon.example.org/camp",
    ])
    src, ops, titles = _titles(p)
    assert src.source_type == "pdf"
    assert titles == ["Horizon STEM Camp"]
    assert ops[0].application_url == "https://horizon.example.org/camp"


def test_unsupported_and_empty_files_rejected(tmp_path):
    with pytest.raises(ImportFileError):
        load_file(write(tmp_path, "x.exe", "MZ"), MAX)
    with pytest.raises(ImportFileError):
        load_file(write(tmp_path, "empty.txt", ""), MAX)
    big = write(tmp_path, "big.txt", "a" * 2000)
    with pytest.raises(ImportFileError):
        load_file(big, 1000)


def test_malformed_docx_is_rejected_safely(tmp_path):
    p = tmp_path / "broken.docx"
    p.write_bytes(b"this is not a zip file")
    with pytest.raises(ImportFileError):
        load_file(p, MAX)


def test_symlinks_and_hidden_files_skipped(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    (tmp_path / ".hidden.txt").write_text("x")
    (tmp_path / "~$temp.docx").write_text("x")
    (tmp_path / "link.txt").symlink_to(tmp_path / "a.txt")
    found = [p.name for p in iter_importable(tmp_path)]
    assert found == ["a.txt"]
    with pytest.raises(ImportFileError):
        load_file(tmp_path / "link.txt", MAX)
