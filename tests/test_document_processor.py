"""Unit tests for core/document_processor.py."""
from __future__ import annotations

import os
import sys
import tempfile
import unicodedata
import unittest

from docx import Document
from PyPDF2 import PdfReader, PdfWriter

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from core.document_processor import (
    CorruptedFileError,
    DocumentProcessor,
    EmptyDocumentError,
    EncryptedFileError,
    ScannedPDFError,
    UnsupportedFormatError,
    normalize_text,
    remove_header_footer,
)


def _create_text_pdf(path: str, page_texts: list[str], password: str | None = None) -> None:
    """Create a real multi-page PDF 1.4 with Helvetica text streams readable by PyPDF2."""
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add_obj(b"")  # placeholder 1
    pages_id = add_obj(b"")    # placeholder 2
    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")

    page_ids: list[int] = []
    for text in page_texts:
        ops = ["BT", "/F1 12 Tf", "72 720 Td", "16 TL"]
        for i, line in enumerate(text.split("\n")):
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"({escaped}) Tj" if i == 0 else f"T* ({escaped}) Tj")
        ops.append("ET")
        stream_bytes = "\n".join(ops).encode("latin-1", errors="replace")
        content_id = add_obj(
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        page_id = add_obj(
            (
                f"<< /Type /Page /Parent {pages_id} 0 R "
                f"/MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 {font_id} 0 R >> >> "
                f"/Contents {content_id} 0 R >>"
            ).encode("ascii")
        )
        page_ids.append(page_id)

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    objects[catalog_id - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")

    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{idx} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )

    if password is not None:
        raw_path = path + ".plain.pdf"
        with open(raw_path, "wb") as f:
            f.write(buf)
        reader = PdfReader(raw_path)
        writer = PdfWriter()
        for p in reader.pages:
            writer.add_page(p)
        writer.encrypt(password)
        with open(path, "wb") as f:
            writer.write(f)
        os.remove(raw_path)
    else:
        with open(path, "wb") as f:
            f.write(buf)


class TestTextCleaning(unittest.TestCase):
    def test_normalize_text_vietnamese_nfc_and_cleaning(self):
        nfd_vi = unicodedata.normalize("NFD", "Tiếng Việt học tập")
        raw = f"{nfd_vi}\r\nTrang 12\n- 3 -\nPage 1/5\nkiến-\ntrúc\u200b   RAG\x00\n\n\n\nĐoạn cuối"
        out = normalize_text(raw)
        self.assertTrue(unicodedata.is_normalized("NFC", out))
        self.assertIn("Tiếng Việt học tập", out)
        self.assertIn("kiếntrúc RAG", out)
        self.assertNotIn("Trang 12", out)
        self.assertNotIn("- 3 -", out)
        self.assertNotIn("Page 1/5", out)
        self.assertNotIn("\x00", out)
        self.assertNotIn("\u200b", out)
        self.assertNotIn("\n\n\n", out)

    def test_remove_header_footer(self):
        pages = [
            "Dai hoc ABC\nNoi dung trang 1 chi tiet\nBan quyen 2026",
            "Dai hoc ABC\nNoi dung trang 2 chi tiet\nBan quyen 2026",
            "Dai hoc ABC\nNoi dung trang 3 chi tiet\nBan quyen 2026",
            "Dai hoc ABC\nNoi dung trang 4 chi tiet\nKhac",
        ]
        cleaned = remove_header_footer(pages, min_pages=3, ratio=0.5)
        for p in cleaned:
            self.assertNotIn("Dai hoc ABC", p)
            self.assertNotIn("Ban quyen 2026", p)
        self.assertIn("Noi dung trang 1 chi tiet", cleaned[0])
        self.assertIn("Khac", cleaned[3])

        # Fewer than min_pages -> untouched
        short = remove_header_footer(pages[:2], min_pages=3, ratio=0.5)
        self.assertEqual(short, pages[:2])


class TestDocumentProcessor(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="test_docproc_")
        self.proc = DocumentProcessor(chunk_size=300, chunk_overlap=50, min_chunk_length=20)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_sample_docx_real_file(self):
        sample_path = os.path.join(PROJECT_DIR, "sample_docs", "Gioi_thieu_RAG_mau.docx")
        self.assertTrue(os.path.isfile(sample_path))
        result = self.proc.process_file(
            sample_path, "Gioi_thieu_RAG_mau.docx", document_id=42, user_id=7
        )
        self.assertEqual(result["file_type"], "docx")
        self.assertEqual(result["filename"], "Gioi_thieu_RAG_mau.docx")
        self.assertGreaterEqual(result["section_count"], 5)
        self.assertGreaterEqual(result["chunk_count"], 5)
        self.assertGreaterEqual(result["page_count"], 1)

        chunks = result["chunks"]
        self.assertEqual([c["chunk_index"] for c in chunks], list(range(len(chunks))))
        for c in chunks:
            self.assertEqual(c["source"], "Gioi_thieu_RAG_mau.docx")
            self.assertEqual(c["document_id"], 42)
            self.assertEqual(c["user_id"], 7)
            self.assertIsNone(c["page"])
            self.assertTrue(c["section"])
            self.assertTrue(unicodedata.is_normalized("NFC", c["text"]))

    def test_docx_nested_headings_table_and_page_break(self):
        p = os.path.join(self.tmpdir.name, "nested.docx")
        doc = Document()
        doc.add_heading("Chương 1: Tổng quan", level=1)
        doc.add_heading("1.1 Khái niệm cơ bản", level=2)
        doc.add_paragraph("Đây là đoạn giải thích chi tiết về khái niệm kiến trúc RAG trong học tập.")
        tbl = doc.add_table(rows=2, cols=2)
        tbl.cell(0, 0).text = "Thành phần"
        tbl.cell(0, 1).text = "Vai trò"
        tbl.cell(1, 0).text = "FAISS"
        tbl.cell(1, 1).text = "Tìm kiếm vector tương đồng nhanh"
        doc.add_page_break()
        doc.add_heading("Chương 2: Triển khai", level=1)
        doc.add_paragraph("Phần này trình bày chi tiết quy trình lập chỉ mục vector và truy xuất Top-K.")
        doc.save(p)

        res = self.proc.process_file(p, "nested.docx", document_id=1, user_id=2)
        self.assertGreaterEqual(res["page_count"], 2)
        sections = [c["section"] for c in res["chunks"]]
        self.assertTrue(any("Chương 1: Tổng quan > 1.1 Khái niệm cơ bản" in s for s in sections))
        self.assertTrue(any("Chương 2: Triển khai" in s for s in sections))
        all_text = "\n".join(c["text"] for c in res["chunks"])
        self.assertIn("FAISS | Tìm kiếm vector tương đồng nhanh", all_text)

    def test_docx_empty_and_corrupted(self):
        empty_path = os.path.join(self.tmpdir.name, "empty.docx")
        Document().save(empty_path)
        with self.assertRaises(EmptyDocumentError):
            self.proc.process_file(empty_path, "empty.docx")

        bad_path = os.path.join(self.tmpdir.name, "bad.docx")
        with open(bad_path, "wb") as f:
            f.write(b"not a valid zip docx file")
        with self.assertRaises(CorruptedFileError):
            self.proc.process_file(bad_path, "bad.docx")

    def test_pdf_valid_multipage_header_footer_and_page_tracking(self):
        pdf_path = os.path.join(self.tmpdir.name, "study.pdf")
        pages = [
            "Academic Header Line\nPage one explains Retrieval Augmented Generation architecture in detail.\nFooter Text",
            "Academic Header Line\nPage two explains SentenceTransformers dense embeddings and cosine similarity.\nFooter Text",
            "Academic Header Line\nPage three explains FAISS IndexFlatIP fast vector search and chunk overlap.\nFooter Text",
        ]
        _create_text_pdf(pdf_path, pages)
        res = self.proc.process_file(pdf_path, "study.pdf", document_id=9, user_id=3)
        self.assertEqual(res["file_type"], "pdf")
        self.assertEqual(res["page_count"], 3)
        self.assertEqual(res["section_count"], 3)
        self.assertEqual([c["page"] for c in res["chunks"]], [1, 2, 3])
        self.assertEqual([c["section"] for c in res["chunks"]], ["Trang 1", "Trang 2", "Trang 3"])
        for c in res["chunks"]:
            self.assertNotIn("Academic Header Line", c["text"])
            self.assertNotIn("Footer Text", c["text"])
            self.assertEqual(c["document_id"], 9)
            self.assertEqual(c["user_id"], 3)

    def test_pdf_encrypted_scanned_empty_and_corrupted(self):
        # Encrypted PDF
        enc_path = os.path.join(self.tmpdir.name, "enc.pdf")
        _create_text_pdf(
            enc_path,
            ["Secret academic document text with enough characters to pass length checks."],
            password="mypassword",
        )
        with self.assertRaises(EncryptedFileError):
            self.proc.process_file(enc_path, "enc.pdf")

        # Scanned / blank image-only PDF (pages exist, no text)
        scan_path = os.path.join(self.tmpdir.name, "scan.pdf")
        w = PdfWriter()
        w.add_blank_page(width=612, height=792)
        w.add_blank_page(width=612, height=792)
        with open(scan_path, "wb") as f:
            w.write(f)
        with self.assertRaises(ScannedPDFError):
            self.proc.process_file(scan_path, "scan.pdf")

        # 0-page PDF -> EmptyDocumentError
        zero_path = os.path.join(self.tmpdir.name, "zero.pdf")
        with open(zero_path, "wb") as f:
            PdfWriter().write(f)
        with self.assertRaises(EmptyDocumentError):
            self.proc.process_file(zero_path, "zero.pdf")

        # Corrupted PDF
        corrupt_path = os.path.join(self.tmpdir.name, "corrupt.pdf")
        with open(corrupt_path, "wb") as f:
            f.write(b"%PDF-1.4\n%%% corrupted garbage bytes")
        with self.assertRaises(CorruptedFileError):
            self.proc.process_file(corrupt_path, "corrupt.pdf")

    def test_unsupported_format(self):
        txt_path = os.path.join(self.tmpdir.name, "note.txt")
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write("hello world")
        with self.assertRaises(UnsupportedFormatError):
            self.proc.process_file(txt_path, "note.txt")

    def test_chunk_overlap_min_length_and_fallback_splitter(self):
        proc = DocumentProcessor(chunk_size=120, chunk_overlap=30, min_chunk_length=25)
        long_text = " ".join(f"Câu số {i} mô tả kiến trúc truy xuất RAG." for i in range(1, 25))
        chunks = proc.chunk_sections(
            [{"section": "Mục 1", "page": 1, "text": long_text}],
            source="long.pdf",
        )
        self.assertGreater(len(chunks), 3)
        # Verify overlap exists between adjacent chunks
        tail = chunks[0]["text"][-20:]
        self.assertTrue(any(w in chunks[1]["text"] for w in tail.split() if len(w) > 3))

        # All chunks below min_chunk_length -> EmptyDocumentError
        with self.assertRaises(EmptyDocumentError):
            proc.chunk_sections([{"section": "S", "page": 1, "text": "ngắn"}], source="s.pdf")

        # Fallback splitter when _splitter is None
        proc._splitter = None
        fb = proc.split_text("A" * 250)
        self.assertGreaterEqual(len(fb), 3)
        self.assertEqual(len(fb[0]), 120)


if __name__ == "__main__":
    unittest.main()
