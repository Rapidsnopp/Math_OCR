# Math OCR — PDF đề Toán → Word

Pipeline nhận file `.pdf` đề toán (có công thức), OCR theo số trang người dùng chọn, rồi xuất đề sang `.docx`.

## Tính năng

1. Người dùng chọn số trang cần OCR.
2. Tự khoanh vùng chữ / công thức để OCR (PyMuPDF layout + thị giác máy; có Gemini API thì gửi ảnh trang/vùng lên Gemini).
3. Bảng, biểu đồ, đồ thị, hình minh họa được chụp lại và chèn đúng vị trí trong file Word.
4. Câu hỏi căn lề trái.
5. Có thể bỏ phần tiêu đề đề (tên trường, môn, mã đề, họ tên, số trang...).
6. Đáp án tự xếp 4 / 2 / 1 đáp án mỗi dòng tùy độ dài và công thức.
7. Những chỗ chưa rõ được đưa ra để người dùng chốt trước khi xuất Word.

## Cài đặt

```powershell
cd F:\NMAI\Math_OCR
python -m pip install -r requirements.txt
copy .env.example .env
```

Mở `.env` và điền `GEMINI_API_KEY` nếu muốn OCR công thức bằng Gemini. Không có key, pipeline vẫn chạy với text layer của PDF và nhận diện vùng cục bộ.

## Chạy giao diện

```powershell
python app.py
```

Mở địa chỉ Gradio hiện ra, tải PDF, chọn số trang OCR, bấm **Phân tích / OCR**, chốt các mục chưa rõ, rồi **Xuất file Word**.

## Chạy dòng lệnh

```powershell
python -m math_ocr samples\de_toan_mau.pdf --pages 1
```

Thêm `--yes` nếu muốn chấp nhận mọi đề xuất mà không hỏi lại. Thêm `--keep-headers` nếu muốn giữ tiêu đề đề.

Tạo PDF mẫu:

```powershell
python scripts\make_sample_pdf.py
```

## Kết quả

Mỗi lần chạy tạo thư mục `output/<job_id>/` gồm:

- ảnh từng trang và ảnh overlay vùng nhận diện
- ảnh cắt bảng / hình / đồ thị
- `job.json`
- file `.docx`

## Gợi ý model Gemini

- Mặc định: `gemini-helium`
- OCR khó / scan mờ: `gemini-4-neon`
- Có thể đổi trong `.env` hoặc trên giao diện.
