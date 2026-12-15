"""Tạo vector embedding bằng SentenceTransformers (báo cáo mục 1.1.3)."""
from typing import List

import numpy as np

from config import EMBEDDING_MODEL


class Embedder:
    def __init__(self, model_name: str = EMBEDDING_MODEL):
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.model = SentenceTransformer(model_name)
        self._e5 = "e5" in model_name.lower()      # dòng e5 cần tiền tố query:/passage:
        if self._e5:
            self.model.max_seq_length = 512
        self.dim = self.model.get_sentence_embedding_dimension()

    def _encode(self, texts: List[str]) -> np.ndarray:
        vecs = self.model.encode(
            texts,
            batch_size=32,
            normalize_embeddings=True,    # chuẩn hoá L2 -> inner product = cosine similarity
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return vecs.astype("float32")

    def embed_passages(self, texts: List[str]) -> np.ndarray:
        """Embedding cho các đoạn tài liệu."""
        return self._encode([("passage: " + t) if self._e5 else t for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        """Embedding cho câu hỏi (cùng không gian biểu diễn với tài liệu)."""
        return self._encode([("query: " + text) if self._e5 else text])
