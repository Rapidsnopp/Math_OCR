from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont

from math_ocr.models import BBox, Region, RegionKind
from math_ocr.pdf_io import extract_text_blocks, page_has_text_layer, render_page

FIGURE_KINDS = {"figure", "table", "chart", "picture"}
TEXT_KINDS = {"text", "question", "options", "formula", "header", "footer"}

KIND_COLORS = {
    "header": (180, 80, 80),
    "footer": (140, 140, 140),
    "text": (40, 110, 200),
    "question": (20, 90, 180),
    "options": (30, 140, 90),
    "formula": (120, 70, 180),
    "figure": (210, 120, 20),
    "table": (200, 90, 40),
    "chart": (190, 60, 140),
    "unknown": (90, 90, 90),
}

LAYOUT_CLASS_MAP = {
    "page-header": "header",
    "page-footer": "footer",
    "title": "header",
    "section-header": "text",
    "text": "text",
    "list-item": "text",
    "caption": "text",
    "footnote": "footer",
    "formula": "formula",
    "picture": "figure",
    "table": "table",
}


def _bbox_from_seq(seq) -> BBox:
    x0, y0, x1, y1 = [float(v) for v in seq[:4]]
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    return BBox(x0, y0, x1, y1)


def _scale_bbox(bbox: BBox, scale: float) -> BBox:
    return BBox(bbox.x0 * scale, bbox.y0 * scale, bbox.x1 * scale, bbox.y1 * scale)


def _parse_layout_groups(raw) -> list[tuple[BBox, str]]:
    groups: list[tuple[BBox, str]] = []
    if not raw:
        return groups
    if isinstance(raw, dict):
        raw = raw.get("groups") or raw.get("boxes") or raw.get("layout") or []
    for item in raw:
        if isinstance(item, dict):
            bbox = item.get("group_bbox") or item.get("bbox") or item.get("box")
            cls = str(item.get("class_name") or item.get("label") or "text")
            if bbox:
                groups.append((_bbox_from_seq(bbox), cls))
        elif isinstance(item, (list, tuple)) and len(item) >= 4:
            cls = str(item[4]) if len(item) >= 5 else "text"
            groups.append((_bbox_from_seq(item), cls))
    return groups


def detect_pymupdf_layout(page: pymupdf.Page, dpi: int) -> list[tuple[BBox, RegionKind]]:
    scale = dpi / 72.0
    try:
        page.get_layout()
    except Exception:
        return []
    parsed = _parse_layout_groups(getattr(page, "layout_information", None))
    regions: list[tuple[BBox, RegionKind]] = []
    for bbox, cls in parsed:
        kind = LAYOUT_CLASS_MAP.get(cls, "unknown")
        regions.append((_scale_bbox(bbox, scale), kind))  # type: ignore[arg-type]
    return regions


def detect_tables(page: pymupdf.Page, dpi: int) -> list[BBox]:
    scale = dpi / 72.0
    boxes: list[BBox] = []
    try:
        finder = page.find_tables()
        tables = getattr(finder, "tables", finder) or []
        for table in tables:
            rows = int(getattr(table, "row_count", 0) or 0)
            cols = int(getattr(table, "col_count", 0) or 0)
            bbox = getattr(table, "bbox", None)
            # Hình có khung chữ nhật dễ bị nhận nhầm thành bảng 1x1.
            if bbox and rows >= 2 and cols >= 2:
                boxes.append(_scale_bbox(_bbox_from_seq(bbox), scale))
    except Exception:
        return []
    return boxes


def _ink_mask(image: Image.Image) -> np.ndarray:
    gray = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return binary


def detect_visual_figures(image: Image.Image) -> list[tuple[BBox, RegionKind]]:
    """Find large non-text drawings: graphs, geometry figures, charts, tables."""
    mask = _ink_mask(image)
    h, w = mask.shape
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
    merged = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    page_area = float(w * h)
    found: list[tuple[BBox, RegionKind]] = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        area = bw * bh
        if area < page_area * 0.012 or area > page_area * 0.85:
            continue
        if bw < 40 or bh < 40:
            continue
        roi = mask[y : y + bh, x : x + bw]
        density = float(np.count_nonzero(roi)) / float(area)
        aspect = bw / max(bh, 1)
        # Text lines are wide and short; figures are blockier or sparse drawings.
        looks_like_text_block = aspect > 4.5 and bh < h * 0.08 and density > 0.08
        if looks_like_text_block:
            continue
        kind: RegionKind = "figure"
        if _looks_like_table(roi):
            kind = "table"
        elif _looks_like_chart(roi):
            kind = "chart"
        found.append((BBox(x, y, x + bw, y + bh), kind))
    return found


