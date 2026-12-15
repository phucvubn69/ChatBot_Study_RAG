"""Xử lý tài liệu học tập (PDF & DOCX): trích xuất, làm sạch, phát hiện lỗi/scan và chia đoạn.

Tuân thủ hợp đồng kiến trúc trong ARCHITECTURE_CONTRACT.md (mục 5.2).
Ưu tiên PyMuPDF (fitz) khi đọc PDF để bảo toàn dấu tiếng Việt và tự động kế thừa cấu trúc Phần/Chương/Mục.
"""
from __future__ import annotations

import math
import os
import re
import unicodedata
import zipfile
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

try:
    import config
except ImportError:  # pragma: no cover
    from .. import config  # type: ignore[no-redef]

try:
    from PyPDF2 import PdfReader
    from PyPDF2.errors import FileNotDecryptedError, PdfReadError
except ImportError:  # pragma: no cover
    from pypdf import PdfReader  # type: ignore[import-not-found]
    from pypdf.errors import FileNotDecryptedError, PdfReadError  # type: ignore[import-not-found]

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table
from docx.text.paragraph import Paragraph

try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except ImportError:  # pragma: no cover
    RecursiveCharacterTextSplitter = None  # type: ignore[assignment,misc]


# ==============================================================================
# Hệ thống ngoại lệ xử lý tài liệu
# ==============================================================================
class DocumentProcessingError(ValueError):
    """Lỗi nền khi trích xuất hoặc tiền xử lý tài liệu."""


class UnsupportedFormatError(DocumentProcessingError):
    """Định dạng file không được hỗ trợ (chỉ chấp nhận .pdf và .docx)."""


class CorruptedFileError(DocumentProcessingError):
    """File bị hỏng, cắt cụt hoặc không đúng định dạng nội bộ."""


class EncryptedFileError(DocumentProcessingError):
    """File PDF bị khoá mật khẩu và không thể giải mã."""


class ScannedPDFError(DocumentProcessingError):
    """File PDF dạng ảnh/scan không chứa đủ lớp văn bản có nghĩa."""


class EmptyDocumentError(DocumentProcessingError):
    """Tài liệu không có trang hoặc không chứa đủ văn bản có nghĩa để lập chỉ mục."""


# ==============================================================================
# Tiền xử lý & Chuẩn hoá văn bản tiếng Việt
# ==============================================================================
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ZERO_WIDTH_RE = re.compile(r"[\u00ad\u200b\u200c\u200d\ufeff]")
_HYPHEN_BREAK_RE = re.compile(r"(?<=\w)-\n(?=\w)")
_PAGE_NUMBER_LINE_RE = re.compile(
    r"[-–—\s]*(?:trang\s*|page\s*)?\d{1,4}(?:\s*[/]\s*\d{1,4})?[-–—\s]*",
    re.IGNORECASE,
)
_HEADING_LEVEL_RE = re.compile(r"^(?:heading|tiêu\s*đề)\s*(\d+)?$", re.IGNORECASE)
_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

_PDF_MAJOR_HEADING_RE = re.compile(
    r"^(?:PHẦN|CHƯƠNG)\s+(?:\d+|[IVXLCDM]+)\b[^\n]{0,120}$",
    re.IGNORECASE,
)
_PDF_SUB_HEADING_RE = re.compile(
    r"^\d+\.\d+(?:\.\d+)?\.?\s+[A-Za-zÀ-ỹĐđ][^\n]{1,120}$",
)


