"""Facade tương thích ngược bọc kiến trúc lõi `core/` cho CLI, Streamlit và công cụ đánh giá.

Các module mới nằm trong:
- `core/document_processor.py`: trích xuất PDF/DOCX, chuẩn hoá, phát hiện scan/lỗi, chia chunk
- `core/rag_engine.py`: SentenceTransformers Embedder, FAISS VectorStore, Retriever, RAGEngine
- `core/chatbot_service.py`: GeminiClient (`google-genai`), Prompt, Citations, Abstain, LRU Cache
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import config
from core.chatbot_service import (
    NO_DOCS_MSG,
    NOT_FOUND_MSG,
    SYSTEM_PROMPT,
    ChatbotService,
    GeminiClient,
    LLMError,
)
from core.document_processor import DocumentProcessor
from core.rag_engine import Embedder, RAGEngine, Retriever, VectorStore


class RAGChatbot:
    """Lớp tương thích ngược cho `main.py`, `evaluate.py`, `giaodien.py` và kiểm thử."""

    def __init__(
        self,
        *,
        service: Optional[ChatbotService] = None,
        rag_engine: Optional[RAGEngine] = None,
        processor: Optional[DocumentProcessor] = None,
        llm_client: Optional[Any] = None,
        embedder: Optional[Any] = None,
        index_path: Optional[str] = None,
        chunks_path: Optional[str] = None,
    ) -> None:
        config.ensure_directories()
        if service is not None:
            self.service = service
        else:
            if rag_engine is None:
                rag_engine = RAGEngine(
                    embedder=embedder,
                    index_path=index_path,
                    chunks_path=chunks_path,
                )
            self.service = ChatbotService(
                rag_engine=rag_engine,
                processor=processor or DocumentProcessor(),
                llm_client=llm_client,
            )

    @property
    def rag_engine(self) -> RAGEngine:
        return self.service.rag_engine

    @property
    def store(self) -> VectorStore:
        return self.service.rag_engine.store

    @property
    def embedder(self) -> Embedder:
        return self.service.rag_engine.embedder

    @property
    def retriever(self) -> Retriever:
        return self.service.rag_engine.retriever

    @property
    def llm(self) -> GeminiClient:
        return self.service.llm

    def count_chunks(self, user_id: Optional[int] = None) -> int:
        return self.service.rag_engine.count_chunks(user_id=user_id)

    # ------------------------------------------------------------ quản lý tài liệu
    def add_document(
        self,
        path: str,
        filename: str,
        *,
        document_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> int:
        """Đọc -> làm sạch -> chia chunk -> embedding -> lưu FAISS. Trả về số chunk."""
        self.service.delete_source_vectors(filename, user_id=user_id)
        result = self.service.ingest_document(
            file_path=path,
            original_name=filename,
            document_id=document_id,
            user_id=user_id,
        )
        return int(result["chunk_count"])

    def delete_document(self, filename: str, *, user_id: Optional[int] = None) -> bool:
        """Xoá vector theo tên tài liệu và xoá file tương ứng trong UPLOAD_DIR (nếu có)."""
        removed = self.service.delete_source_vectors(filename, user_id=user_id)
        path = os.path.join(config.UPLOAD_DIR, filename)
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass
        return removed > 0

    def list_documents(self, *, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        return self.service.rag_engine.list_indexed_documents(user_id=user_id)

    def reset(self, *, user_id: Optional[int] = None) -> None:
        if user_id is not None:
            self.service.clear_user_vectors(user_id)
            return
        self.service.rag_engine.clear()
        self.service.invalidate_cache()
        if os.path.isdir(config.UPLOAD_DIR):
            for name in os.listdir(config.UPLOAD_DIR):
                fp = os.path.join(config.UPLOAD_DIR, name)
                if os.path.isfile(fp) and name != ".gitkeep":
                    try:
                        os.remove(fp)
                    except OSError:
                        pass

    # ------------------------------------------------------------ hỏi đáp
    @staticmethod
    def build_prompt(
        question: str, hits: List[Dict[str, Any]], history: List[Dict[str, Any]]
    ) -> str:
        return ChatbotService.build_prompt(question, hits, history)

    def ask(
        self,
        question: str,
        history: Optional[List[Dict[str, Any]]] = None,
        use_llm: bool = True,
        *,
        user_id: Optional[int] = None,
        document_ids: Optional[List[int]] = None,
        top_k: int = config.TOP_K,
        min_score: float = config.MIN_SCORE,
    ) -> Dict[str, Any]:
        return self.service.ask(
            question=question,
            history=history,
            user_id=user_id,
            document_ids=document_ids,
            use_llm=use_llm,
            top_k=top_k,
            min_score=min_score,
        )


__all__ = [
    "ChatbotService",
    "GeminiClient",
    "LLMError",
    "NO_DOCS_MSG",
    "NOT_FOUND_MSG",
    "RAGChatbot",
    "SYSTEM_PROMPT",
]
