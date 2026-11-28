"""Word (.docx) publication in the MPC Ummah Opportunity format."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from docx.text.paragraph import Paragraph

from mpc_oma.config import AppContext
from mpc_oma.enums import CATEGORY_ORDER
from mpc_oma.normalize import is_valid_url
from mpc_oma.publish.builder import FIELD_ORDER, LINK_FIELDS, NOT_PROVIDED, PublicationPlan

LINK_COLOR = "0563C1"


def add_hyperlink(paragraph: Paragraph, url: str, text: str, font: str) -> None:
    """Insert a real, clickable external hyperlink."""
    part = paragraph.part
    r_id = part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        fonts.set(qn(attr), font)
    rpr.append(fonts)
    color = OxmlElement("w:color")
    color.set(qn("w:val"), LINK_COLOR)
    rpr.append(color)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    rpr.append(underline)
    run.append(rpr)
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    run.append(t)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _add_field(run_parent: Paragraph, instr: str, size: float = 9) -> None:
    run = run_parent.add_run()
    run.font.size = Pt(size)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = instr
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    txt = OxmlElement("w:t")
    txt.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for el in (begin, instr_el, sep, txt, end):
        run._r.append(el)


def _shade(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def write_docx(plan: PublicationPlan, ctx: AppContext, path: Path) -> Path:
    cfg = ctx.settings.publication
    font = cfg.font
    accent = RGBColor.from_string(cfg.accent_color.upper())
    doc = Document()

    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)  # A4
    for side in ("left_margin", "right_margin"):
        setattr(sec, side, Cm(2.2))
    sec.top_margin, sec.bottom_margin = Cm(2.0), Cm(2.0)

    normal = doc.styles["Normal"]
    normal.font.name = font
    normal.font.size = Pt(11)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), font)
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.15
    for name, size in (("Heading 1", 15), ("Heading 2", 12.5)):
        st = doc.styles[name]
        st.font.name, st.font.size, st.font.bold = font, Pt(size), True
        st.font.color.rgb = accent
        rfonts = st.element.rPr.rFonts
        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rfonts.set(qn(attr), font)
        for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
            if rfonts.get(qn(attr)) is not None:
                del rfonts.attrib[qn(attr)]
        st.paragraph_format.space_before = Pt(18 if name == "Heading 1" else 10)
        st.paragraph_format.space_after = Pt(6)
        st.paragraph_format.keep_with_next = True

    # A. Header
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(ctx.settings.organisation_name)
    r.bold, r.font.size, r.font.color.rgb = True, Pt(22), accent
    p.paragraph_format.space_after = Pt(2)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(ctx.settings.publication_title)
    r.font.size, r.bold = Pt(14), True
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run("Reporting period: ").bold = True
    p.add_run(plan.period_label)
    p.add_run("   |   ")
    p.add_run("Week: ").bold = True
    p.add_run(plan.week_id)
    p.paragraph_format.space_after = Pt(12)

    # B. Dashboard
    doc.add_heading("Opportunity Dashboard", level=1)
    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = table.rows[0].cells
    for cell, text in zip(hdr, ("Category", "Opportunities")):
        cell.text = ""
        run = cell.paragraphs[0].add_run(text)
        run.bold = True
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        _shade(cell, cfg.accent_color.upper())
    counts = plan.counts
    for cat in CATEGORY_ORDER:
        row = table.add_row().cells
        row[0].text = f"{cat.number}. {cat.value}"
        row[1].text = str(counts[cat])
        row[1].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    total = table.add_row().cells
    total[0].text = ""
    total[0].paragraphs[0].add_run("Total approved opportunities").bold = True
    total[1].text = ""
    total[1].paragraphs[0].add_run(str(plan.total)).bold = True
    total[1].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    table.autofit = False
    widths = (Cm(12.5), Cm(4.0))
    for col, w in zip(table.columns, widths):
        col.width = w
    for row in table.rows:
        for cell, w in zip(row.cells, widths):
            cell.width = w

    # C/D. Category sections with continuous numbering
    for cat, items in plan.by_category():
        doc.add_heading(cat.value, level=1)
        for it in items:
            tp = doc.add_paragraph()
            tp.paragraph_format.space_before = Pt(10)
            tp.paragraph_format.keep_with_next = True
            tr = tp.add_run(f"{it.serial}. {it.title}")
            tr.bold, tr.font.size = True, Pt(12)
            for key, label in FIELD_ORDER:
                value = it.fields.get(key) or ""
                if key == "why" and not value:
                    continue
                fp = doc.add_paragraph()
                fp.paragraph_format.space_after = Pt(5)
                fp.paragraph_format.keep_together = True
                if key != "source":
                    fp.paragraph_format.keep_with_next = True
                fp.add_run(f"{label}:").bold = True
                fp.add_run().add_break(WD_BREAK.LINE)
                if key in LINK_FIELDS and value != NOT_PROVIDED and is_valid_url(value):
                    add_hyperlink(fp, value, value, font)
                else:
                    fp.add_run(value)
            spacer = doc.add_paragraph()
            spacer.paragraph_format.space_after = Pt(6)

    # Footer with page numbers
    footer = sec.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fr = footer.add_run(f"{ctx.settings.organisation_name} · {plan.week_id} · Page ")
    fr.font.size = Pt(9)
    _add_field(footer, "PAGE")
    footer.add_run(" of ").font.size = Pt(9)
    _add_field(footer, "NUMPAGES")

    doc.core_properties.title = f"{ctx.settings.organisation_name}: {ctx.settings.publication_title} {plan.week_id}"
    doc.core_properties.author = ctx.settings.organisation_name
    doc.core_properties.created = datetime.now()
    doc.save(str(path))
    return path
