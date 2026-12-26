from __future__ import annotations

import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Callable

from math_ocr.config import Settings, load_settings
from math_ocr.export_docx import export_docx
from math_ocr.gemini_ocr import GeminiOCR, merge_gemini_regions
from math_ocr.layout import crop_image, detect_page_regions, draw_overlay, save_crop
from math_ocr.models import ExamJob, Option, PageResult, Question, Region, ReviewItem
from math_ocr.pdf_io import extract_page_text, open_pdf, pdf_page_count, render_page
from math_ocr.structure import (
    apply_question_text,
    attach_figures,
    choose_options_layout,
    collect_review_items,
    is_header_text,
    merge_page_continuations,
    parse_questions_from_text,
    promote_plain_math,
)

ProgressFn = Callable[[str], None]


def _log(progress: ProgressFn | None, message: str) -> None:
    if progress:
        progress(message)


def _job_dir(settings: Settings, pdf_path: Path) -> tuple[str, Path]:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    job_id = f"{pdf_path.stem}_{stamp}_{uuid.uuid4().hex[:6]}"
    work_dir = settings.output_dir / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    return job_id, work_dir


def _save_job(job: ExamJob) -> None:
    path = Path(job.work_dir) / "job.json"
    path.write_text(json.dumps(job.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def load_job(work_dir: str | Path) -> ExamJob:
    path = Path(work_dir) / "job.json"
    return ExamJob.from_dict(json.loads(path.read_text(encoding="utf-8")))


def _classify_local_region(region: Region, skip_headers: bool) -> Region:
    text = region.text.strip()
    if region.kind in {"figure", "table", "chart"}:
        return region
    if region.kind in {"header", "footer"} or is_header_text(text):
        region.kind = "header" if region.kind != "footer" else "footer"
        if skip_headers:
            region.needs_review = False
        else:
            region.needs_review = True
            region.review_reason = "Vùng giống tiêu đề đề, cần chọn giữ hoặc bỏ."
        return region
    if text:
        region.kind = "text"
    return region


def _ocr_text_regions(
    gemini: GeminiOCR | None,
    page_image,
    regions: list[Region],
    work_dir: Path,
    progress: ProgressFn | None,
) -> None:
    for region in regions:
        crop_path = work_dir / "crops" / f"{region.id}.png"
        save_crop(page_image, region.bbox, crop_path)
        region.image_path = str(crop_path)
        if region.kind in {"figure", "table", "chart", "header", "footer"}:
            continue
        if region.text.strip() and region.confidence >= 0.85:
            continue
        if gemini is None:
            if not region.text.strip():
                region.needs_review = True
                region.review_reason = "Trang scan hoặc không có text layer. Cần Gemini API để OCR, hoặc nhập tay."
            continue
        _log(progress, f"OCR vùng {region.id}...")
        try:
            crop = crop_image(page_image, region.bbox)
            text = gemini.ocr_crop(crop)
            if text.strip() == "[FIGURE]":
                region.kind = "figure"
                region.text = ""
            else:
                region.text = text.strip()
                region.confidence = 0.86
                region.source = "gemini-crop"
        except Exception as exc:  # noqa: BLE001
            region.needs_review = True
            region.review_reason = f"OCR vùng thất bại: {exc}"


def _questions_from_gemini(gemini_questions, page_no: int, start_index: int) -> list[Question]:
    questions: list[Question] = []
    for offset, item in enumerate(gemini_questions):
        options = [
            Option(
                label=(opt.label or chr(65 + i)).upper()[:1],
                text=promote_plain_math(opt.text.strip()),
            )
            for i, opt in enumerate(item.options)
            if (opt.text or "").strip()
        ]
        layout = item.options_layout if item.options_layout in {1, 2, 4} else None
        if options and layout is None:
            layout, _, _ = choose_options_layout(options)
        question = Question(
            id=f"q{start_index + offset}",
            number=str(item.number or (start_index + offset)),
            stem=promote_plain_math(item.stem.strip()),
            options=options,
            options_layout=layout or 1,
            page=page_no,
            section=item.section.strip(),
            needs_review=bool(item.needs_review),
            review_notes=[item.review_reason] if item.review_reason else [],
        )
        if options:
            guessed, uncertain, reason = choose_options_layout(options)
            if item.options_layout not in {1, 2, 4}:
                question.options_layout = guessed
            elif uncertain and guessed != question.options_layout:
                question.needs_review = True
                question.review_notes.append(reason)
        questions.append(question)
    return questions


def _page_text_from_regions(regions: list[Region], skip_headers: bool) -> tuple[str, list[str]]:
    lines: list[str] = []
    headers: list[str] = []
    for region in regions:
        if region.kind in {"figure", "table", "chart"}:
            continue
        text = region.text.strip()
        if not text:
            continue
        if region.kind in {"header", "footer"} or is_header_text(text):
            headers.append(text)
            if skip_headers:
                continue
        lines.append(text)
    return "\n".join(lines), headers


def analyze_pdf(
    pdf_path: str | Path,
    pages_ocr: int,
    *,
    skip_headers: bool = True,
    api_key: str | None = None,
    model: str | None = None,
    progress: ProgressFn | None = None,
) -> ExamJob:
    settings = load_settings(api_key=api_key, model=model)
    pdf_path = Path(pdf_path)
    total_pages = pdf_page_count(pdf_path)
    if pages_ocr < 1:
        raise ValueError("Số trang OCR phải >= 1")
    pages_ocr = min(int(pages_ocr), total_pages)

    job_id, work_dir = _job_dir(settings, pdf_path)
    shutil.copy2(pdf_path, work_dir / pdf_path.name)

    gemini = None
    used_gemini = False
    warnings: list[str] = []
    if settings.has_gemini:
        try:
            gemini = GeminiOCR(settings)
            used_gemini = True
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"Không khởi tạo được Gemini: {exc}")
    else:
        warnings.append(
            "Chưa có GEMINI_API_KEY. Pipeline dùng text layer PDF và nhận diện vùng cục bộ; trang scan sẽ cần nhập tay."
        )

    job = ExamJob(
        job_id=job_id,
        pdf_path=str(pdf_path),
        work_dir=str(work_dir),
        page_count=total_pages,
        pages_ocr=pages_ocr,
        skip_headers=skip_headers,
        used_gemini=used_gemini,
        warnings=warnings,
    )

    all_questions: list[Question] = []
    all_headers: list[str] = []
    leftover_all: list[str] = []

    with open_pdf(pdf_path) as doc:
        for page_index in range(pages_ocr):
            page_no = page_index + 1
            _log(progress, f"Đang xử lý trang {page_no}/{pages_ocr}...")
            page = doc[page_index]
            render_img = render_page(page, settings.render_dpi)
            crop_img = render_page(page, settings.crop_dpi)
            scale = settings.crop_dpi / settings.render_dpi

            page_path = work_dir / "pages" / f"page_{page_no:02d}.png"
            page_path.parent.mkdir(parents=True, exist_ok=True)
            crop_img.save(page_path)

            _, regions, has_text, raw_text = detect_page_regions(
                page, page_index, settings.render_dpi, image=render_img
            )
            # Scale local boxes to crop DPI for sharper figure captures.
            for region in regions:
                region.bbox.x0 *= scale
                region.bbox.y0 *= scale
                region.bbox.x1 *= scale
                region.bbox.y1 *= scale

            gemini_questions: list[Question] = []
            if gemini is not None:
                _log(progress, f"Gửi trang {page_no} lên Gemini để OCR và khoanh vùng...")
                try:
                    hint = raw_text or extract_page_text(page)
                    gemini_page = gemini.analyze_page(crop_img, local_hint=hint)
                    regions = merge_gemini_regions(page_no, crop_img, regions, gemini_page)
                    if gemini_page.questions:
                        gemini_questions = _questions_from_gemini(
                            gemini_page.questions, page_no, start_index=len(all_questions) + 1
                        )
                    all_headers.extend(gemini_page.headers)
                except Exception as exc:  # noqa: BLE001
                    job.warnings.append(f"Trang {page_no}: Gemini lỗi ({exc}). Dùng nhận diện cục bộ.")

            for region in regions:
                _classify_local_region(region, skip_headers)

            _ocr_text_regions(gemini, crop_img, regions, work_dir, progress)

            overlay = draw_overlay(crop_img, regions)
            overlay_path = work_dir / "pages" / f"page_{page_no:02d}_overlay.png"
            overlay.save(overlay_path)

            page_text, headers = _page_text_from_regions(regions, skip_headers)
            if not page_text and raw_text:
                page_text = raw_text
            all_headers.extend(headers)

            if gemini_questions:
                questions = gemini_questions
                headers_page = headers
                leftover = ""
            else:
                questions, headers_page, leftover = parse_questions_from_text(
                    page_text, page_no, start_index=len(all_questions) + 1
                )
                all_headers.extend(headers_page)
            if leftover:
                leftover_all.append(leftover)
                if not questions:
                    job.warnings.append(
                        f"Trang {page_no}: chưa tách được câu hỏi từ nội dung OCR."
                    )

            all_questions.extend(questions)

            job.pages.append(
                PageResult(
                    page=page_no,
                    image_path=str(page_path),
                    overlay_path=str(overlay_path),
                    width=crop_img.width,
                    height=crop_img.height,
                    has_text_layer=has_text,
                    regions=regions,
                    raw_text=page_text,
                )
            )

    # Re-id questions sequentially.
    for i, question in enumerate(all_questions, start=1):
        question.id = f"q{i}"
        if question.options:
            layout, uncertain, reason = choose_options_layout(question.options)
            if question.options_layout not in {1, 2, 4}:
                question.options_layout = layout
            if uncertain:
                question.needs_review = True
                if reason not in question.review_notes:
                    question.review_notes.append(reason)

    if leftover_all and not all_questions:
        parsed, headers, _ = parse_questions_from_text(
            "\n".join(leftover_all), 1, start_index=1
        )
        all_questions.extend(parsed)
        all_headers.extend(headers)

    all_questions = merge_page_continuations(all_questions)
    for i, question in enumerate(all_questions, start=1):
        question.id = f"q{i}"

    job.questions = all_questions
    job.skipped_headers = list(dict.fromkeys([h for h in all_headers if h]))
    all_regions = [region for page in job.pages for region in page.regions]
    attach_figures(job.questions, all_regions)
    job.review_items = collect_review_items(
        job.questions, all_regions, job.skipped_headers, skip_headers
    )
    if not job.questions:
        job.review_items.append(
            ReviewItem(
                id=f"rv{len(job.review_items)+1}",
                kind="document",
                page=1,
                reason="Chưa tách được câu hỏi. Hãy dán/chỉnh nội dung đề trước khi xuất Word.",
                proposed="\n\n".join(page.raw_text for page in job.pages),
                field="document",
            )
        )
    _save_job(job)
    _log(progress, "Phân tích xong. Hãy chốt các mục chưa rõ rồi xuất Word.")
    return job


def apply_reviews(job: ExamJob, decisions: dict[str, str] | None = None) -> ExamJob:
    decisions = decisions or {}
    region_map = {region.id: region for page in job.pages for region in page.regions}
    question_map = {question.id: question for question in job.questions}

    for item in job.review_items:
        decision = (decisions.get(item.id) or item.decision or item.proposed or "").strip()
        item.decision = decision
        item.resolved = True
        if item.field == "kind" and item.region_id and item.region_id in region_map:
            region = region_map[item.region_id]
            if decision in {"figure", "table", "chart", "text"}:
                region.kind = decision  # type: ignore[assignment]
                region.needs_review = False
        elif item.field == "text" and item.region_id and item.region_id in region_map:
            region_map[item.region_id].text = decision
            region_map[item.region_id].needs_review = False
        elif item.field == "options_layout" and item.question_id in question_map:
            if decision in {"1", "2", "4"}:
                question_map[item.question_id].options_layout = int(decision)
                question_map[item.question_id].needs_review = False
        elif item.field == "question" and item.question_id in question_map:
            apply_question_text(question_map[item.question_id], decision)
            question_map[item.question_id].needs_review = False
        elif item.field == "text" and item.question_id in question_map and decision:
            question = question_map[item.question_id]
            if decision not in question.stem:
                question.stem = (question.stem + " " + decision).strip()
        elif item.field == "keep_header":
            if decision.lower() in {"giữ", "keep", "yes"} and decision:
                # Keep header text as a leading note in the first question stem if needed.
                pass
        elif item.field == "document" and decision and not job.questions:
            questions, headers, _ = parse_questions_from_text(decision, 1, 1)
            job.questions = questions
            job.skipped_headers.extend(headers)

    job.questions = merge_page_continuations(job.questions)
    for i, question in enumerate(job.questions, start=1):
        question.id = f"q{i}"

    # Rebuild figure attachments after possible kind changes.
    for question in job.questions:
        question.figures = []
    all_regions = [region for page in job.pages for region in page.regions]
    attach_figures(job.questions, all_regions)
    _save_job(job)
    return job


def export_job(job: ExamJob, dest: str | Path | None = None) -> Path:
    dest_path = Path(dest) if dest else Path(job.work_dir) / f"{Path(job.pdf_path).stem}.docx"
    export_docx(job, dest_path)
    job.docx_path = str(dest_path)
    _save_job(job)
    return dest_path
