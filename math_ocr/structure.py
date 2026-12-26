from __future__ import annotations

import re
from typing import Iterable

from math_ocr.models import FigureRef, Option, Question, Region, ReviewItem

QUESTION_RE = re.compile(
    r"^(?:Câu|CÂU|Question|Bài)\s*(\d+)\s*[\.\:\)\-]?\s*",
    re.IGNORECASE,
)
SECTION_RE = re.compile(
    r"^(PHẦN|Phần)\s+[IVXLC\d]+[\.\:]?\s*",
    re.IGNORECASE,
)
OPTION_SPLIT_RE = re.compile(r"(?:(?<=^)|(?<=\s)|(?<=\n))([A-D])[\.\)\:]\s+")
CARET_RE = re.compile(r"([A-Za-z0-9\)])\^(\d+)")
HEADER_KEYWORDS = [
    "sở giáo dục",
    "phòng giáo dục",
    "trường thpt",
    "trường thcs",
    "đề thi",
    "đề kiểm tra",
    "đề chính thức",
    "đề tham khảo",
    "môn toán",
    "môn: toán",
    "thời gian làm bài",
    "thời gian:",
    "mã đề",
    "họ và tên",
    "họ, tên",
    "số báo danh",
    "sbd",
    "kỳ thi",
    "năm học",
    "không mở tài liệu",
    "thí sinh không được",
    "chữ ký",
    "giám thị",
]


def normalize_space(text: str) -> str:
    text = text.replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def promote_plain_math(text: str) -> str:
    """Đổi mũ dạng x^2 trong text layer thành LaTeX để xuất Word Equation."""
    if not text or "$" in text:
        return text
    return CARET_RE.sub(lambda m: f"${m.group(1)}^{{{m.group(2)}}}$", text)


def strip_latex(text: str) -> str:
    text = re.sub(r"\$\$[^$]+\$\$", " ", text)
    text = re.sub(r"\$[^$]+\$", " ", text)
    text = re.sub(r"\\[a-zA-Z]+", " ", text)
    text = re.sub(r"[{}]", "", text)
    return normalize_space(text)


def is_header_text(text: str) -> bool:
    lowered = normalize_space(text).lower()
    if not lowered:
        return False
    if len(lowered) <= 80 and any(key in lowered for key in HEADER_KEYWORDS):
        return True
    if re.fullmatch(r"(trang\s*)?\d+(\s*/\s*\d+)?", lowered):
        return True
    return False


def is_section_text(text: str) -> bool:
    return bool(SECTION_RE.match(normalize_space(text)))


def split_options(text: str) -> tuple[str, list[Option]]:
    text = normalize_space(text)
    matches = list(OPTION_SPLIT_RE.finditer(text))
    if len(matches) < 2:
        return text, []
    stem = text[: matches[0].start()].strip()
    options: list[Option] = []
    for i, match in enumerate(matches):
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        label = match.group(1).upper()
        body = text[start:end].strip(" \n;.")
        if body:
            options.append(Option(label=label, text=body))
    labels = [o.label for o in options]
    if labels != sorted(labels) or len(set(labels)) != len(labels):
        return text, []
    return stem, options


def choose_options_layout(options: list[Option]) -> tuple[int, bool, str]:
    if not options:
        return 1, False, ""
    plains = [strip_latex(o.text) for o in options]
    lengths = [len(p) for p in plains]
    max_len = max(lengths)
    avg_len = sum(lengths) / len(lengths)
    heavy_math = any(
        token in o.text
        for o in options
        for token in ("$$", "\\frac", "\\begin", "\\sqrt", "\\int", "\\sum")
    )
    if heavy_math or max_len >= 46 or avg_len >= 36:
        uncertain = 36 <= max_len < 52
        return 1, uncertain, "Đáp án dài hoặc chứa công thức lớn nên xếp 1 đáp án / dòng."
    if max_len >= 20 or avg_len >= 16:
        uncertain = 18 <= max_len <= 24
        return 2, uncertain, "Đáp án độ dài trung bình nên xếp 2 đáp án / dòng."
    return 4, False, ""


