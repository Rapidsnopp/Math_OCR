from __future__ import annotations

from pathlib import Path

import gradio as gr

from math_ocr.models import ExamJob
from math_ocr.pdf_io import pdf_page_count
from math_ocr.pipeline import analyze_pdf, apply_reviews, export_job


def _pdf_path(file_obj) -> str | None:
    if file_obj is None:
        return None
    if isinstance(file_obj, str):
        return file_obj
    return getattr(file_obj, "name", None) or str(file_obj)


def on_pdf_upload(file_obj):
    path = _pdf_path(file_obj)
    if not path:
        return gr.update(value=1), "Chưa chọn file PDF."
    try:
        total = pdf_page_count(path)
    except Exception as exc:  # noqa: BLE001
        return gr.update(value=1), f"Không đọc được PDF: {exc}"
    return gr.update(value=total, minimum=1, maximum=total), f"PDF có **{total}** trang. Chọn số trang cần OCR."


def _preview_markdown(job: ExamJob) -> str:
    lines = [
        f"**Job:** `{job.job_id}`",
        f"**Trang OCR:** {job.pages_ocr}/{job.page_count}",
        f"**Gemini:** {'có' if job.used_gemini else 'không'}",
        f"**Số câu tách được:** {len(job.questions)}",
        f"**Mục cần chốt:** {len(job.review_items)}",
    ]
    if job.skipped_headers:
        lines.append("**Tiêu đề đã bỏ:** " + " | ".join(job.skipped_headers[:8]))
    if job.warnings:
        lines.append("**Cảnh báo:**")
        lines.extend(f"- {w}" for w in job.warnings)
    lines.append("")
    for question in job.questions:
        lines.append(f"**Câu {question.number}.** {question.stem}")
        layout = question.options_layout
        lines.append(f"_Bố cục đáp án: {layout} đáp án / dòng_")
        for option in question.options:
            lines.append(f"- **{option.label}.** {option.text}")
        if question.figures:
            lines.append(f"- Hình/bảng đính kèm: {len(question.figures)}")
        lines.append("")
    return "\n".join(lines)


def _review_rows(job: ExamJob) -> list[list[str]]:
    rows = []
    for item in job.review_items:
        rows.append(
            [
                item.id,
                str(item.page),
                item.kind,
                item.reason,
                item.proposed,
                item.decision or item.proposed,
                ", ".join(item.choices),
            ]
        )
    return rows


def run_analyze(file_obj, pages, skip_headers, api_key, model):
    path = _pdf_path(file_obj)
    if not path:
        raise gr.Error("Hãy chọn file PDF đề toán.")
    logs: list[str] = []
    job = analyze_pdf(
        path,
        int(pages),
        skip_headers=bool(skip_headers),
        api_key=api_key or None,
        model=model or None,
        progress=logs.append,
    )
    overlays = [page.overlay_path for page in job.pages]
    figures = [
        region.image_path
        for page in job.pages
        for region in page.regions
        if region.kind in {"figure", "table", "chart"} and region.image_path
    ]
    review_images = [item.image_path for item in job.review_items if item.image_path]
    status = "\n".join(logs)
    if job.review_items:
        status += f"\nCó {len(job.review_items)} mục cần bạn chốt trước khi xuất Word."
    else:
        status += "\nKhông có mục bắt buộc phải chốt. Có thể xuất Word ngay."
    return (
        job.to_dict(),
        status,
        _preview_markdown(job),
        overlays,
        figures,
        review_images,
        _review_rows(job),
        None,
    )


def _decisions_from_table(table) -> dict[str, str]:
    decisions: dict[str, str] = {}
    if table is None:
        return decisions
    rows = table.values.tolist() if hasattr(table, "values") else table
    for row in rows:
        if not row:
            continue
        item_id = str(row[0]).strip()
        decision = str(row[5]).strip() if len(row) > 5 else ""
        if item_id:
            decisions[item_id] = decision
    return decisions