def normalize_text(text: str) -> str:
    """Chuẩn hoá Unicode NFC, bỏ ký tự điều khiển, nối từ gạch nối cuối dòng,
    lọc dòng số trang đứng riêng, chuẩn hoá khoảng trắng/xuống dòng.
    """
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = unicodedata.normalize("NFC", text)
    text = _CONTROL_CHARS_RE.sub(" ", text)
    text = _ZERO_WIDTH_RE.sub("", text)
    text = text.replace("\u00a0", " ")
    text = _HYPHEN_BREAK_RE.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if not _PAGE_NUMBER_LINE_RE.fullmatch(ln)]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def remove_header_footer(
    pages: List[str],
    min_pages: int = 3,
    ratio: float = 0.5,
) -> List[str]:
    """Loại các dòng lặp lại ở đầu/cuối trên >= ratio số trang."""
    if len(pages) < min_pages:
        return list(pages)

    counter: Counter[str] = Counter()
    for page_text in pages:
        lines = [ln.strip() for ln in page_text.split("\n") if ln.strip()]
        if not lines:
            continue
        candidates = set(lines[:2] + lines[-2:])
        counter.update(candidates)

    threshold = max(2, ratio * len(pages))
    repeated = {ln for ln, count in counter.items() if count >= threshold}
    if not repeated:
        return list(pages)

    cleaned: List[str] = []
    for page_text in pages:
        kept = [ln for ln in page_text.split("\n") if ln.strip() not in repeated]
        cleaned.append(re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip())
    return cleaned


