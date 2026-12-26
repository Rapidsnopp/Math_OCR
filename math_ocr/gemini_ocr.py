from __future__ import annotations

import json
import re
from io import BytesIO
from typing import Any

from PIL import Image
from pydantic import BaseModel, Field

from math_ocr.config import Settings
from math_ocr.models import BBox, Region


class GeminiRegion(BaseModel):
    id: str = ""
    kind: str = "text"
    bbox: list[float] = Field(default_factory=lambda: [0, 0, 1, 1])
    text: str = ""
    confidence: float = 0.8
    needs_review: bool = False
    review_reason: str = ""
    question_number: str = ""
    option_label: str = ""
    options_layout: int | None = None


class GeminiOption(BaseModel):
    label: str = ""
    text: str = ""


class GeminiQuestion(BaseModel):
    number: str = ""
    stem: str = ""
    options: list[GeminiOption] = Field(default_factory=list)
    options_layout: int | None = None
    figure_ids: list[str] = Field(default_factory=list)
    needs_review: bool = False
    review_reason: str = ""
    section: str = ""


class GeminiPage(BaseModel):
    headers: list[str] = Field(default_factory=list)
    regions: list[GeminiRegion] = Field(default_factory=list)
    questions: list[GeminiQuestion] = Field(default_factory=list)
    notes: str = ""


PAGE_PROMPT = """Bạn là hệ thống OCR đề thi Toán tiếng Việt.
Hãy phân tích ảnh trang đề và trả JSON đúng schema.

Yêu cầu:
- Giữ nguyên tiếng Việt, không dịch, không giải bài.
- Công thức toán viết bằng LaTeX: nội dòng $...$, công thức riêng dòng $$...$$.
- Tách vùng: header, footer, text, question, options, formula, figure, table, chart.
- header/footer gồm tên trường, tiêu đề đề, môn, thời gian, mã đề, họ tên, SBD, số trang.
- Với bảng, biểu đồ, đồ thị, hình minh họa: chỉ khoanh vùng, kind=table|chart|figure, text để trống hoặc ghi chú ngắn.
- bbox dùng [x0, y0, x1, y1] chuẩn hóa 0..1, gốc trên-trái.
- Mỗi câu hỏi có stem và các đáp án A/B/C/D nếu là trắc nghiệm.
- options_layout = 4 nếu 4 đáp án ngắn cùng hàng; 2 nếu vừa; 1 nếu đáp án dài hoặc nhiều công thức.
- Nếu không chắc OCR, loại vùng, ranh giới hình, hoặc cách chia đáp án: needs_review=true và ghi review_reason.
- Không bịa nội dung không có trên ảnh.
"""

CROP_PROMPT = """OCR vùng ảnh đề Toán tiếng Việt.
Trả về đúng nội dung nhìn thấy.
- Giữ tiếng Việt.
- Công thức dùng LaTeX trong $...$ hoặc $$...$$.
- Không giải thích.
- Nếu là hình/bảng/đồ thị thì trả về đúng một dòng: [FIGURE]
"""


def _image_part_bytes(image: Image.Image) -> bytes:
    buf = BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def _extract_json(text: str) -> Any:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?", "", raw).strip()
        raw = re.sub(r"```$", "", raw).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, flags=re.S)
        if not match:
            raise
        return json.loads(match.group(0))


def _norm_bbox(values: list[float], width: int, height: int) -> BBox:
    if len(values) != 4:
        return BBox(0, 0, width, height)
    x0, y0, x1, y1 = [float(v) for v in values]
    # Gemini đôi khi trả [ymin, xmin, ymax, xmax] thang 0-1000.
    if max(x0, y0, x1, y1) > 1.5:
        if max(x0, y0, x1, y1) <= 1000 and y0 <= y1 and x0 <= x1 and y0 > x0:
            ymin, xmin, ymax, xmax = x0, y0, x1, y1
            x0, y0, x1, y1 = xmin / 1000.0, ymin / 1000.0, xmax / 1000.0, ymax / 1000.0
        elif max(x0, y0, x1, y1) <= 1000:
            x0, y0, x1, y1 = x0 / 1000.0, y0 / 1000.0, x1 / 1000.0, y1 / 1000.0
        else:
            return BBox(x0, y0, x1, y1).clamp(width, height)
    return BBox(x0 * width, y0 * height, x1 * width, y1 * height).clamp(width, height)


