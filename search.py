"""Bộ truy xuất (Retriever): tìm Top-k đoạn liên quan nhất bằng FAISS (báo cáo mục 2.2.2)."""
from typing import Dict, List, Optional

import config
from embedding import Embedder
from vector_store import VectorStore


class Retriever:
    def __init__(self, embedder: Embedder, store: VectorStore):
        self.embedder = embedder
        self.store = store

    @staticmethod
    def build_query(question: str, history: Optional[List[Dict]] = None) -> str:
        """Câu hỏi ngắn / nối tiếp ("nó", "ý đó"...) -> ghép thêm câu hỏi trước để truy xuất tốt hơn."""
        if history and len(question.split()) < 8:
            prev = [m["content"] for m in history if m.get("role") == "user"]
            if prev:
                return f"{prev[-1]} {question}"
        return question

    def search(self, question: str, history: Optional[List[Dict]] = None,
               top_k: int = config.TOP_K, min_score: float = config.MIN_SCORE) -> Dict:
        """Bước 2-4 của quy trình truy xuất:
        câu hỏi -> embedding -> FAISS Top-k -> lọc theo ngưỡng tương đồng.
        """
        qvec = self.embedder.embed_query(self.build_query(question, history))
        results = self.store.search(qvec, top_k)
        hits = [{"chunk": c, "score": s} for c, s in results if s >= min_score]
        return {
            "hits": hits,                                    # đã lọc theo ngưỡng
            "best_score": results[0][1] if results else 0.0,  # điểm cao nhất (để chẩn đoán)
        }