def _fallback_split(text: str, size: int, overlap: int) -> List[str]:
    """Bộ chia đoạn dự phòng thuần Python khi langchain_text_splitters không khả dụng."""
    if not text:
        return []
    if len(text) <= size:
        return [text]
    step = max(size - overlap, 1)
    chunks: List[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = start + size
        chunks.append(text[start:end])
        if end >= length:
            break
        start += step
    return chunks


def _get_heading_level(par: Paragraph) -> Optional[int]:
    """Xác định cấp tiêu đề của đoạn văn DOCX (0 = Title, 1..9 = Heading 1..9, None = đoạn thường)."""
    try:
        style_name = (par.style.name or "").strip() if par.style is not None else ""
    except Exception:
        style_name = ""

    lower = style_name.lower()
    if lower in {"title", "tiêu đề chính"}:
        return 0

    match = _HEADING_LEVEL_RE.match(lower)
    if match:
        level_str = match.group(1)
        return int(level_str) if level_str else 1

    try:
        p_pr = par._p.find(f"{_W_NS}pPr")
        if p_pr is not None:
            outline = p_pr.find(f"{_W_NS}outlineLvl")
            if outline is not None:
                val = outline.get(f"{_W_NS}val")
                if val is not None and val.isdigit():
                    lvl = int(val)
                    if 0 <= lvl <= 8:
                        return lvl + 1
    except Exception:
        pass
    return None


def _count_docx_page_breaks(body_element: Any) -> int:
    """Đếm số ngắt trang tường minh hoặc đã render trong thân tài liệu DOCX."""
    breaks = 0
    for elem in body_element.iter():
        tag = elem.tag
        if tag == f"{_W_NS}lastRenderedPageBreak":
            breaks += 1
        elif tag == f"{_W_NS}br" and elem.get(f"{_W_NS}type") == "page":
            breaks += 1
        elif tag == f"{_W_NS}pageBreakBefore":
            val = (elem.get(f"{_W_NS}val") or "true").lower()
            if val not in {"0", "false", "off"}:
                breaks += 1
    return breaks


def _extract_table_lines(table: Table) -> List[str]:
    """Trích xuất các dòng văn bản từ bảng DOCX, tránh lặp ô gộp (merged cells)."""
    lines: List[str] = []
    for row in table.rows:
        seen_tcs: set[int] = set()
        cells: List[str] = []
        for cell in row.cells:
            tc_id = id(cell._tc)
            if tc_id in seen_tcs:
                continue
            seen_tcs.add(tc_id)
            cell_text = " ".join(
                p.text.strip() for p in cell.paragraphs if p.text.strip()
            ).strip()
            if cell_text:
                cells.append(cell_text)
        if cells:
            lines.append(" | ".join(cells))
    return lines


# ==============================================================================
# Lớp xử lý tài liệu chính
# ==============================================================================
class DocumentProcessor:
    """Trích xuất văn bản PDF/DOCX, làm sạch, phát hiện lỗi/scan và chia đoạn theo cấu trúc."""

    def __init__(
        self,
        chunk_size: int = config.CHUNK_SIZE,
        chunk_overlap: int = config.CHUNK_OVERLAP,
        min_chunk_length: int = config.MIN_CHUNK_LENGTH,
    ) -> None:
        if chunk_size <= 0:
            raise ValueError("chunk_size phải lớn hơn 0.")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap phải nằm trong khoảng [0, chunk_size).")
        if min_chunk_length < 0:
            raise ValueError("min_chunk_length không được âm.")

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.min_chunk_length = min_chunk_length
        self._splitter = (
            RecursiveCharacterTextSplitter(
                chunk_size=self.chunk_size,
                chunk_overlap=self.chunk_overlap,
                separators=["\n\n", "\n", ". ", "; ", ", ", " ", ""],
            )
            if RecursiveCharacterTextSplitter is not None
            else None
        )

    @staticmethod
    def _build_pdf_sections(cleaned_pages: List[str]) -> List[Dict[str, Any]]:
        """Tách các trang PDF thành các mục có kế thừa tiêu đề cha (PHẦN/CHƯƠNG > 1.1...).
        Nếu tài liệu không có cấu trúc tiêu đề rõ ràng, giữ nguyên nhãn 'Trang i'.
        """
        sections: List[Dict[str, Any]] = []
        current_major: Optional[str] = None
        current_sub: Optional[str] = None

        def _make_label(page_idx: int) -> str:
            if current_major and current_sub:
                return f"{current_major} > {current_sub}"
            if current_major:
                return current_major
            if current_sub:
                return current_sub
            return f"Trang {page_idx}"

        for page_idx, page_text in enumerate(cleaned_pages, start=1):
            if not page_text.strip():
                continue

            buf: List[str] = []
            has_body = False
            active_label = _make_label(page_idx)

            def _flush() -> None:
                nonlocal has_body
                text = normalize_text("\n".join(buf))
                if text:
                    sections.append(
                        {"section": active_label, "page": page_idx, "text": text}
                    )
                buf.clear()
                has_body = False

            for line in page_text.split("\n"):
                stripped = line.strip()
                is_code_end = stripped.endswith((";", "{", "}", "/>"))
                if stripped and not is_code_end and _PDF_MAJOR_HEADING_RE.match(stripped):
                    if has_body or buf:
                        _flush()
                    current_major = stripped
                    current_sub = None
                    active_label = _make_label(page_idx)
                    buf.append(stripped)
                elif stripped and not is_code_end and _PDF_SUB_HEADING_RE.match(stripped):
                    if has_body:
                        _flush()
                    current_sub = stripped
                    active_label = _make_label(page_idx)
                    buf.append(stripped)
                else:
                    buf.append(line)
                    if stripped:
                        has_body = True

            _flush()

        return sections

    def _read_pdf_pages_raw(self, path: str) -> Tuple[List[str], int]:
        """Ưu tiên đọc PDF bằng PyMuPDF (fitz) để tránh lỗi vỡ dấu tiếng Việt; fallback sang PyPDF2."""
        try:
            import fitz  # PyMuPDF
        except ImportError:
            fitz = None

        if fitz is not None:
            try:
                doc = fitz.open(path)
            except Exception as exc:
                try:
                    if len(PdfReader(path).pages) == 0:
                        raise EmptyDocumentError("File PDF rỗng, không có trang nào.") from exc
                except EmptyDocumentError:
                    raise
                except Exception:
                    pass
                raise CorruptedFileError(
                    "File PDF bị hỏng hoặc không đúng định dạng, không thể đọc."
                ) from exc

            try:
                if doc.is_encrypted and not doc.authenticate(""):
                    raise EncryptedFileError(
                        "File PDF bị bảo vệ bằng mật khẩu. Vui lòng mở khoá trước khi tải lên."
                    )
                page_count = len(doc)
                if page_count == 0:
                    raise EmptyDocumentError("File PDF rỗng, không có trang nào.")
                raw_pages = [normalize_text(page.get_text("text") or "") for page in doc]
                return raw_pages, page_count
            finally:
                doc.close()

        # Fallback dùng PyPDF2 khi chưa cài PyMuPDF
        try:
            reader = PdfReader(path)
        except FileNotDecryptedError as exc:
            raise EncryptedFileError(
                "File PDF bị bảo vệ bằng mật khẩu. Vui lòng mở khoá trước khi tải lên."
            ) from exc
        except (PdfReadError, ValueError, TypeError, OSError) as exc:
            raise CorruptedFileError(
                "File PDF bị hỏng hoặc không đúng định dạng, không thể đọc."
            ) from exc
        except Exception as exc:
            raise CorruptedFileError(
                "File PDF bị hỏng hoặc không đúng định dạng, không thể đọc."
            ) from exc

        if getattr(reader, "is_encrypted", False):
            try:
                decrypted = reader.decrypt("")
            except Exception as exc:
                raise EncryptedFileError(
                    "File PDF bị bảo vệ bằng mật khẩu. Vui lòng mở khoá trước khi tải lên."
                ) from exc
            if not decrypted:
                raise EncryptedFileError(
                    "File PDF bị bảo vệ bằng mật khẩu. Vui lòng mở khoá trước khi tải lên."
                )

        try:
            pages = list(reader.pages)
        except FileNotDecryptedError as exc:
            raise EncryptedFileError(
                "File PDF bị bảo vệ bằng mật khẩu. Vui lòng mở khoá trước khi tải lên."
            ) from exc
        except Exception as exc:
            raise CorruptedFileError(
                "Không thể đọc danh sách trang của file PDF (tệp có thể bị hỏng)."
            ) from exc

        page_count = len(pages)
        if page_count == 0:
            raise EmptyDocumentError("File PDF rỗng, không có trang nào.")

        raw_pages = []
        extract_errors = 0
        for page in pages:
            try:
                extracted = page.extract_text() or ""
            except FileNotDecryptedError as exc:
                raise EncryptedFileError(
                    "File PDF bị bảo vệ bằng mật khẩu. Vui lòng mở khoá trước khi tải lên."
                ) from exc
            except Exception:
                extract_errors += 1
                extracted = ""
            raw_pages.append(normalize_text(extracted))

        if extract_errors == page_count:
            raise CorruptedFileError(
                "File PDF bị hỏng cấu trúc trang, không thể trích xuất văn bản."
            )
        return raw_pages, page_count

    def extract_pdf(self, path: str) -> Dict[str, Any]:
        """Trích xuất văn bản PDF chuẩn tiếng Việt và giữ cấu trúc Phần/Chương/Mục."""
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Không tìm thấy tệp PDF: {path}")

        raw_pages, page_count = self._read_pdf_pages_raw(path)
        cleaned_pages = remove_header_footer(raw_pages)
        meaningful_chars = sum(len(re.sub(r"\s+", "", p)) for p in cleaned_pages)
        avg_chars_per_page = meaningful_chars / page_count

        if meaningful_chars < 30 or (meaningful_chars < 50 and avg_chars_per_page < 15):
            raise ScannedPDFError(
                "Không trích xuất được văn bản có nghĩa từ file PDF "
                "(có thể đây là PDF dạng ảnh/scan chưa có lớp văn bản OCR)."
            )

        sections = self._build_pdf_sections(cleaned_pages)
        if not sections:
            raise ScannedPDFError(
                "Không trích xuất được văn bản từ file PDF (có thể đây là PDF dạng ảnh/scan)."
            )

        return {
            "sections": sections,
            "page_count": page_count,
            "file_type": "pdf",
        }

    def extract_docx(self, path: str) -> Dict[str, Any]:
        """Trích xuất văn bản DOCX bằng python-docx, giữ đúng thứ tự đoạn văn & bảng theo Heading/Title."""
        if not os.path.isfile(path):
            raise FileNotFoundError(f"Không tìm thấy tệp DOCX: {path}")

        try:
            doc = Document(path)
        except (zipfile.BadZipFile, PackageNotFoundError, KeyError, ValueError, OSError) as exc:
            raise CorruptedFileError(
                "File DOCX bị hỏng hoặc không đúng định dạng Word (.docx)."
            ) from exc
        except Exception as exc:
            raise CorruptedFileError(
                "File DOCX bị hỏng hoặc không thể mở được."
            ) from exc

        sections: List[Dict[str, Any]] = []
        heading_stack: List[Tuple[int, str]] = []
        current: Dict[str, Any] = {
            "section": "Nội dung",
            "heading_level": None,
            "lines": [],
            "has_body": False,
        }

        def flush() -> None:
            text = normalize_text("\n".join(current["lines"]))
            if text:
                sections.append(
                    {
                        "section": current["section"],
                        "page": None,
                        "text": text,
                    }
                )

        body = doc.element.body
        for child in body.iterchildren():
            tag = child.tag
            if tag.endswith("}p"):
                par = Paragraph(child, doc)
                txt = normalize_text(par.text)
                if not txt:
                    continue
                heading_level = _get_heading_level(par)
                if heading_level is not None:
                    prev_level = current["heading_level"]
                    if current["has_body"] or (
                        prev_level is not None and heading_level <= prev_level
                    ):
                        flush()
                    while heading_stack and heading_stack[-1][0] >= heading_level:
                        heading_stack.pop()
                    heading_stack.append((heading_level, txt))
                    section_label = " > ".join(title for _, title in heading_stack)
                    current = {
                        "section": section_label,
                        "heading_level": heading_level,
                        "lines": [txt],
                        "has_body": False,
                    }
                else:
                    current["lines"].append(txt)
                    current["has_body"] = True
            elif tag.endswith("}tbl"):
                table_lines = _extract_table_lines(Table(child, doc))
                if table_lines:
                    current["lines"].extend(table_lines)
                    current["has_body"] = True

        flush()

        if not sections:
            raise EmptyDocumentError(
                "Không trích xuất được văn bản từ file DOCX (tài liệu rỗng)."
            )

        total_chars = sum(len(sec["text"]) for sec in sections)
        estimated_by_length = max(1, math.ceil(total_chars / 2500))
        estimated_by_breaks = _count_docx_page_breaks(body) + 1
        page_count = max(1, estimated_by_breaks, estimated_by_length)

        return {
            "sections": sections,
            "page_count": page_count,
            "file_type": "docx",
        }

    def split_text(self, text: str) -> List[str]:
        """Dùng langchain_text_splitters.RecursiveCharacterTextSplitter (có fallback thuần Python)."""
        if not text or not text.strip():
            return []
        if self._splitter is not None:
            return self._splitter.split_text(text)
        return _fallback_split(text, self.chunk_size, self.chunk_overlap)

    def chunk_sections(
        self,
        sections: List[Dict[str, Any]],
        source: str,
        document_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Chia các mục thành danh sách chunk có metadata đầy đủ và đánh số liên tục 0..N-1."""
        chunks: List[Dict[str, Any]] = []
        chunk_index = 0
        for sec in sections:
            sec_text = (sec.get("text") or "").strip()
            if not sec_text:
                continue
            for piece in self.split_text(sec_text):
                cleaned_piece = piece.strip()
                if len(cleaned_piece) >= self.min_chunk_length:
                    chunks.append(
                        {
                            "text": cleaned_piece,
                            "source": source,
                            "section": sec.get("section"),
                            "page": sec.get("page"),
                            "chunk_index": chunk_index,
                            "document_id": document_id,
                            "user_id": user_id,
                        }
                    )
                    chunk_index += 1

        if not chunks:
            raise EmptyDocumentError(
                "Tài liệu không có nội dung văn bản đủ dài để lập chỉ mục."
            )
        return chunks

    def process_file(
        self,
        path: str,
        filename: str,
        document_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Định tuyến theo đuôi .pdf / .docx (khác -> UnsupportedFormatError), trích xuất & chia chunk."""
        ext = os.path.splitext(filename or path)[1].lower().lstrip(".")
        if ext not in config.ALLOWED_EXTENSIONS:
            ext_display = f".{ext}" if ext else "(không có phần mở rộng)"
            raise UnsupportedFormatError(
                f"Định dạng tệp {ext_display} không được hỗ trợ. Chỉ chấp nhận file PDF (.pdf) và DOCX (.docx)."
            )

        if ext == "pdf":
            extracted = self.extract_pdf(path)
        else:
            extracted = self.extract_docx(path)

        chunks = self.chunk_sections(
            extracted["sections"],
            source=filename,
            document_id=document_id,
            user_id=user_id,
        )
        return {
            "filename": filename,
            "file_type": extracted["file_type"],
            "page_count": extracted["page_count"],
            "section_count": len(extracted["sections"]),
            "chunk_count": len(chunks),
            "chunks": chunks,
        }