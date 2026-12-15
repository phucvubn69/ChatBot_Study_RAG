"""Đọc & trích xuất văn bản từ file DOCX (python-docx), giữ cấu trúc theo Heading."""
from typing import Dict, List

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from chunking import normalize_text


def _is_heading(par: Paragraph) -> bool:
    try:
        name = (par.style.name or "").lower()
    except Exception:
        return False
    return name.startswith(("heading", "title", "tiêu đề"))


def read_docx(path: str) -> List[Dict]:
    """Trả về danh sách mục theo Heading: [{"section", "page": None, "text"}]."""
    doc = Document(path)
    sections: List[Dict] = []
    current = {"section": "Nội dung", "lines": []}

    def flush():
        text = normalize_text("\n".join(current["lines"]))
        if text:
            sections.append({"section": current["section"], "page": None, "text": text})

    for child in doc.element.body.iterchildren():      # giữ đúng thứ tự đoạn văn / bảng
        if child.tag.endswith("}p"):
            par = Paragraph(child, doc)
            txt = par.text.strip()
            if not txt:
                continue
            if _is_heading(par):
                flush()
                current = {"section": txt, "lines": [txt]}
            else:
                current["lines"].append(txt)
        elif child.tag.endswith("}tbl"):
            for row in Table(child, doc).rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    current["lines"].append(" | ".join(cells))
    flush()

    if not sections:
        raise ValueError("Không trích xuất được văn bản từ file DOCX (file rỗng).")
    return sections


if __name__ == "__main__":
    import sys
    for s in read_docx(sys.argv[1])[:3]:
        print(f"--- {s['section']} ---\n{s['text'][:300]}\n")
