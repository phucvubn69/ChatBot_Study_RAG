"""End-to-end integration & security tests for the Flask REST API (app.py + routes/*)."""
from __future__ import annotations

import hashlib
import io
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PyPDF2 import PdfWriter

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from app import create_app
from core.chatbot_service import ChatbotService, LLMError
from core.database import Database
from core.document_processor import DocumentProcessor
from core.rag_engine import RAGEngine
from tests.mssql_helpers import clear_tables, create_test_database, drop_test_database
from tests.test_document_processor import _create_text_pdf


class _OfflineEmbedder:
    """Deterministic semantic-ish offline embedder mapping shared keywords to high cosine similarity."""

    _TOPICS = (
        ("rag", "retriever", "generator", "thành phần", "kiến trúc"),
        ("faiss", "chỉ mục", "ivf", "hnsw", "vector"),
        ("overlap", "gối lặp", "chia đoạn", "chunk"),
        ("ảo giác", "abstain", "ngữ cảnh"),
    )

    def __init__(self, dim: int = 128) -> None:
        self.model_name = "offline-bow"
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        lower = text.lower()
        v = np.zeros(self.dim, dtype="float32")
        for topic_idx, keywords in enumerate(self._TOPICS):
            hits = sum(1 for kw in keywords if kw in lower)
            if hits:
                v[topic_idx] += 30.0 * hits
        for w in lower.split():
            w_clean = w.strip("?,.:;()[]{}\"'")
            if w_clean:
                v[16 + (int(hashlib.md5(w_clean.encode("utf-8")).hexdigest(), 16) % (self.dim - 16))] += 1.0
        n = np.linalg.norm(v)
        return (v / n).astype("float32") if n > 0 else v

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return np.vstack([self._vec(t) for t in texts]).astype("float32") if texts else np.zeros((0, self.dim), dtype="float32")

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text).reshape(1, -1)


class _StubLLM:
    def __init__(self) -> None:
        self.fail_with: Exception | None = None
        self.calls: list[str] = []

    def generate(self, prompt: str, **kwargs) -> str:
        self.calls.append(prompt)
        if self.fail_with is not None:
            raise self.fail_with
        return "Theo tài liệu đã tải lên, hệ thống RAG gồm Retriever và Generator [Nguồn 1]."


class TestFlaskAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._shared_db = create_test_database("api")

    @classmethod
    def tearDownClass(cls):
        drop_test_database(cls._shared_db)

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="test_api_")
        self.upload_dir = os.path.join(self.tmpdir.name, "uploads")
        self.idx_path = os.path.join(self.tmpdir.name, "faiss_index.bin")
        self.chk_path = os.path.join(self.tmpdir.name, "chunks.pkl")

        self.db = self._shared_db
        clear_tables(self.db)
        self.rag = RAGEngine(
            embedder=_OfflineEmbedder(dim=128),
            index_path=self.idx_path,
            chunks_path=self.chk_path,
        )
        self.llm = _StubLLM()
        self.bot = ChatbotService(
            rag_engine=self.rag,
            processor=DocumentProcessor(),
            llm_client=self.llm,
        )
        self.app = create_app(
            db=self.db,
            chatbot_service=self.bot,
            test_config={
                "TESTING": True,
                "UPLOAD_DIR": self.upload_dir,
                "MSSQL_DATABASE": self.db.database,
                "MAX_CONTENT_LENGTH": 2 * 1024 * 1024,
            },
        )
        self.client_a = self.app.test_client()
        self.client_b = self.app.test_client()
        self.sample_docx = os.path.join(PROJECT_DIR, "sample_docs", "Gioi_thieu_RAG_mau.docx")

    def tearDown(self):
        self.tmpdir.cleanup()

    def _register(self, client, username: str, email: str, password: str = "Pass1234!", full_name: str = ""):
        return client.post(
            "/api/auth/register",
            json={"username": username, "email": email, "password": password, "full_name": full_name},
        )

    def test_health_and_unauthenticated_guards(self):
        # Health endpoints never expose API keys
        for path in ("/health", "/api/health"):
            res = self.client_a.get(path)
            self.assertEqual(res.status_code, 200)
            body = res.get_json()
            self.assertEqual(body["status"], "ok")
            self.assertIn("gemini_configured", body)
            self.assertNotIn("GEMINI_API_KEY", body)
            self.assertNotIn("api_key", body)

        # Unauthenticated requests -> 401
        for method, path in [
            ("GET", "/api/documents"),
            ("POST", "/api/documents/upload"),
            ("POST", "/api/documents/reset"),
            ("GET", "/api/conversations"),
            ("POST", "/api/conversations"),
            ("POST", "/api/chat"),
            ("GET", "/api/dashboard/stats"),
            ("GET", "/api/stats"),
        ]:
            resp = self.client_a.open(path, method=method)
            self.assertEqual(resp.status_code, 401, f"{method} {path} must require auth")

        # Unknown API endpoint returns JSON 404
        r404 = self.client_a.get("/api/does-not-exist")
        self.assertEqual(r404.status_code, 404)
        self.assertIn("error", r404.get_json())

    def test_auth_lifecycle_and_cookie_security_flags(self):
        me0 = self.client_a.get("/api/auth/me").get_json()
        self.assertFalse(me0["authenticated"])
        self.assertIsNone(me0["user"])

        # Register -> 201 + auto-login + secure cookie flags
        r_reg = self._register(self.client_a, "sinh_vien_1", "sv1@uni.edu.vn", "Secret123", "Sinh Viên 1")
        self.assertEqual(r_reg.status_code, 201)
        user = r_reg.get_json()["user"]
        self.assertEqual(user["username"], "sinh_vien_1")
        self.assertNotIn("password_hash", user)

        set_cookie = "; ".join(r_reg.headers.getlist("Set-Cookie"))
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Lax", set_cookie)

        # Duplicate register -> 409
        r_dup = self._register(self.client_b, "SINH_VIEN_1", "other@uni.edu.vn", "Secret123")
        self.assertEqual(r_dup.status_code, 409)

        # Me returns authenticated user
        me1 = self.client_a.get("/api/auth/me").get_json()
        self.assertTrue(me1["authenticated"])
        self.assertEqual(me1["user"]["id"], user["id"])

        # Logout clears session
        self.assertEqual(self.client_a.post("/api/auth/logout").status_code, 200)
        self.assertFalse(self.client_a.get("/api/auth/me").get_json()["authenticated"])

        # Wrong password -> 401
        self.assertEqual(
            self.client_a.post("/api/auth/login", json={"identifier": "sv1@uni.edu.vn", "password": "wrong"}).status_code,
            401,
        )

        # Login with email -> 200
        r_login = self.client_a.post("/api/auth/login", json={"identifier": "sv1@uni.edu.vn", "password": "Secret123"})
        self.assertEqual(r_login.status_code, 200)
        self.assertEqual(r_login.get_json()["user"]["username"], "sinh_vien_1")

    def test_failed_vector_write_keeps_document_available_for_retry(self):
        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        user = self._register(self.client_a, "retry", "retry@uni.edu.vn").get_json()["user"]
        replace = os.replace

        def fail_metadata_replace(src, dest):
            if os.fspath(dest) == self.chk_path:
                raise PermissionError("metadata file is locked")
            return replace(src, dest)

        for delete_all in (False, True):
            with self.subTest(delete_all=delete_all), open(self.sample_docx, "rb") as sample:
                upload = self.client_a.post(
                    "/api/documents/upload", data={"file": (sample, "rag.docx")}
                )
                doc_id = upload.get_json()["documents"][0]["id"]
                document = self.db.get_document(doc_id, user["id"])
                method = "POST" if delete_all else "DELETE"
                url = "/api/documents/reset" if delete_all else f"/api/documents/{doc_id}"
                with patch("core.rag_engine.os.replace", side_effect=fail_metadata_replace):
                    with self.assertLogs(self.app.logger, level="ERROR"):
                        failed = self.client_a.open(url, method=method)
                self.assertEqual(failed.status_code, 500)
                self.assertIsNotNone(self.db.get_document(doc_id, user["id"]))
                stored_file = os.path.join(self.upload_dir, document["file_path"])
                self.assertFalse(os.path.isabs(document["file_path"]))
                self.assertTrue(os.path.isfile(stored_file))
                self.assertGreater(self.rag.count_chunks(user_id=user["id"]), 0)
                reloaded = RAGEngine(
                    embedder=_OfflineEmbedder(dim=128),
                    index_path=self.idx_path,
                    chunks_path=self.chk_path,
                )
                self.assertEqual(reloaded.count_chunks(user_id=user["id"]), document["chunk_count"])

                self.assertEqual(self.client_a.open(url, method=method).status_code, 200)
                self.assertIsNone(self.db.get_document(doc_id, user["id"]))
                self.assertFalse(os.path.isfile(stored_file))
                self.assertFalse(os.path.exists(document["file_path"]))
                self.assertEqual(self.rag.count_chunks(user_id=user["id"]), 0)

    def test_upload_security_validation_rollback_and_replacement(self):
        self._register(self.client_a, "uploader", "up@uni.edu.vn")

        # Empty upload -> 400
        self.assertEqual(self.client_a.post("/api/documents/upload").status_code, 400)

        # Blank/scanned PDF bytes
        scan_buf = io.BytesIO()
        w = PdfWriter()
        w.add_blank_page(width=612, height=792)
        w.write(scan_buf)
        scan_buf.seek(0)

        # Upload: valid DOCX with path-traversal + Vietnamese name, invalid .txt, corrupted .docx, scanned .pdf
        with open(self.sample_docx, "rb") as sf:
            r = self.client_a.post(
                "/api/documents/upload",
                data={
                    "files": [
                        (sf, "../../Giáo trình RAG mẫu.docx"),
                        (io.BytesIO(b"hello"), "notes.txt"),
                        (io.BytesIO(b"corrupt zip bytes"), "hong.docx"),
                        (scan_buf, "scan.pdf"),
                    ]
                },
                content_type="multipart/form-data",
            )
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        results = body["results"]
        self.assertEqual(len(results), 4)
        self.assertTrue(results[0]["ok"])
        self.assertEqual(results[0]["name"], "Giáo trình RAG mẫu.docx")
        self.assertNotIn("..", results[0]["name"])
        self.assertNotIn("file_path", results[0]["document"])
        self.assertGreaterEqual(results[0]["document"]["chunk_count"], 5)

        # Invalid/corrupted/scanned files rejected and rolled back cleanly
        self.assertFalse(results[1]["ok"])
        self.assertFalse(results[2]["ok"])
        self.assertFalse(results[3]["ok"])

        docs = body["documents"]
        self.assertEqual(len(docs), 1)
        first_doc_id = docs[0]["id"]

        # Verify no leftover failed files in user's upload directory
        user_id = self.client_a.get("/api/auth/me").get_json()["user"]["id"]
        user_upload_dir = os.path.join(self.upload_dir, f"user_{user_id}")
        self.assertEqual(len(os.listdir(user_upload_dir)), 1)

        # Re-uploading same filename replaces old document & vectors cleanly
        with open(self.sample_docx, "rb") as sf2:
            r2 = self.client_a.post(
                "/api/documents/upload",
                data={"file": (sf2, "Giáo trình RAG mẫu.docx")},
                content_type="multipart/form-data",
            )
        self.assertEqual(r2.status_code, 200)
        docs2 = r2.get_json()["documents"]
        self.assertEqual(len(docs2), 1)
        self.assertNotEqual(docs2[0]["id"], first_doc_id)
        self.assertEqual(len(os.listdir(user_upload_dir)), 1)

    def test_full_rag_chat_tenant_isolation_delete_and_error_handling(self):
        # Register User A and User B
        self._register(self.client_a, "user_a", "a@uni.edu.vn")
        self._register(self.client_b, "user_b", "b@uni.edu.vn")

        # User A uploads sample DOCX
        with open(self.sample_docx, "rb") as sf:
            up_a = self.client_a.post(
                "/api/documents/upload",
                data={"files": [(sf, "Gioi_thieu_RAG_mau.docx")]},
                content_type="multipart/form-data",
            ).get_json()
        doc_a_id = up_a["documents"][0]["id"]

        # User B sees 0 documents and cannot delete User A's document (404)
        self.assertEqual(self.client_b.get("/api/documents").get_json()["documents"], [])
        self.assertEqual(self.client_b.delete(f"/api/documents/{doc_a_id}").status_code, 404)

        # User B asking about User A's document gets NO_DOCS_MSG abstention (tenant isolation!)
        chat_b = self.client_b.post("/api/chat", json={"question": "Một hệ thống RAG gồm những thành phần nào?"})
        self.assertEqual(chat_b.status_code, 200)
        self.assertTrue(chat_b.get_json()["abstained"])
        self.assertEqual(chat_b.get_json()["sources"], [])

        # User A asks in-doc question -> non-abstained with citations, auto-creates conversation
        chat_a1 = self.client_a.post(
            "/api/chat",
            json={"question": "Một hệ thống RAG gồm những thành phần nào?"},
        )
        self.assertEqual(chat_a1.status_code, 200)
        body_a1 = chat_a1.get_json()
        self.assertFalse(body_a1["abstained"])
        self.assertGreaterEqual(len(body_a1["sources"]), 1)
        self.assertIn("Retriever", " ".join(s["text"] for s in body_a1["sources"]))
        conv_a_id = body_a1["conversation_id"]
        self.assertTrue(body_a1["conversation_title"])

        # User B cannot read, rename, chat into, or delete User A's conversation -> 404
        self.assertEqual(self.client_b.get(f"/api/conversations/{conv_a_id}").status_code, 404)
        self.assertEqual(
            self.client_b.patch(f"/api/conversations/{conv_a_id}", json={"title": "Stolen"}).status_code,
            404,
        )
        self.assertEqual(
            self.client_b.post("/api/chat", json={"question": "Hi", "conversation_id": conv_a_id}).status_code,
            404,
        )
        self.assertEqual(self.client_b.delete(f"/api/conversations/{conv_a_id}").status_code, 404)

        # User A sends follow-up in same conversation -> multi-turn history persisted
        chat_a2 = self.client_a.post(
            "/api/chat",
            json={"question": "Retriever và Generator hoạt động ra sao?", "conversation_id": conv_a_id},
        )
        self.assertEqual(chat_a2.status_code, 200)
        conv_detail = self.client_a.get(f"/api/conversations/{conv_a_id}").get_json()
        self.assertEqual(len(conv_detail["messages"]), 4)

        # Blank question or >2000 chars -> 400
        self.assertEqual(self.client_a.post("/api/chat", json={"question": "   "}).status_code, 400)
        self.assertEqual(self.client_a.post("/api/chat", json={"question": "a" * 2001}).status_code, 400)

        # LLMError -> 502 and does NOT persist failed message turn
        self.llm.fail_with = LLMError("Đã vượt giới hạn quota Gemini.")
        r_err = self.client_a.post(
            "/api/chat",
            json={"question": "FAISS hỗ trợ chỉ mục nào?", "conversation_id": conv_a_id},
        )
        self.assertEqual(r_err.status_code, 502)
        self.assertIn("quota", r_err.get_json()["error"])
        self.assertEqual(len(self.client_a.get(f"/api/conversations/{conv_a_id}").get_json()["messages"]), 4)
        self.llm.fail_with = None

        # Dashboard stats endpoints (/api/dashboard/stats and /api/stats)
        for stat_path in ("/api/dashboard/stats", "/api/stats"):
            st = self.client_a.get(stat_path).get_json()
            self.assertEqual(st["total_documents"], 1)
            self.assertGreaterEqual(st["total_chunks"], 5)
            self.assertEqual(st["total_conversations"], 1)
            self.assertEqual(st["total_messages"], 4)
            self.assertEqual(st["docx_count"], 1)

        # Rename conversation -> 200
        ren = self.client_a.patch(f"/api/conversations/{conv_a_id}", json={"title": "Ôn thi RAG"})
        self.assertEqual(ren.status_code, 200)
        self.assertEqual(ren.get_json()["conversation"]["title"], "Ôn thi RAG")

        # Out-of-domain question -> Abstain
        ooc = self.client_a.post(
            "/api/chat",
            json={"question": "Công thức nấu phở bò Hà Nội như thế nào?", "conversation_id": conv_a_id},
        ).get_json()
        self.assertTrue(ooc["abstained"])
        self.assertEqual(ooc["sources"], [])

        # Delete User A's document -> vectors removed from FAISS too
        del_r = self.client_a.delete(f"/api/documents/{doc_a_id}")
        self.assertEqual(del_r.status_code, 200)
        self.assertEqual(del_r.get_json()["documents"], [])
        chat_after_del = self.client_a.post(
            "/api/chat", json={"question": "Một hệ thống RAG gồm những thành phần nào?"}
        ).get_json()
        self.assertTrue(chat_after_del["abstained"])
        self.assertEqual(chat_after_del["sources"], [])

    def test_pdf_upload_page_citation_oversized_and_reset_isolation(self):
        self._register(self.client_a, "pdf_user_a", "pdfa@uni.edu.vn")
        self._register(self.client_b, "pdf_user_b", "pdfb@uni.edu.vn")

        # Create a real 2-page PDF and upload as User A
        pdf_path = os.path.join(self.tmpdir.name, "faiss_guide.pdf")
        _create_text_pdf(
            pdf_path,
            [
                "Page one introduces general academic study workflow and document management tips.",
                "Page two explains FAISS IndexFlatIP IVF and HNSW vector indexing for fast search.",
            ],
        )
        with open(pdf_path, "rb") as pf:
            up_a = self.client_a.post(
                "/api/documents/upload",
                data={"file": (pf, "faiss_guide.pdf")},
                content_type="multipart/form-data",
            )
        self.assertEqual(up_a.status_code, 200)
        doc_a = up_a.get_json()["results"][0]["document"]
        self.assertEqual(doc_a["file_type"], "pdf")
        self.assertEqual(doc_a["page_count"], 2)

        # Upload sample DOCX as User B
        with open(self.sample_docx, "rb") as sf:
            up_b = self.client_b.post(
                "/api/documents/upload",
                data={"file": (sf, "Gioi_thieu_RAG_mau.docx")},
                content_type="multipart/form-data",
            )
        self.assertEqual(up_b.status_code, 200)
        self.assertEqual(len(up_b.get_json()["documents"]), 1)

        # User A queries FAISS -> receives citation with exact source AND page=2
        chat_pdf = self.client_a.post(
            "/api/chat", json={"question": "FAISS IVF HNSW vector"}
        )
        self.assertEqual(chat_pdf.status_code, 200)
        body = chat_pdf.get_json()
        self.assertFalse(body["abstained"])
        self.assertGreaterEqual(len(body["sources"]), 1)
        self.assertEqual(body["sources"][0]["source"], "faiss_guide.pdf")
        self.assertEqual(body["sources"][0]["page"], 2)

        # Oversized upload (> MAX_CONTENT_LENGTH = 2 MB) -> 413 JSON error
        big_payload = io.BytesIO(b"0" * (2 * 1024 * 1024 + 1024))
        r_big = self.client_a.post(
            "/api/documents/upload",
            data={"file": (big_payload, "huge.pdf")},
            content_type="multipart/form-data",
        )
        self.assertEqual(r_big.status_code, 413)
        self.assertIn("error", r_big.get_json())

        # User A resets all documents -> User A is empty, User B remains intact
        r_reset = self.client_a.post("/api/documents/reset")
        self.assertEqual(r_reset.status_code, 200)
        self.assertEqual(r_reset.get_json()["deleted_count"], 1)
        self.assertEqual(self.client_a.get("/api/documents").get_json()["documents"], [])
        self.assertEqual(len(self.client_b.get("/api/documents").get_json()["documents"]), 1)
        chat_b_ok = self.client_b.post(
            "/api/chat", json={"question": "Một hệ thống RAG gồm những thành phần nào?"}
        ).get_json()
        self.assertFalse(chat_b_ok["abstained"])

    def test_index_page_and_xss_escaping_contract(self):
        res = self.client_a.get("/")
        self.assertEqual(res.status_code, 200)
        html = res.get_data(as_text=True)
        self.assertIn('lang="vi"', html)
        for req_id in (
            "dropzone", "fileInput", "uploadStatus", "docList", "docCount",
            "resetBtn", "keyBanner", "clearChat", "messages", "input", "sendBtn",
        ):
            self.assertIn(f'id="{req_id}"', html)

        # Verify XSS payload stored in conversation title is returned cleanly as JSON (and script.js escapes HTML)
        self._register(self.client_a, "xss_tester", "xss@uni.edu.vn")
        payload = "<script>alert('xss')</script>"
        conv = self.client_a.post("/api/conversations", json={"title": payload}).get_json()["conversation"]
        self.assertEqual(conv["title"], payload)
        script_path = os.path.join(PROJECT_DIR, "static", "script.js")
        with open(script_path, "r", encoding="utf-8") as f:
            js = f.read()
        self.assertIn("function esc(", js)
        self.assertIn("const escaped = esc(rawText", js)


if __name__ == "__main__":
    unittest.main()