def parse_questions_from_text(
    text: str,
    page: int,
    start_index: int = 1,
) -> tuple[list[Question], list[str], str]:
    text = text.replace("\r", "")
    lines = [ln.rstrip() for ln in text.split("\n")]
    headers: list[str] = []
    questions: list[Question] = []
    current: Question | None = None
    buffer: list[str] = []
    leftover: list[str] = []
    section = ""

    def flush_buffer() -> None:
        nonlocal current, buffer
        if current is None:
            leftover.extend(buffer)
            buffer = []
            return
        block = normalize_space("\n".join(buffer))
        stem, options = split_options(block)
        if options:
            if stem:
                current.stem = normalize_space((current.stem + "\n" + stem).strip())
            current.options = options
        elif block:
            current.stem = normalize_space((current.stem + "\n" + block).strip())
        current.stem = promote_plain_math(current.stem)
        current.options = [
            Option(label=o.label, text=promote_plain_math(o.text)) for o in current.options
        ]
        buffer = []

    for line in lines:
        stripped = line.strip()
        if not stripped:
            if current is not None:
                buffer.append("")
            continue
        if is_header_text(stripped) and current is None:
            headers.append(stripped)
            continue
        if is_section_text(stripped):
            flush_buffer()
            section = stripped
            continue
        qmatch = QUESTION_RE.match(stripped)
        if qmatch:
            flush_buffer()
            if current is not None:
                questions.append(current)
            number = qmatch.group(1)
            rest = stripped[qmatch.end() :].strip()
            current = Question(
                id=f"q{start_index + len(questions)}",
                number=number,
                stem=rest,
                page=page,
                section=section,
            )
            buffer = []
            continue
        if current is None:
            leftover.append(stripped)
        else:
            buffer.append(stripped)

    flush_buffer()
    if current is not None:
        questions.append(current)

    for question in questions:
        if question.options:
            layout, uncertain, reason = choose_options_layout(question.options)
            question.options_layout = layout
            if uncertain:
                question.needs_review = True
                question.review_notes.append(reason)
        elif re.search(r"\b[A-D][\.\)]\s+", question.stem):
            stem, options = split_options(question.stem)
            if options:
                question.stem = stem
                question.options = options
                layout, uncertain, reason = choose_options_layout(options)
                question.options_layout = layout
                if uncertain:
                    question.needs_review = True
                    question.review_notes.append(reason)
    return questions, headers, normalize_space("\n".join(leftover))


def _region_question_number(region: Region) -> str | None:
    text = (region.text or "").strip()
    match = QUESTION_RE.match(text)
    if match:
        return match.group(1)
    return None


def _question_anchors(
    questions: list[Question], regions: list[Region]
) -> list[tuple[Question, int, float]]:
    """Match each question to the next unused 'Câu N' region, in reading order."""
    unused = [
        region
        for region in sorted(regions, key=lambda r: (r.page, r.bbox.y0, r.bbox.x0))
        if _region_question_number(region)
    ]
    anchors: list[tuple[Question, int, float]] = []
    for question in questions:
        found: Region | None = None
        for i, region in enumerate(unused):
            if region.page < question.page:
                continue
            if region.page > question.page:
                break
            if _region_question_number(region) == str(question.number):
                found = unused.pop(i)
                break
        if found is not None:
            anchors.append((question, found.page, found.bbox.y0))
        else:
            anchors.append((question, question.page, -1.0))
    return anchors


def attach_figures(questions: list[Question], regions: list[Region]) -> None:
    figures = [r for r in regions if r.kind in {"figure", "table", "chart"} and r.image_path]
    if not questions or not figures:
        return
    anchors = _question_anchors(questions, regions)

    for fig in figures:
        owner = questions[0]
        for question, page, y in anchors:
            if y < 0:
                continue
            # Dùng đáy hình: bbox bảng đôi khi cao hơn dòng "Câu N" vài pixel.
            starts_before = page < fig.page or (page == fig.page and y <= fig.bbox.y1 + 8)
            if starts_before:
                owner = question
        owner.figures.append(
            FigureRef(
                region_id=fig.id,
                image_path=fig.image_path or "",
                caption="",
                kind=fig.kind,
            )
        )


def merge_page_continuations(questions: list[Question]) -> list[Question]:
    """Ghép đoạn câu hỏi bị cắt sang trang sau vào câu trước đó."""
    if not questions:
        return questions
    merged: list[Question] = [questions[0]]
    for question in questions[1:]:
        prev = merged[-1]
        stem = (question.stem or "").strip()
        looks_like_new = bool(QUESTION_RE.match(stem) or stem.lower().startswith("câu "))
        plausible_number = str(question.number).isdigit() and 1 <= int(question.number) <= 12
        continuation = (
            question.page > prev.page
            and not question.options
            and not question.section
            and not looks_like_new
            and not plausible_number
        )
        if continuation:
            prev.stem = normalize_space((prev.stem + " " + stem).strip())
            prev.figures.extend(question.figures)
            if question.review_notes:
                prev.review_notes.extend(question.review_notes)
            continue
        merged.append(question)
    return merged


