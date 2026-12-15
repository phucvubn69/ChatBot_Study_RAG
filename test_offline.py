"""Kiểm thử nhanh toàn bộ luồng KHÔNG cần mạng / API key (dùng bản giả cho Embedding & Gemini).

Cách chạy:
    python test_offline.py

Dữ liệu kiểm thử được ghi vào thư mục tạm cô lập và tự dọn sạch khi kết thúc,
tuyệt đối không ảnh hưởng tới database SQL Server thật hay chỉ mục FAISS thật.
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import sys
import tempfile
import uuid

import numpy as np

TEMP_DIR = tempfile.mkdtemp(prefix="rag_offline_test_")
os.environ["DATA_DIR"] = TEMP_DIR
os.environ["MIN_SCORE"] = "0.25"
os.environ["GEMINI_API_KEY"] = "offline-test-key"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


class FakeEmbedder:
    """Bộ nhúng giả lập (Bag-of-Words chuẩn hoá L2) phục vụ kiểm thử không cần tải model."""

    dim = 256
    model_name = "fake-bow-256"

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype="float32")
        for word in text.lower().split():
            idx = int(hashlib.md5(word.encode("utf-8")).hexdigest(), 16) % self.dim
            v[idx] += 1.0
        norm = float(np.linalg.norm(v))
        return v / norm if norm > 0 else v

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype="float32")
        return np.array([self._vec(t) for t in texts], dtype="float32")

    def embed_query(self, text: str) -> np.ndarray:
        return np.array([self._vec(text)], dtype="float32")


class FakeGemini:
    """Client Gemini giả lập trả về câu trả lời có trích dẫn [Nguồn 1]."""

    def generate(self, prompt: str, **_kwargs) -> str:
        return "Hệ thống RAG gồm bộ truy xuất (Retriever) và bộ sinh (Generator) [Nguồn 1]."


def check(cond: bool, msg: str) -> None:
    print(("✔ " if cond else "✖ ") + msg)
    if not cond:
        raise AssertionError(f"Kiểm thử thất bại: {msg}")


def main() -> None:
    db = None
    try:
        import chatbot
        from app import create_app
        from core.chatbot_service import ChatbotService
        from core.database import Database
        from core.document_processor import DocumentProcessor
        from core.rag_engine import RAGEngine, VectorStore

        sample_docx = os.path.join(BASE_DIR, "sample_docs", "Gioi_thieu_RAG_mau.docx")

        # --------------------------------------------------------------
        # 1) Kiểm thử facade tương thích ngược chatbot.RAGChatbot
        # --------------------------------------------------------------
        facade_idx = os.path.join(TEMP_DIR, "facade_faiss.bin")
        facade_chk = os.path.join(TEMP_DIR, "facade_chunks.pkl")
        facade_bot = chatbot.RAGChatbot(
            embedder=FakeEmbedder(),
            llm_client=FakeGemini(),
            index_path=facade_idx,
            chunks_path=facade_chk,
        )
        n_facade = facade_bot.add_document(sample_docx, "Gioi_thieu_RAG_mau.docx")
        check(n_facade >= 5, f"Facade chatbot.RAGChatbot nạp DOCX mẫu: {n_facade} đoạn")
        facade_ans = facade_bot.ask("Một hệ thống RAG gồm những thành phần nào?", min_score=0.25)
        check(
            not facade_ans["abstained"] and len(facade_ans["sources"]) > 0,
            "Facade RAGChatbot.ask() trả về nguồn trích dẫn hợp lệ",
        )
        check(facade_bot.delete_document("Gioi_thieu_RAG_mau.docx"), "Facade xoá tài liệu sạch sẽ")
        check(facade_bot.count_chunks() == 0, "Facade FAISS về 0 đoạn sau khi xoá")

        # --------------------------------------------------------------
        # 2) Kiểm thử toàn bộ REST API Flask (create_app + SQL Server + FAISS)
        # --------------------------------------------------------------
        idx_path = os.path.join(TEMP_DIR, "faiss_index.bin")
        chk_path = os.path.join(TEMP_DIR, "chunks.pkl")
        upload_dir = os.path.join(TEMP_DIR, "uploads")

        # Database SQL Server tạm thời, tự xoá khi kết thúc
        db = Database(database=f"RAG_Test_offline_{uuid.uuid4().hex[:8]}")
        rag_engine = RAGEngine(
            embedder=FakeEmbedder(),
            index_path=idx_path,
            chunks_path=chk_path,
        )
        service = ChatbotService(
            rag_engine=rag_engine,
            processor=DocumentProcessor(),
            llm_client=FakeGemini(),
        )
        app = create_app(
            db=db,
            chatbot_service=service,
            test_config={"TESTING": True, "UPLOAD_DIR": upload_dir},
        )
        client = app.test_client()

        # Health check & chặn truy cập trái phép
        health = client.get("/api/health").get_json()
        check(health["status"] == "ok" and health["gemini_configured"], "Endpoint /api/health hoạt động")
        check(client.get("/api/documents").status_code == 401, "Chặn truy cập khi chưa đăng nhập (401)")

        # Đăng ký tài khoản
        reg = client.post(
            "/api/auth/register",
            json={
                "username": "sinhvien01",
                "email": "sv01@haui.edu.vn",
                "password": "Password123!",
                "full_name": "Sinh Viên 01",
            },
        )
        check(reg.status_code == 201 and reg.get_json()["user"]["username"] == "sinhvien01", "Đăng ký & tạo phiên thành công")

        # Tải tài liệu DOCX hợp lệ + từ chối file .txt
        with open(sample_docx, "rb") as f_docx:
            up = client.post(
                "/api/documents/upload",
                data={
                    "files": [
                        (f_docx, "Gioi_thieu_RAG_mau.docx"),
                        (io.BytesIO(b"noi dung khong hop le"), "ghichu.txt"),
                    ]
                },
                content_type="multipart/form-data",
            )
        up_json = up.get_json()
        results = up_json["results"]
        doc_dto = results[0].get("document") or {}
        doc_id = doc_dto.get("id")
        check(
            results[0]["ok"] and doc_dto.get("chunk_count", 0) >= 5,
            f"Upload DOCX qua /api/documents/upload: {doc_dto.get('chunk_count')} đoạn",
        )
        check(not results[1]["ok"], "Từ chối định dạng .txt không hỗ trợ")

        # Hỏi trong tài liệu -> có nguồn + metadata mục + lưu hội thoại
        q_text = "Một hệ thống RAG gồm những thành phần nào?"
        ans1 = client.post("/api/chat", json={"question": q_text}).get_json()
        check(not ans1["abstained"] and len(ans1["sources"]) > 0, "Hỏi trong tài liệu -> có nguồn trích dẫn")
        check(
            any("Retriever" in s["text"] for s in ans1["sources"]),
            "Truy xuất đúng đoạn chứa từ khoá 'Retriever'",
        )
        check(bool(ans1["sources"][0].get("section")), f"Metadata mục: '{ans1['sources'][0].get('section')}'")

        # Hỏi lặp lại câu độc lập -> lấy từ LRU cache
        ans2 = client.post("/api/chat", json={"question": q_text}).get_json()
        check(ans2.get("cached") is True, "Câu hỏi độc lập lặp lại lấy từ LRU cache")

        # Hỏi câu ngoài tài liệu -> từ chối trả lời (Abstain)
        out_ans = client.post("/api/chat", json={"question": "xyzzy qwerty plugh"}).get_json()
        check(out_ans["abstained"] and not out_ans["sources"], "Câu hỏi ngoài tài liệu -> từ chối (Abstain)")

        # Câu hỏi rỗng -> HTTP 400
        check(client.post("/api/chat", json={"question": "   "}).status_code == 400, "Câu hỏi rỗng -> HTTP 400")

        # Kiểm tra đọc lại chỉ mục FAISS + chunks.pkl từ đĩa
        reloaded_store = VectorStore(dim=256, index_path=idx_path, chunks_path=chk_path)
        check(
            len(reloaded_store) == rag_engine.count_chunks(),
            "Chỉ mục faiss_index.bin + chunks.pkl lưu và đọc lại đồng bộ",
        )

        # Thống kê Dashboard
        stats = client.get("/api/dashboard/stats").get_json()
        check(
            stats["total_documents"] == 1 and stats["total_conversations"] >= 2,
            "Endpoint /api/dashboard/stats thống kê chính xác",
        )

        # Xoá tài liệu -> cập nhật cả SQL Server lẫn FAISS
        del_res = client.delete(f"/api/documents/{doc_id}").get_json()
        check(del_res["ok"] and del_res["documents"] == [], "Xoá tài liệu thành công")
        check(rag_engine.count_chunks() == 0, "FAISS không còn đoạn nào sau khi xoá tài liệu")

        print("\nTẤT CẢ KIỂM THỬ OFFLINE ĐẠT (100%)")
    finally:
        if db is not None:
            db.drop_database()
        shutil.rmtree(TEMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
