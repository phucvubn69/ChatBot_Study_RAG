"""Chạy chatbot RAG trực tiếp trên terminal (sử dụng kiến trúc lõi `core/`).

Cách dùng:
  python main.py                       -> hỏi đáp với kho tài liệu hiện có
  python main.py file1.pdf file2.docx  -> nạp thêm tài liệu rồi hỏi đáp

Lệnh trong phiên:
  /docs   Xem danh sách tài liệu đã lập chỉ mục
  /xoa    Xoá lịch sử hội thoại hiện tại
  /reset  Xoá toàn bộ chỉ mục CLI hiện tại
  /thoat  Thoát chương trình
"""
from __future__ import annotations

import os
import shutil
import sys
from typing import Dict, List

import config
from core.chatbot_service import ChatbotService, LLMError
from core.document_processor import DocumentProcessingError, DocumentProcessor
from core.rag_engine import RAGEngine


def _print_sources(sources: List[Dict]) -> None:
    for s in sources:
        parts = [s.get("source", "")]
        section = s.get("section")
        page = s.get("page")
        if section and not (page is not None and str(section).strip().lower() == f"trang {page}"):
            parts.append(str(section))
        if page is not None:
            parts.append(f"trang {page}")
        loc = " · ".join(p for p in parts if p)
        score_pct = float(s.get("score", 0.0)) * 100
        print(f"   [Nguồn {s['index']}] {loc} ({score_pct:.1f}%)")


def main() -> None:
    config.ensure_directories()
    rag = RAGEngine()
    service = ChatbotService(rag_engine=rag, processor=DocumentProcessor())

    # Nạp tài liệu truyền qua tham số dòng lệnh (nếu có)
    for path in sys.argv[1:]:
        if not os.path.isfile(path):
            print(f"[LỖI] Không tìm thấy file: {path}")
            continue
        name = os.path.basename(path)
        dst = os.path.join(config.UPLOAD_DIR, name)
        if os.path.abspath(path) != os.path.abspath(dst):
            shutil.copy2(path, dst)
        try:
            service.delete_source_vectors(name)
            info = service.ingest_document(dst, name)
            print(
                f"[OK] {name}: {info['chunk_count']} đoạn "
                f"({info['page_count']} trang, {info['section_count']} mục)"
            )
        except (DocumentProcessingError, ValueError) as exc:
            print(f"[LỖI] {name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            print(f"[LỖI] {name}: Không thể xử lý file ({exc})")

    docs = rag.list_indexed_documents()
    print(
        "\nTài liệu hiện có:",
        ", ".join(f"{d['name']} ({d['chunks']} đoạn)" for d in docs)
        if docs
        else "(chưa có - truyền đường dẫn file PDF/DOCX khi chạy)",
    )
    if not config.gemini_configured():
        print("[CẢNH BÁO] Chưa cấu hình GEMINI_API_KEY trong file .env.")
    print("Gõ câu hỏi (lệnh: /docs, /xoa, /reset, /thoat)\n")

    history: List[Dict[str, str]] = []
    while True:
        try:
            q = input("Bạn > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nTạm biệt!")
            break

        if not q:
            continue
        if q == "/thoat":
            break
        if q == "/xoa":
            history.clear()
            print("Đã xoá lịch sử hội thoại.\n")
            continue
        if q == "/reset":
            rag.clear()
            service.invalidate_cache()
            history.clear()
            print("Đã xoá toàn bộ chỉ mục FAISS.\n")
            continue
        if q == "/docs":
            current_docs = rag.list_indexed_documents()
            if not current_docs:
                print("  (Chưa có tài liệu nào)")
            for d in current_docs:
                print(f"  - {d['name']} ({d['chunks']} đoạn)")
            print()
            continue

        try:
            res = service.ask(q, history=history)
        except LLMError as exc:
            print(f"[CẢNH BÁO] {exc}\n")
            continue
        except Exception as exc:  # noqa: BLE001
            print(f"[LỖI] {exc}\n")
            continue

        print(f"\nBot > {res['answer']}\n")
        if res.get("sources"):
            _print_sources(res["sources"])

        timing = res.get("timing") or {}
        if res.get("cached"):
            print("   [Cache] Phản hồi từ bộ nhớ đệm")
        elif timing:
            gen_part = (
                f" · sinh {timing['generation_ms']} ms"
                if timing.get("generation_ms")
                else ""
            )
            print(f"   [Thời gian] truy xuất {timing.get('retrieval_ms', 0)} ms{gen_part}")
        print()

        history.append({"role": "user", "content": q})
        history.append({"role": "assistant", "content": res["answer"]})


if __name__ == "__main__":
    main()
