"""Cơ sở dữ liệu vector bằng FAISS (báo cáo mục 1.2.5, 2.1.3).

- faiss_index.bin : chỉ mục FAISS (IndexFlatIP, vector đã chuẩn hoá => cosine similarity)
- chunks.pkl      : nội dung + metadata (tài liệu, mục, trang) của từng chunk
"""
import os
import pickle
import threading
from typing import Dict, List, Tuple

import faiss
import numpy as np

import config


class VectorStore:
    def __init__(self, dim: int):
        self.dim = dim
        self.chunks: List[Dict] = []
        self.index = faiss.IndexFlatIP(dim)      # Flat Index: tìm kiếm chính xác
        self.lock = threading.RLock()
        self.version = 0                         # tăng mỗi khi dữ liệu đổi (dùng để vô hiệu cache)
        self.load()

    # ------------------------------------------------------------- lưu / đọc
    def save(self) -> None:
        with self.lock:
            os.makedirs(os.path.dirname(config.FAISS_INDEX_PATH) or ".", exist_ok=True)
            faiss.write_index(self.index, config.FAISS_INDEX_PATH)
            with open(config.CHUNKS_PATH, "wb") as f:
                pickle.dump(self.chunks, f)

    def load(self) -> None:
        if not (os.path.exists(config.FAISS_INDEX_PATH) and os.path.exists(config.CHUNKS_PATH)):
            return
        try:
            index = faiss.read_index(config.FAISS_INDEX_PATH)
            with open(config.CHUNKS_PATH, "rb") as f:
                chunks = pickle.load(f)
            if index.d == self.dim and index.ntotal == len(chunks):
                self.index, self.chunks = index, chunks
        except Exception as exc:     # file hỏng / khác mô hình embedding -> bắt đầu lại
            print(f"[VectorStore] Không đọc được chỉ mục cũ ({exc}). Tạo kho mới.")

    # ------------------------------------------------------------- thao tác
    def add(self, chunks: List[Dict], vectors: np.ndarray) -> None:
        with self.lock:
            self.index.add(vectors)
            self.chunks.extend(chunks)
            self.version += 1
            self.save()

    def remove_source(self, source: str) -> int:
        with self.lock:
            keep = [i for i, c in enumerate(self.chunks) if c["source"] != source]
            removed = len(self.chunks) - len(keep)
            if removed:
                vecs = self.index.reconstruct_n(0, self.index.ntotal)
                self.index = faiss.IndexFlatIP(self.dim)
                if keep:
                    self.index.add(np.ascontiguousarray(vecs[keep], dtype="float32"))
                self.chunks = [self.chunks[i] for i in keep]
                self.version += 1
                self.save()
            return removed

    def clear(self) -> None:
        with self.lock:
            self.index = faiss.IndexFlatIP(self.dim)
            self.chunks = []
            self.version += 1
            self.save()

    def search(self, query_vec: np.ndarray, k: int) -> List[Tuple[Dict, float]]:
        """Top-k Nearest Neighbors: trả về [(chunk, điểm cosine)] giảm dần."""
        with self.lock:
            if self.index.ntotal == 0:
                return []
            scores, ids = self.index.search(query_vec, min(k, self.index.ntotal))
            return [(self.chunks[i], float(s)) for s, i in zip(scores[0], ids[0]) if i != -1]

    def documents(self) -> List[Dict]:
        with self.lock:
            stats: Dict[str, int] = {}
            for c in self.chunks:
                stats[c["source"]] = stats.get(c["source"], 0) + 1
            return [{"name": n, "chunks": cnt} for n, cnt in stats.items()]

    def __len__(self) -> int:
        return len(self.chunks)
