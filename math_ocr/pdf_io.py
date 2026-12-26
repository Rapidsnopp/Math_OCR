from __future__ import annotations

from pathlib import Path

import pymupdf
from PIL import Image


def open_pdf(pdf_path: str | Path) -> pymupdf.Document:
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy file PDF: {path}")
    if path.suffix.lower() != ".pdf":
        raise ValueError("Đầu vào phải là file .pdf")
    return pymupdf.open(path)


def pdf_page_count(pdf_path: str | Path) -> int:
    with open_pdf(pdf_path) as doc:
        return doc.page_count


def render_page(page: pymupdf.Page, dpi: int) -> Image.Image:
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def page_has_text_layer(page: pymupdf.Page) -> bool:
    text = page.get_text("text") or ""
    letters = sum(1 for ch in text if ch.isalnum())
    return letters >= 20


def extract_text_blocks(page: pymupdf.Page, dpi: int) -> list[dict]:
    zoom = dpi / 72.0
    data = page.get_text("dict")
    blocks: list[dict] = []
    for block in data.get("blocks", []):
        bbox = block.get("bbox") or (0, 0, 0, 0)
        scaled = [c * zoom for c in bbox]
        if block.get("type") == 1:
            blocks.append({"type": "image", "bbox": scaled, "text": ""})
            continue
        lines: list[str] = []
        for line in block.get("lines", []):
            spans = [span.get("text", "") for span in line.get("spans", [])]
            line_text = "".join(spans).strip()
            if line_text:
                lines.append(line_text)
        text = "\n".join(lines).strip()
        if text:
            blocks.append({"type": "text", "bbox": scaled, "text": text})
    blocks.sort(key=lambda b: (b["bbox"][1], b["bbox"][0]))
    return blocks


def extract_page_text(page: pymupdf.Page) -> str:
    return (page.get_text("text") or "").strip()
