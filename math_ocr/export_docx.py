from __future__ import annotations

import re
from pathlib import Path

import math2docx
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image

from math_ocr.models import ExamJob, Option, Question

MATH_SPLIT_RE = re.compile(r"(\$\$.*?\$\$|\$.*?\$|\\\(.*?\\\)|\\\[.*?\\\])", re.S)


def _set_run_font(run, name: str = "Times New Roman", size: int = 13, bold: bool = False) -> None:
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)


def _set_paragraph_left(paragraph, space_after: float = 4, space_before: float = 0) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    fmt = paragraph.paragraph_format
    fmt.space_after = Pt(space_after)
    fmt.space_before = Pt(space_before)
    fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
    fmt.left_indent = Cm(0)
    fmt.right_indent = Cm(0)


def _disable_table_borders(table) -> None:
    tbl = table._tbl
    tbl_pr = tbl.tblPr if tbl.tblPr is not None else OxmlElement("w:tblPr")
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "nil")
        borders.append(element)
    tbl_pr.append(borders)


def _add_mixed_runs(paragraph, text: str, *, bold: bool = False, size: int = 13) -> list[str]:
    failures: list[str] = []
    if not text:
        return failures
    parts = MATH_SPLIT_RE.split(text)
    for part in parts:
        if not part:
            continue
        latex = None
        if part.startswith("$$") and part.endswith("$$"):
            latex = part[2:-2].strip()
        elif part.startswith("$") and part.endswith("$"):
            latex = part[1:-1].strip()
        elif part.startswith("\\(") and part.endswith("\\)"):
            latex = part[2:-2].strip()
        elif part.startswith("\\[") and part.endswith("\\]"):
            latex = part[2:-2].strip()
        if latex is None:
            run = paragraph.add_run(part)
            _set_run_font(run, size=size, bold=bold)
            continue
        try:
            math2docx.add_math(paragraph, latex)
        except Exception:
            failures.append(latex)
            run = paragraph.add_run(latex)
            _set_run_font(run, size=size, bold=bold)
            run.italic = True
    return failures


def _fit_image_width(path: str, max_cm: float = 15.2) -> Cm:
    try:
        with Image.open(path) as img:
            width_px, height_px = img.size
        # Assume ~96 dpi display; keep readable but within page.
        width_cm = min(max_cm, max(4.0, width_px / 96.0 * 2.54))
        if height_px > width_px * 1.4:
            width_cm = min(width_cm, 11.0)
        return Cm(width_cm)
    except Exception:
        return Cm(12)


def _add_figure(doc: Document, image_path: str, caption: str = "") -> None:
    if not image_path or not Path(image_path).exists():
        return
    paragraph = doc.add_paragraph()
    _set_paragraph_left(paragraph, space_after=6, space_before=4)
    run = paragraph.add_run()
    run.add_picture(image_path, width=_fit_image_width(image_path))
    if caption:
        cap = doc.add_paragraph()
        _set_paragraph_left(cap, space_after=6)
        run = cap.add_run(caption)
        _set_run_font(run, size=11)
        run.italic = True


def _add_options(doc: Document, options: list[Option], layout: int) -> list[str]:
    failures: list[str] = []
    if not options:
        return failures
    layout = layout if layout in {1, 2, 4} else 1
    if layout == 1:
        for option in options:
            paragraph = doc.add_paragraph()
            _set_paragraph_left(paragraph, space_after=2)
            label = paragraph.add_run(f"{option.label}. ")
            _set_run_font(label, bold=True)
            failures.extend(_add_mixed_runs(paragraph, option.text))
        return failures

    cols = layout
    rows = (len(options) + cols - 1) // cols
    table = doc.add_table(rows=rows, cols=cols)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    table.autofit = True
    _disable_table_borders(table)
    for idx, option in enumerate(options):
        cell = table.cell(idx // cols, idx % cols)
        cell.text = ""
        paragraph = cell.paragraphs[0]
        _set_paragraph_left(paragraph, space_after=2)
        label = paragraph.add_run(f"{option.label}. ")
        _set_run_font(label, bold=True)
        failures.extend(_add_mixed_runs(paragraph, option.text))
    spacer = doc.add_paragraph()
    _set_paragraph_left(spacer, space_after=4)
    return failures


def _add_question(doc: Document, question: Question) -> list[str]:
    failures: list[str] = []
    if question.section:
        section = doc.add_paragraph()
        _set_paragraph_left(section, space_after=6, space_before=8)
        run = section.add_run(question.section)
        _set_run_font(run, size=13, bold=True)
        question.section = ""  # only print once; caller should pass unique sections

    paragraph = doc.add_paragraph()
    _set_paragraph_left(paragraph, space_after=4, space_before=8)
    head = paragraph.add_run(f"Câu {question.number}. ")
    _set_run_font(head, bold=True)
    failures.extend(_add_mixed_runs(paragraph, question.stem))

    for figure in question.figures:
        _add_figure(doc, figure.image_path, figure.caption)

    failures.extend(_add_options(doc, question.options, question.options_layout))
    return failures


def export_docx(job: ExamJob, dest: str | Path) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()

    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.6)
    section.top_margin = Cm(1.6)
    section.bottom_margin = Cm(1.6)

    style = doc.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(13)
    style._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")

    failures: list[str] = []
    printed_sections: set[str] = set()
    if not job.questions:
        paragraph = doc.add_paragraph()
        _set_paragraph_left(paragraph)
        run = paragraph.add_run("Không tách được câu hỏi từ các trang đã OCR.")
        _set_run_font(run)
    for question in job.questions:
        qcopy = Question.from_dict(question.to_dict())
        if qcopy.section and qcopy.section in printed_sections:
            qcopy.section = ""
        elif qcopy.section:
            printed_sections.add(qcopy.section)
        failures.extend(_add_question(doc, qcopy))

    if failures:
        job.warnings.append(
            "Một số công thức chưa chuyển được sang Word Equation: " + "; ".join(failures[:8])
        )

    doc.save(dest)
    return dest
