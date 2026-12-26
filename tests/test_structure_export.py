from __future__ import annotations

from pathlib import Path

from math_ocr.export_docx import export_docx
from math_ocr.models import ExamJob, Option, Question
from math_ocr.models import Region, BBox
from math_ocr.structure import (
    attach_figures,
    choose_options_layout,
    collect_review_items,
    is_header_text,
    merge_page_continuations,
    parse_questions_from_text,
    split_options,
)


def test_header_detection():
    assert is_header_text("SỞ GIÁO DỤC VÀ ĐÀO TẠO")
    assert is_header_text("Mã đề: 101")
    assert not is_header_text("Câu 1. Tính giá trị biểu thức")


def test_split_four_short_options():
    stem, options = split_options("Giá trị của y là A. 3 B. 4 C. 5 D. 6")
    assert stem.startswith("Giá trị")
    assert [o.label for o in options] == ["A", "B", "C", "D"]
    layout, _, _ = choose_options_layout(options)
    assert layout == 4


def test_long_options_use_one_per_line():
    options = [
        Option("A", "Hàm số đồng biến trên tập xác định và cắt trục tung"),
        Option("B", "Hàm số nghịch biến trên khoảng (0; +∞) và có tiệm cận"),
        Option("C", "Đồ thị hàm số là một đường thẳng đi qua gốc tọa độ"),
        Option("D", "Hàm số không xác định tại điểm x = 0 trên trục hoành"),
    ]
    layout, _, _ = choose_options_layout(options)
    assert layout == 1


def test_parse_questions_and_skip_headers():
    text = """
SỞ GIÁO DỤC VÀ ĐÀO TẠO
ĐỀ KIỂM TRA MÔN TOÁN
    Câu 1. Cho y = x^2. Giá trị y khi x = 2 là
A. 3    B. 4    C. 5    D. 6
Câu 2. Nghiệm của phương trình là
A. x = 1
B. x = 2
C. x = 3
D. x = 4
"""
    questions, headers, leftover = parse_questions_from_text(text, page=1)
    assert len(questions) == 2
    assert questions[0].options_layout == 4
    assert questions[1].options_layout == 4
    assert "$x^{2}$" in questions[0].stem
    assert any("SỞ GIÁO DỤC" in h for h in headers)
    assert leftover == ""


def test_attach_figures_handles_restarted_numbering_and_table_above_stem():
    questions = [
        Question(id="q1", number="3", stem="Hinh hop", page=1, section="PHẦN I"),
        Question(id="q2", number="4", stem="Bang tan so", page=1, section="PHẦN I"),
        Question(id="q3", number="1", stem="San khau", page=3, section="PHẦN II"),
        Question(id="q4", number="2", stem="Do thi", page=3, section="PHẦN II"),
        Question(id="q5", number="1", stem="Phong hoc", page=3, section="PHẦN III"),
        Question(id="q6", number="2", stem="Vi khuan", page=3, section="PHẦN III"),
    ]
    regions = [
        Region(id="c3", page=1, kind="text", bbox=BBox(0, 100, 10, 120), text="Câu 3. Hinh hop"),
        Region(id="t4", page=1, kind="table", bbox=BBox(0, 190, 10, 250), text="", image_path="t4.png"),
        Region(id="c4", page=1, kind="text", bbox=BBox(0, 200, 10, 220), text="Câu 4. Bang tan so"),
        Region(id="p2c1", page=3, kind="text", bbox=BBox(0, 10, 10, 30), text="Câu 1. San khau"),
        Region(id="p2c2", page=3, kind="text", bbox=BBox(0, 80, 10, 100), text="Câu 2. Do thi"),
        Region(id="g2", page=3, kind="figure", bbox=BBox(0, 110, 10, 160), text="", image_path="g2.png"),
        Region(id="p3c1", page=3, kind="text", bbox=BBox(0, 200, 10, 220), text="Câu 1. Phong hoc"),
        Region(id="g1", page=3, kind="figure", bbox=BBox(0, 230, 10, 280), text="", image_path="g1.png"),
        Region(id="p3c2", page=3, kind="text", bbox=BBox(0, 300, 10, 320), text="Câu 2. Vi khuan"),
    ]
    attach_figures(questions, regions)
    assert [f.region_id for f in questions[0].figures] == []
    assert [f.region_id for f in questions[1].figures] == ["t4"]
    assert [f.region_id for f in questions[3].figures] == ["g2"]
    assert [f.region_id for f in questions[4].figures] == ["g1"]
    assert [f.region_id for f in questions[5].figures] == []


def test_merge_page_continuation():
    questions = [
        Question(id="q1", number="3", stem="Bang so lieu nhu sau:", page=3, section="PHẦN III"),
        Question(id="q2", number="18", stem="Tính độ lệch chuẩn của mẫu số liệu ghép nhóm trên.", page=4),
        Question(id="q3", number="4", stem="Tìm giá trị cực đại.", page=4),
    ]
    merged = merge_page_continuations(questions)
    assert len(merged) == 2
    assert "độ lệch chuẩn" in merged[0].stem
    assert merged[1].number == "4"


def test_review_items_for_uncertain_ocr():
    questions, _, _ = parse_questions_from_text("Câu 1. Tính tổng\nA. 1\nB. 2\nC. 3\nD. 4", page=1)
    regions = [
        Region(
            id="p1_r1",
            page=1,
            kind="text",
            bbox=BBox(0, 0, 10, 10),
            text="",
            confidence=0.4,
            needs_review=True,
            review_reason="OCR chưa chắc chắn.",
        )
    ]
    items = collect_review_items(questions, regions, [], skip_headers=True)
    assert items
    assert any(item.kind == "ocr" for item in items)


def test_export_docx(tmp_path: Path):
    job = ExamJob(
        job_id="t",
        pdf_path="x.pdf",
        work_dir=str(tmp_path),
        page_count=1,
        pages_ocr=1,
        skip_headers=True,
        used_gemini=False,
        questions=[
            Question(
                id="q1",
                number="1",
                stem=r"Cho hàm số $y = x^{2} + 1$. Tính $y$ khi $x = 2$.",
                options=[
                    Option("A", "3"),
                    Option("B", "4"),
                    Option("C", "5"),
                    Option("D", "6"),
                ],
                options_layout=4,
            )
        ],
    )
    dest = tmp_path / "out.docx"
    export_docx(job, dest)
    assert dest.exists()
    assert dest.stat().st_size > 1000
