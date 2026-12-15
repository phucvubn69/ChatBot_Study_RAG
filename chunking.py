"""Tiền xử lý văn bản: chuẩn hoá -> loại header/footer -> chia nhỏ (chunking).

Tương ứng báo cáo: mục 1.2.3, 2.1.1 (phân cấp tài liệu > mục > đoạn), 2.1.2.
"""
import re
import unicodedata
from collections import Counter
from typing import Dict, List

from config import CHUNK_OVERLAP, CHUNK_SIZE

try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except ImportError:  # pragma: no cover
    RecursiveCharacterTextSplitter = None


# ------------------------------------------------------------------ chuẩn hoá
def normalize_text(text: str) -> str:
    """Chuẩn hoá mã hoá (Unicode NFC), bỏ ký tự rác, khoảng trắng/xuống dòng dư, số trang."""
    text = unicodedata.normalize("NFC", text)                 # chuẩn hoá mã hoá tiếng Việt
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)   # ký tự điều khiển
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    text = re.sub(r"-\n(?=\w)", "", text)                     # từ bị gạch nối cuối dòng
    text = re.sub(r"[ \t]+", " ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if not re.fullmatch(r"[-–—\s]*(trang\s*)?\d{1,4}([/\s]\d{1,4})?[-–—\s]*", ln, re.I)]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def remove_header_footer(pages: List[str], min_pages: int = 3, ratio: float = 0.5) -> List[str]:
    """Loại các dòng lặp lại ở đầu/cuối trên >= 50% số trang (header/footer)."""
    if len(pages) < min_pages:
        return pages
    counter: Counter = Counter()
    for p in pages:
        lines = [ln for ln in p.split("\n") if ln.strip()]
        counter.update(set(lines[:2] + lines[-2:]))
    repeated = {ln for ln, c in counter.items() if c >= max(2, ratio * len(pages))}
    if not repeated:
        return pages
    return ["\n".join(ln for ln in p.split("\n") if ln not in repeated) for p in pages]


# ------------------------------------------------------------------ chunking
def _fallback_split(text: str, size: int, overlap: int) -> List[str]:
    out, start = [], 0
    while start < len(text):
        out.append(text[start:start + size])
        start += max(size - overlap, 1)
    return out


def split_text(text: str) -> List[str]:
    """Chia văn bản thành các chunk có gối lặp (overlap) để không đứt mạch ngữ cảnh."""
    if RecursiveCharacterTextSplitter is not None:
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
            separators=["\n\n", "\n", ". ", "; ", ", ", " ", ""],
        )
        return splitter.split_text(text)
    return _fallback_split(text, CHUNK_SIZE, CHUNK_OVERLAP)


def create_chunks(sections: List[Dict], source: str) -> List[Dict]:
    """Mô hình 3 lớp: Tài liệu (source) -> Mục (section) -> Đoạn (chunk).

    sections: [{"section": str, "page": int|None, "text": str}]
    Trả về:   [{"text", "source", "section", "page"}]
    """
    chunks = []
    for sec in sections:
        for piece in split_text(sec["text"]):
            piece = piece.strip()
            if len(piece) >= 30:        # bỏ đoạn quá ngắn, không mang ngữ nghĩa
                chunks.append({
                    "text": piece,
                    "source": source,
                    "section": sec.get("section"),
                    "page": sec.get("page"),
                })
    if not chunks:
        raise ValueError("Tài liệu không có nội dung văn bản đủ dài để lập chỉ mục.")
    return chunks
