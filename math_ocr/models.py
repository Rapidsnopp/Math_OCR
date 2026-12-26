from __future__ import annotations

from dataclasses import asdict, dataclass
from dataclasses import field as dc_field
from typing import Any, Literal


RegionKind = Literal[
    "header",
    "footer",
    "text",
    "question",
    "options",
    "formula",
    "figure",
    "table",
    "chart",
    "unknown",
]


@dataclass
class BBox:
    x0: float
    y0: float
    x1: float
    y1: float

    def clamp(self, width: float, height: float) -> "BBox":
        return BBox(
            x0=max(0.0, min(self.x0, width)),
            y0=max(0.0, min(self.y0, height)),
            x1=max(0.0, min(self.x1, width)),
            y1=max(0.0, min(self.y1, height)),
        )

    def pad(self, px: float, width: float, height: float) -> "BBox":
        return BBox(self.x0 - px, self.y0 - px, self.x1 + px, self.y1 + px).clamp(
            width, height
        )

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def area(self) -> float:
        return self.width * self.height

    def as_int(self) -> tuple[int, int, int, int]:
        return (int(self.x0), int(self.y0), int(self.x1), int(self.y1))

    def iou(self, other: "BBox") -> float:
        ix0, iy0 = max(self.x0, other.x0), max(self.y0, other.y0)
        ix1, iy1 = min(self.x1, other.x1), min(self.y1, other.y1)
        inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
        union = self.area + other.area - inter
        return inter / union if union else 0.0

    def to_dict(self) -> dict[str, float]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BBox":
        return cls(
            float(data["x0"]),
            float(data["y0"]),
            float(data["x1"]),
            float(data["y1"]),
        )


@dataclass
class Region:
    id: str
    page: int
    kind: RegionKind
    bbox: BBox
    text: str = ""
    confidence: float = 1.0
    image_path: str | None = None
    needs_review: bool = False
    review_reason: str = ""
    source: str = "local"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["bbox"] = self.bbox.to_dict()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Region":
        payload = dict(data)
        payload["bbox"] = BBox.from_dict(payload["bbox"])
        return cls(**payload)


@dataclass
class Option:
    label: str
    text: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Option":
        return cls(label=str(data.get("label", "")), text=str(data.get("text", "")))


@dataclass
class FigureRef:
    region_id: str
    image_path: str
    caption: str = ""
    kind: str = "figure"

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FigureRef":
        return cls(
            region_id=str(data.get("region_id", "")),
            image_path=str(data.get("image_path", "")),
            caption=str(data.get("caption", "")),
            kind=str(data.get("kind", "figure")),
        )


@dataclass
class Question:
    id: str
    number: str
    stem: str
    options: list[Option] = dc_field(default_factory=list)
    figures: list[FigureRef] = dc_field(default_factory=list)
    options_layout: int = 4
    page: int = 1
    section: str = ""
    needs_review: bool = False
    review_notes: list[str] = dc_field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "number": self.number,
            "stem": self.stem,
            "options": [o.to_dict() for o in self.options],
            "figures": [f.to_dict() for f in self.figures],
            "options_layout": self.options_layout,
            "page": self.page,
            "section": self.section,
            "needs_review": self.needs_review,
            "review_notes": list(self.review_notes),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Question":
        return cls(
            id=str(data["id"]),
            number=str(data.get("number", "")),
            stem=str(data.get("stem", "")),
            options=[Option.from_dict(o) for o in data.get("options", [])],
            figures=[FigureRef.from_dict(f) for f in data.get("figures", [])],
            options_layout=int(data.get("options_layout") or 4),
            page=int(data.get("page") or 1),
            section=str(data.get("section", "")),
            needs_review=bool(data.get("needs_review")),
            review_notes=list(data.get("review_notes") or []),
        )


@dataclass
class ReviewItem:
    id: str
    kind: str
    page: int
    reason: str
    proposed: str
    image_path: str | None = None
    question_id: str | None = None
    region_id: str | None = None
    field: str = "text"
    choices: list[str] = dc_field(default_factory=list)
    resolved: bool = False
    decision: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReviewItem":
        return cls(
            id=str(data["id"]),
            kind=str(data.get("kind", "text")),
            page=int(data.get("page") or 1),
            reason=str(data.get("reason", "")),
            proposed=str(data.get("proposed", "")),
            image_path=data.get("image_path"),
            question_id=data.get("question_id"),
            region_id=data.get("region_id"),
            field=str(data.get("field", "text")),
            choices=list(data.get("choices") or []),
            resolved=bool(data.get("resolved")),
            decision=str(data.get("decision", "")),
        )


@dataclass
class PageResult:
    page: int
    image_path: str
    overlay_path: str
    width: int
    height: int
    has_text_layer: bool
    regions: list[Region] = dc_field(default_factory=list)
    raw_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "image_path": self.image_path,
            "overlay_path": self.overlay_path,
            "width": self.width,
            "height": self.height,
            "has_text_layer": self.has_text_layer,
            "regions": [r.to_dict() for r in self.regions],
            "raw_text": self.raw_text,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PageResult":
        return cls(
            page=int(data["page"]),
            image_path=str(data["image_path"]),
            overlay_path=str(data["overlay_path"]),
            width=int(data["width"]),
            height=int(data["height"]),
            has_text_layer=bool(data.get("has_text_layer")),
            regions=[Region.from_dict(r) for r in data.get("regions", [])],
            raw_text=str(data.get("raw_text", "")),
        )


@dataclass
class ExamJob:
    job_id: str
    pdf_path: str
    work_dir: str
    page_count: int
    pages_ocr: int
    skip_headers: bool
    used_gemini: bool
    pages: list[PageResult] = dc_field(default_factory=list)
    questions: list[Question] = dc_field(default_factory=list)
    skipped_headers: list[str] = dc_field(default_factory=list)
    review_items: list[ReviewItem] = dc_field(default_factory=list)
    warnings: list[str] = dc_field(default_factory=list)
    docx_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "pdf_path": self.pdf_path,
            "work_dir": self.work_dir,
            "page_count": self.page_count,
            "pages_ocr": self.pages_ocr,
            "skip_headers": self.skip_headers,
            "used_gemini": self.used_gemini,
            "pages": [p.to_dict() for p in self.pages],
            "questions": [q.to_dict() for q in self.questions],
            "skipped_headers": list(self.skipped_headers),
            "review_items": [r.to_dict() for r in self.review_items],
            "warnings": list(self.warnings),
            "docx_path": self.docx_path,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ExamJob":
        return cls(
            job_id=str(data["job_id"]),
            pdf_path=str(data["pdf_path"]),
            work_dir=str(data["work_dir"]),
            page_count=int(data["page_count"]),
            pages_ocr=int(data["pages_ocr"]),
            skip_headers=bool(data.get("skip_headers", True)),
            used_gemini=bool(data.get("used_gemini")),
            pages=[PageResult.from_dict(p) for p in data.get("pages", [])],
            questions=[Question.from_dict(q) for q in data.get("questions", [])],
            skipped_headers=list(data.get("skipped_headers") or []),
            review_items=[ReviewItem.from_dict(r) for r in data.get("review_items", [])],
            warnings=list(data.get("warnings") or []),
            docx_path=data.get("docx_path"),
        )