def _line_count(mask_1d: np.ndarray, min_gap: int = 6) -> int:
    flags = mask_1d > 0
    count = 0
    last = -min_gap
    for i, flag in enumerate(flags):
        if flag and i - last >= min_gap:
            count += 1
            last = i
        elif flag:
            last = i
    return count


def _looks_like_table(roi: np.ndarray) -> bool:
    if roi.size == 0:
        return False
    horiz = cv2.morphologyEx(
        roi, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(roi.shape[1] // 8, 12), 1))
    )
    vert = cv2.morphologyEx(
        roi, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(roi.shape[0] // 8, 12)))
    )
    h_lines = _line_count((horiz.sum(axis=1) > roi.shape[1] * 0.35).astype(np.uint8))
    v_lines = _line_count((vert.sum(axis=0) > roi.shape[0] * 0.35).astype(np.uint8))
    # Khung đồ thị + 2 trục dễ tạo 3 đường ngang/dọc; bảng thật thường có nhiều cột hơn.
    return h_lines >= 3 and v_lines >= 4


def _looks_like_chart(roi: np.ndarray) -> bool:
    if roi.size == 0:
        return False
    edges = cv2.Canny(roi, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=40, minLineLength=30, maxLineGap=8)
    return lines is not None and len(lines) >= 6


def _overlap_ratio(a: BBox, b: BBox) -> float:
    ix0, iy0 = max(a.x0, b.x0), max(a.y0, b.y0)
    ix1, iy1 = min(a.x1, b.x1), min(a.y1, b.y1)
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    return inter / a.area if a.area else 0.0


def _merge_boxes(boxes: list[BBox], iou_thresh: float = 0.35) -> list[BBox]:
    merged: list[BBox] = []
    for box in sorted(boxes, key=lambda b: b.area, reverse=True):
        absorbed = False
        for i, existing in enumerate(merged):
            if box.iou(existing) >= iou_thresh or _overlap_ratio(box, existing) > 0.7:
                merged[i] = BBox(
                    min(existing.x0, box.x0),
                    min(existing.y0, box.y0),
                    max(existing.x1, box.x1),
                    max(existing.y1, box.y1),
                )
                absorbed = True
                break
        if not absorbed:
            merged.append(box)
    return merged


def crop_image(image: Image.Image, bbox: BBox, pad: int = 8) -> Image.Image:
    padded = bbox.pad(pad, image.width, image.height)
    x0, y0, x1, y1 = padded.as_int()
    if x1 <= x0 or y1 <= y0:
        return image.copy()
    crop = image.crop((x0, y0, x1, y1))
    return _trim_whitespace(crop)


def _trim_whitespace(image: Image.Image, threshold: int = 248, pad: int = 6) -> Image.Image:
    arr = np.array(image.convert("L"))
    ink = arr < threshold
    if not ink.any():
        return image
    rows = np.where(ink.any(axis=1))[0]
    cols = np.where(ink.any(axis=0))[0]
    y0 = max(int(rows[0]) - pad, 0)
    y1 = min(int(rows[-1]) + pad + 1, image.height)
    x0 = max(int(cols[0]) - pad, 0)
    x1 = min(int(cols[-1]) + pad + 1, image.width)
    return image.crop((x0, y0, x1, y1))


def save_crop(image: Image.Image, bbox: BBox, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    crop_image(image, bbox).save(dest, format="PNG")
    return dest


def draw_overlay(image: Image.Image, regions: list[Region]) -> Image.Image:
    canvas = image.copy()
    draw = ImageDraw.Draw(canvas, "RGBA")
    try:
        font = ImageFont.truetype("arial.ttf", 16)
    except Exception:
        font = ImageFont.load_default()
    for region in regions:
        color = KIND_COLORS.get(region.kind, KIND_COLORS["unknown"])
        x0, y0, x1, y1 = region.bbox.as_int()
        draw.rectangle((x0, y0, x1, y1), outline=color + (255,), width=3)
        label = f"{region.id}:{region.kind}"
        draw.rectangle((x0, max(0, y0 - 18), x0 + 8 * len(label) + 8, y0), fill=color + (200,))
        draw.text((x0 + 4, max(0, y0 - 17)), label, fill=(255, 255, 255, 255), font=font)
    return canvas


def _text_for_bbox(blocks: list[dict], bbox: BBox) -> str:
    parts: list[str] = []
    for block in blocks:
        if block.get("type") != "text":
            continue
        other = _bbox_from_seq(block["bbox"])
        if _overlap_ratio(other, bbox) >= 0.35 or bbox.iou(other) >= 0.2:
            parts.append(block["text"])
    return "\n".join(parts).strip()


def detect_page_regions(
    page: pymupdf.Page,
    page_index: int,
    dpi: int,
    image: Image.Image | None = None,
) -> tuple[Image.Image, list[Region], bool, str]:
    image = image or render_page(page, dpi)
    has_text = page_has_text_layer(page)
    blocks = extract_text_blocks(page, dpi) if has_text else []
    raw_text = "\n".join(b["text"] for b in blocks if b["type"] == "text")

    layout_hits = detect_pymupdf_layout(page, dpi)
    table_boxes = detect_tables(page, dpi)
    visual_hits = detect_visual_figures(image)

    figure_boxes: list[tuple[BBox, RegionKind]] = []
    text_boxes: list[tuple[BBox, RegionKind]] = []

    for bbox, kind in layout_hits:
        if kind in {"figure", "table", "chart"}:
            figure_boxes.append((bbox, kind))
        else:
            text_boxes.append((bbox, kind if kind != "unknown" else "text"))

    for bbox in table_boxes:
        figure_boxes.append((bbox, "table"))

    for bbox, kind in visual_hits:
        # Keep visual figures that are not already covered by text-heavy layout boxes.
        covered_by_text = any(
            kind_t in TEXT_KINDS and _overlap_ratio(bbox, tb) > 0.65 for tb, kind_t in text_boxes
        )
        if not covered_by_text:
            figure_boxes.append((bbox, kind))

    for block in blocks:
        if block["type"] == "image":
            figure_boxes.append((_bbox_from_seq(block["bbox"]), "figure"))

    merged_figures = []
    used_kinds: list[RegionKind] = []
    raw_figure_boxes = [b for b, _ in figure_boxes]
    merged = _merge_boxes(raw_figure_boxes)
    layout_figures = [b for b, k in layout_hits if k == "figure"]
    confirmed_tables = list(table_boxes) + [b for b, k in layout_hits if k == "table"]
    for box in merged:
        kind: RegionKind = "figure"
        if any(box.iou(tb) > 0.25 or _overlap_ratio(tb, box) > 0.55 for tb in confirmed_tables):
            kind = "table"
        elif any(box.iou(fb) > 0.25 or _overlap_ratio(fb, box) > 0.55 for fb in layout_figures):
            kind = "figure"
        else:
            for src, src_kind in figure_boxes:
                if box.iou(src) > 0.2 or _overlap_ratio(src, box) > 0.5:
                    if src_kind in {"table", "chart"}:
                        kind = src_kind
                        break
        merged_figures.append((box, kind))
        used_kinds.append(kind)

    regions: list[Region] = []
    rid = 1
    page_no = page_index + 1

    # Text regions: prefer layout boxes, otherwise text blocks, otherwise whole content bands.
    if text_boxes:
        source_text = text_boxes
    elif blocks:
        source_text = [(_bbox_from_seq(b["bbox"]), "text") for b in blocks if b["type"] == "text"]
    else:
        source_text = _fallback_text_bands(image, [b for b, _ in merged_figures])

    for bbox, kind in source_text:
        if any(_overlap_ratio(bbox, fig) > 0.55 for fig, _ in merged_figures):
            continue
        text = _text_for_bbox(blocks, bbox)
        regions.append(
            Region(
                id=f"p{page_no}_r{rid}",
                page=page_no,
                kind=kind if kind in TEXT_KINDS else "text",
                bbox=bbox.clamp(image.width, image.height),
                text=text,
                confidence=0.9 if text else 0.45,
                source="layout" if text_boxes else "heuristic",
            )
        )
        rid += 1

    for bbox, kind in merged_figures:
        regions.append(
            Region(
                id=f"p{page_no}_r{rid}",
                page=page_no,
                kind=kind,
                bbox=bbox.clamp(image.width, image.height),
                confidence=0.75,
                source="layout+vision",
            )
        )
        rid += 1

    regions.sort(key=lambda r: (r.bbox.y0, r.bbox.x0))
    return image, regions, has_text, raw_text


def _fallback_text_bands(
    image: Image.Image, figure_boxes: list[BBox]
) -> list[tuple[BBox, RegionKind]]:
    mask = _ink_mask(image)
    h, w = mask.shape
    row_ink = mask.sum(axis=1)
    bands: list[tuple[BBox, RegionKind]] = []
    in_band = False
    start = 0
    threshold = max(8, int(w * 0.01))
    for y, value in enumerate(row_ink):
        if value > threshold and not in_band:
            in_band = True
            start = y
        elif value <= threshold and in_band:
            in_band = False
            if y - start >= 10:
                bbox = BBox(0, start, w, y)
                if not any(_overlap_ratio(bbox, fig) > 0.5 for fig in figure_boxes):
                    bands.append((bbox, "text"))
    if in_band and h - start >= 10:
        bbox = BBox(0, start, w, h)
        if not any(_overlap_ratio(bbox, fig) > 0.5 for fig in figure_boxes):
            bands.append((bbox, "text"))
    return bands