class GeminiOCR:
    def __init__(self, settings: Settings):
        if not settings.has_gemini:
            raise RuntimeError("Thiếu GEMINI_API_KEY")
        from google import genai

        self.settings = settings
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.models = (settings.gemini_model, *settings.gemini_fallback_models)

    def _generate(self, image: Image.Image, prompt: str, schema: type[BaseModel] | None) -> str:
        from google.genai import types

        last_error: Exception | None = None
        image_bytes = _image_part_bytes(image)
        for model in self.models:
            try:
                config_kwargs: dict[str, Any] = {
                    "temperature": 0.0,
                    "media_resolution": types.MediaResolution.MEDIA_RESOLUTION_HIGH,
                }
                if schema is not None:
                    config_kwargs["response_mime_type"] = "application/json"
                    config_kwargs["response_schema"] = schema
                response = self.client.models.generate_content(
                    model=model,
                    contents=[
                        types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(**config_kwargs),
                )
                text = (response.text or "").strip()
                if text:
                    return text
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                continue
        raise RuntimeError(f"Gemini OCR thất bại: {last_error}")

    def analyze_page(self, image: Image.Image, local_hint: str = "") -> GeminiPage:
        prompt = PAGE_PROMPT
        if local_hint.strip():
            prompt += "\nGợi ý text layer (có thể thiếu công thức):\n" + local_hint[:4000]
        raw = self._generate(image, prompt, GeminiPage)
        data = _extract_json(raw)
        return GeminiPage.model_validate(data)

    def ocr_crop(self, image: Image.Image) -> str:
        return self._generate(image, CROP_PROMPT, None).strip()


def merge_gemini_regions(
    page_no: int,
    image: Image.Image,
    local_regions: list[Region],
    gemini_page: GeminiPage,
) -> list[Region]:
    merged: list[Region] = []
    used_local: set[str] = set()
    rid = 1
    for item in gemini_page.regions:
        kind = item.kind if item.kind in {
            "header", "footer", "text", "question", "options", "formula", "figure", "table", "chart"
        } else "unknown"
        bbox = _norm_bbox(item.bbox, image.width, image.height)
        local_match = None
        best = 0.0
        for local in local_regions:
            score = bbox.iou(local.bbox)
            if score > best:
                best = score
                local_match = local
        if local_match and best >= 0.25:
            used_local.add(local_match.id)
            if kind in {"figure", "table", "chart"}:
                bbox = local_match.bbox
        text = item.text.strip()
        if not text and local_match and local_match.text:
            text = local_match.text
        merged.append(
            Region(
                id=item.id or f"p{page_no}_g{rid}",
                page=page_no,
                kind=kind,  # type: ignore[arg-type]
                bbox=bbox,
                text=text,
                confidence=float(item.confidence or 0.8),
                needs_review=bool(item.needs_review or item.confidence < 0.72),
                review_reason=item.review_reason,
                source="gemini",
            )
        )
        rid += 1

    gemini_figures = [r for r in merged if r.kind in {"figure", "table", "chart"}]
    for local in local_regions:
        if local.id in used_local:
            continue
        if local.kind in {"figure", "table", "chart"}:
            # Nếu Gemini đã khoanh hình/bảng, bỏ các vùng local còn sót để tránh chụp nhầm chữ.
            if gemini_figures:
                continue
            merged.append(local)
        elif local.text and not any(local.bbox.iou(r.bbox) > 0.4 for r in merged):
            merged.append(local)

    merged.sort(key=lambda r: (r.bbox.y0, r.bbox.x0))
    return merged
