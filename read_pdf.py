"""Đọc & trích xuất văn bản từ file PDF (PyPDF2)."""
from typing import Dict, List

try:
    from PyPDF2 import PdfReader
except ImportError:  # PyPDF2 đã được thay bằng pypdf
    from pypdf import PdfReader

from chunking import normalize_text, remove_header_footer


def read_pdf(path: str) -> List[Dict]:
    """Trả về danh sách mục theo từng trang: [{"section", "page", "text"}]."""
    reader = PdfReader(path)
    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception:
            raise ValueError("PDF bị khoá mật khẩu, không thể đọc.")

    raw_pages = [normalize_text(p.extract_text() or "") for p in reader.pages]
    raw_pages = remove_header_footer(raw_pages)

    sections = [
        {"section": f"Trang {i}", "page": i, "text": text}
        for i, text in enumerate(raw_pages, start=1) if text.strip()
    ]
    if not sections:
        raise ValueError("Không trích xuất được văn bản (PDF dạng ảnh/scan chưa được hỗ trợ).")
    return sections


if __name__ == "__main__":
    import sys
    for s in read_pdf(sys.argv[1])[:3]:
        print(f"--- {s['section']} ---\n{s['text'][:300]}\n")
