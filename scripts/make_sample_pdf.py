from __future__ import annotations

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples" / "de_toan_mau.pdf"
FONT_CANDIDATES = [
    Path(r"C:\Windows\Fonts\times.ttf"),
    Path(r"C:\Windows\Fonts\timesbd.ttf"),
    Path(r"C:\Windows\Fonts\arial.ttf"),
]


def _register_font() -> str:
    for path in FONT_CANDIDATES:
        if path.exists():
            pdfmetrics.registerFont(TTFont("ExamFont", str(path)))
            return "ExamFont"
    return "Times-Roman"


def build_sample(path: Path = OUT) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    font = _register_font()
    c = canvas.Canvas(str(path), pagesize=A4)
    width, height = A4

    def header():
        c.setFont(font, 11)
        c.drawCentredString(width / 2, height - 40, "SỞ GIÁO DỤC VÀ ĐÀO TẠO")
        c.drawCentredString(width / 2, height - 56, "ĐỀ KIỂM TRA MÔN TOÁN")
        c.drawCentredString(width / 2, height - 72, "Thời gian làm bài: 90 phút     Mã đề: 101")
        c.line(50, height - 82, width - 50, height - 82)

    header()
    y = height - 110
    c.setFont(font, 13)
    c.drawString(50, y, "Câu 1. Cho hàm số y = x^2 + 1. Giá trị của y khi x = 2 là")
    y -= 24
    c.drawString(70, y, "A. 3          B. 4          C. 5          D. 6")

    y -= 40
    c.drawString(50, y, "Câu 2. Nghiệm của phương trình 2x + 3 = 7 là")
    y -= 22
    c.drawString(70, y, "A. x = 1")
    y -= 20
    c.drawString(70, y, "B. x = 2")
    y -= 20
    c.drawString(70, y, "C. x = 3")
    y -= 20
    c.drawString(70, y, "D. x = 4")

    y -= 40
    c.drawString(50, y, "Câu 3. Quan sát đồ thị dưới đây và chọn khẳng định đúng.")
    # simple axes + line as illustration
    gx, gy, gw, gh = 80, y - 180, 260, 150
    c.rect(gx, gy, gw, gh, stroke=1, fill=0)
    c.line(gx + 20, gy + 20, gx + 20, gy + gh - 15)
    c.line(gx + 20, gy + 20, gx + gw - 15, gy + 20)
    c.line(gx + 20, gy + 20, gx + gw - 30, gy + gh - 30)
    c.drawString(gx + gw - 28, gy + 8, "x")
    c.drawString(gx + 8, gy + gh - 18, "y")
    y = gy - 28
    c.drawString(70, y, "A. Hàm số đồng biến trên R")
    y -= 20
    c.drawString(70, y, "B. Hàm số nghịch biến trên R")
    y -= 20
    c.drawString(70, y, "C. Đồ thị là một parabol")
    y -= 20
    c.drawString(70, y, "D. Đồ thị cắt trục tung tại điểm có tung độ âm")

    y -= 40
    c.drawString(50, y, "Câu 4. Cho bảng giá trị sau:")
    y -= 20
    table_top = y
    rows = [("x", "1", "2", "3"), ("y", "2", "4", "6")]
    col_w, row_h = 50, 22
    for r, row in enumerate(rows):
        for col, value in enumerate(row):
            c.rect(70 + col * col_w, table_top - (r + 1) * row_h, col_w, row_h, stroke=1, fill=0)
            c.drawCentredString(70 + col * col_w + col_w / 2, table_top - (r + 1) * row_h + 6, value)
    y = table_top - 70
    c.drawString(70, y, "A. y = x     B. y = 2x     C. y = x + 1     D. y = x^2")

    c.setFont(font, 10)
    c.drawCentredString(width / 2, 30, "Trang 1/1")
    c.save()
    return path


if __name__ == "__main__":
    print(build_sample())