def collect_review_items(
    questions: list[Question],
    regions: list[Region],
    leftover_headers: Iterable[str],
    skip_headers: bool,
) -> list[ReviewItem]:
    items: list[ReviewItem] = []
    idx = 1

    def add(**kwargs) -> None:
        nonlocal idx
        items.append(ReviewItem(id=f"rv{idx}", **kwargs))
        idx += 1

    for region in regions:
        if region.kind in {"figure", "table", "chart"} and region.needs_review:
            add(
                kind="figure",
                page=region.page,
                reason=region.review_reason or "Cần xác nhận vùng hình / bảng / đồ thị.",
                proposed=region.kind,
                image_path=region.image_path,
                region_id=region.id,
                field="kind",
                choices=["figure", "table", "chart", "text"],
            )
        elif region.kind in {"text", "question", "options", "formula"} and (
            region.needs_review or region.confidence < 0.7 or not region.text.strip()
        ):
            add(
                kind="ocr",
                page=region.page,
                reason=region.review_reason
                or ("Không đọc được chữ trong vùng này." if not region.text.strip() else "OCR chưa chắc chắn."),
                proposed=region.text,
                image_path=region.image_path,
                region_id=region.id,
                field="text",
            )
        elif region.kind == "header" and not skip_headers:
            add(
                kind="header",
                page=region.page,
                reason="Phát hiện tiêu đề đề. Chọn giữ hoặc bỏ.",
                proposed=region.text,
                image_path=region.image_path,
                region_id=region.id,
                field="keep_header",
                choices=["bỏ", "giữ"],
            )

    if not skip_headers:
        for header in leftover_headers:
            add(
                kind="header",
                page=1,
                reason="Dòng giống tiêu đề đề. Chọn giữ hoặc bỏ.",
                proposed=header,
                field="keep_header",
                choices=["bỏ", "giữ"],
            )

    groups: list[list[Question]] = []
    current_group: list[Question] = []
    current_section = None
    for question in questions:
        section_key = question.section or current_section
        if current_group and section_key != current_section and question.section:
            groups.append(current_group)
            current_group = []
        if question.section:
            current_section = question.section
        current_group.append(question)
    if current_group:
        groups.append(current_group)
    for group in groups:
        numbers = [q.number for q in group if str(q.number).isdigit()]
        if len(numbers) < 2:
            continue
        expected = list(range(int(numbers[0]), int(numbers[0]) + len(numbers)))
        actual = [int(n) for n in numbers]
        if actual != expected:
            add(
                kind="numbering",
                page=group[0].page,
                reason="Thứ tự số câu bị nhảy hoặc trùng trong cùng một phần. Hãy kiểm tra lại.",
                proposed=", ".join(numbers),
                field="numbering",
            )

    for question in questions:
        if question.needs_review or question.review_notes:
            add(
                kind="question",
                page=question.page,
                reason="; ".join(question.review_notes) or "Cần chốt nội dung câu hỏi.",
                proposed=_question_preview(question),
                question_id=question.id,
                field="question",
                image_path=question.figures[0].image_path if question.figures else None,
            )
        if question.options and len(question.options) not in {2, 3, 4, 5}:
            add(
                kind="options",
                page=question.page,
                reason=f"Câu {question.number} có {len(question.options)} đáp án, cần chốt lại.",
                proposed=_question_preview(question),
                question_id=question.id,
                field="question",
            )
        if question.options:
            layout, uncertain, reason = choose_options_layout(question.options)
            if uncertain or layout != question.options_layout:
                add(
                    kind="layout",
                    page=question.page,
                    reason=reason or f"Cần chốt cách xếp đáp án câu {question.number}.",
                    proposed=str(question.options_layout),
                    question_id=question.id,
                    field="options_layout",
                    choices=["4", "2", "1"],
                )
        if not question.stem.strip():
            add(
                kind="question",
                page=question.page,
                reason=f"Câu {question.number} chưa có nội dung.",
                proposed="",
                question_id=question.id,
                field="question",
            )
    return items


def _question_preview(question: Question) -> str:
    lines = [f"Câu {question.number}. {question.stem}".strip()]
    for option in question.options:
        lines.append(f"{option.label}. {option.text}")
    return "\n".join(lines)


def apply_question_text(question: Question, text: str) -> None:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return
    first = lines[0]
    match = QUESTION_RE.match(first)
    if match:
        question.number = match.group(1)
        first = first[match.end() :].strip()
    body = "\n".join([first, *lines[1:]])
    stem, options = split_options(body)
    question.stem = stem or first
    if options:
        question.options = options
        layout, _, _ = choose_options_layout(options)
        question.options_layout = layout