def run_export(job_data, table, accept_all):
    if not job_data:
        raise gr.Error("Hãy phân tích PDF trước.")
    job = ExamJob.from_dict(job_data)
    decisions = _decisions_from_table(table)
    if accept_all:
        for item in job.review_items:
            decisions.setdefault(item.id, item.proposed)
            if not decisions[item.id]:
                decisions[item.id] = item.proposed
    unresolved = [
        item.id
        for item in job.review_items
        if item.id not in decisions or decisions[item.id] == ""
    ]
    if unresolved and not accept_all:
        raise gr.Error(
            "Còn mục chưa chốt: "
            + ", ".join(unresolved)
            + ". Hãy điền cột Chốt hoặc chọn chấp nhận đề xuất."
        )
    apply_reviews(job, decisions)
    dest = export_job(job)
    return job.to_dict(), str(dest), f"Đã xuất Word: `{dest}`"


def build_ui() -> gr.Blocks:
    with gr.Blocks(title="Math OCR: PDF đề Toán → Word") as demo:
        gr.Markdown(
            """
# Math OCR — PDF đề Toán → Word
Chọn file PDF, chọn số trang cần OCR, hệ thống tự khoanh vùng chữ / công thức / hình,
rồi hỏi lại những chỗ chưa rõ trước khi xuất `.docx`.
            """
        )
        job_state = gr.State({})
        with gr.Row():
            with gr.Column(scale=1):
                pdf_file = gr.File(label="File PDF đề toán", file_types=[".pdf"], type="filepath")
                page_info = gr.Markdown("Chưa chọn file PDF.")
                pages = gr.Number(value=1, minimum=1, precision=0, label="Số trang OCR")
                skip_headers = gr.Checkbox(value=True, label="Bỏ phần tiêu đề đề (trường, môn, mã đề, họ tên...)")
                api_key = gr.Textbox(label="Gemini API key (để trống nếu đã có trong .env)", type="password")
                model = gr.Textbox(label="Model Gemini", value="gemini-helium")
                analyze_btn = gr.Button("Phân tích / OCR", variant="primary")
            with gr.Column(scale=1):
                status = gr.Textbox(label="Tiến trình", lines=8)
                preview = gr.Markdown("Kết quả OCR sẽ hiện ở đây.")

        gr.Markdown("## Vùng đã nhận diện")
        overlays = gr.Gallery(label="Trang + khung vùng", columns=2, height=360)
        figures = gr.Gallery(label="Bảng / biểu đồ / đồ thị / hình đã chụp", columns=3, height=280)

        gr.Markdown(
            """
## Chốt các phần chưa rõ
Sửa cột **Chốt** nếu đề xuất chưa đúng. Với bố cục đáp án, nhập `4`, `2` hoặc `1`.
Với loại vùng hình, nhập `figure`, `table`, `chart` hoặc `text`.
            """
        )
        review_images = gr.Gallery(label="Ảnh các mục cần chốt", columns=3, height=240)
        review_table = gr.Dataframe(
            headers=["Mã", "Trang", "Loại", "Lý do", "Đề xuất", "Chốt", "Lựa chọn"],
            datatype=["str", "str", "str", "str", "str", "str", "str"],
            interactive=True,
            wrap=True,
            label="Danh sách cần chốt",
        )
        accept_all = gr.Checkbox(value=False, label="Chấp nhận toàn bộ đề xuất còn lại")
        export_btn = gr.Button("Xuất file Word", variant="primary")
        export_status = gr.Markdown("")
        docx_file = gr.File(label="Tải file DOCX")

        pdf_file.change(on_pdf_upload, inputs=pdf_file, outputs=[pages, page_info])
        analyze_btn.click(
            run_analyze,
            inputs=[pdf_file, pages, skip_headers, api_key, model],
            outputs=[job_state, status, preview, overlays, figures, review_images, review_table, docx_file],
        )
        export_btn.click(
            run_export,
            inputs=[job_state, review_table, accept_all],
            outputs=[job_state, docx_file, export_status],
        )
    return demo


if __name__ == "__main__":
    build_ui().launch()
