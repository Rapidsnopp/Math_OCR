from __future__ import annotations

import argparse
import sys
from pathlib import Path

from math_ocr.pipeline import analyze_pdf, apply_reviews, export_job
from math_ocr.pdf_io import pdf_page_count


def _ask_pages(total: int, given: int | None) -> int:
    if given is not None:
        return given
    while True:
        raw = input(f"File có {total} trang. Nhập số trang cần OCR (1-{total}): ").strip()
        if raw.isdigit() and 1 <= int(raw) <= total:
            return int(raw)
        print("Số trang không hợp lệ.")


def _interactive_review(job) -> dict[str, str]:
    decisions: dict[str, str] = {}
    if not job.review_items:
        print("Không có mục nào cần chốt.")
        return decisions
    print(f"\nCó {len(job.review_items)} mục cần chốt:\n")
    for item in job.review_items:
        print("-" * 60)
        print(f"[{item.id}] Trang {item.page} | {item.kind}")
        print(f"Lý do: {item.reason}")
        if item.image_path:
            print(f"Ảnh: {item.image_path}")
        print("Đề xuất:")
        print(item.proposed or "(trống)")
        if item.choices:
            print("Lựa chọn:", ", ".join(item.choices))
        raw = input("Nhập nội dung chốt (Enter = chấp nhận đề xuất): ").strip()
        decisions[item.id] = raw or item.proposed
    return decisions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OCR đề Toán PDF sang DOCX")
    parser.add_argument("pdf", help="Đường dẫn file PDF đề toán")
    parser.add_argument("--pages", type=int, default=None, help="Số trang OCR")
    parser.add_argument("--out", default=None, help="File DOCX đầu ra")
    parser.add_argument("--keep-headers", action="store_true", help="Giữ tiêu đề đề")
    parser.add_argument("--api-key", default=None, help="Gemini API key")
    parser.add_argument("--model", default=None, help="Tên model Gemini")
    parser.add_argument("--yes", action="store_true", help="Chấp nhận mọi đề xuất, không hỏi")
    args = parser.parse_args(argv)

    pdf_path = Path(args.pdf)
    total = pdf_page_count(pdf_path)
    pages = _ask_pages(total, args.pages)
    job = analyze_pdf(
        pdf_path,
        pages,
        skip_headers=not args.keep_headers,
        api_key=args.api_key,
        model=args.model,
        progress=lambda msg: print(msg),
    )
    print(f"Thư mục làm việc: {job.work_dir}")
    if job.warnings:
        print("Cảnh báo:")
        for warning in job.warnings:
            print(" -", warning)

    if args.yes:
        decisions = {item.id: item.proposed for item in job.review_items}
    else:
        decisions = _interactive_review(job)
    apply_reviews(job, decisions)
    dest = export_job(job, args.out)
    print(f"Đã xuất: {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
