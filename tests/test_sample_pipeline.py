from __future__ import annotations

from pathlib import Path

from math_ocr.pipeline import analyze_pdf, apply_reviews, export_job
from scripts.make_sample_pdf import build_sample


def test_sample_pdf_pipeline(tmp_path: Path, monkeypatch):
    pdf = build_sample(tmp_path / "de_toan_mau.pdf")
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "output"))
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    job = analyze_pdf(pdf, 1, skip_headers=True, api_key="")
    assert len(job.questions) == 4
    assert job.questions[0].options_layout == 4
    assert job.questions[2].figures, "Câu 3 phải giữ đồ thị"
    assert job.questions[3].figures, "Câu 4 phải giữ bảng"
    assert job.questions[2].figures[0].kind in {"figure", "chart"}
    assert job.questions[3].figures[0].kind == "table"
    apply_reviews(job, {item.id: item.proposed for item in job.review_items})
    dest = export_job(job, tmp_path / "out.docx")
    assert dest.exists()
