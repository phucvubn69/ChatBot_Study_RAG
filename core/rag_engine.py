"""Core RAG Engine: SentenceTransformers Embedder, FAISS VectorStore, Retriever, and RAGEngine.

Features:
- Lazy SentenceTransformers model loading (thread-safe) + E5 'passage:'/'query:' prefixes.
- Dependency-injection friendly for offline unit testing without downloading models.
- FAISS IndexFlatIP over L2-normalized float32 vectors (exact cosine similarity).
- Atomic disk persistence (faiss_index.bin + chunks.pkl) via temp files + os.replace.
- Strict multi-tenant isolation by user_id and optional document_ids filtering prior to Top-K.
- Section-aware retrieval for explicit section queries (e.g., "phần 1", "chương 2", "mục 1.4").
- Clean document / source / user deletion with full IndexFlatIP rebuild and persistence.
"""
from __future__ import annotations

import logging
import os
import pickle
import re
import shutil
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

import faiss
import numpy as np

import config

logger = logging.getLogger(__name__)


def _l2_normalize(vectors: np.ndarray) -> np.ndarray:
    """Ensure contiguous float32 2D array with unit L2 norm (zero vectors remain zero)."""
    arr = np.ascontiguousarray(vectors, dtype="float32")
    if arr.size == 0:
        return arr
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    nonzero = norms > 1e-12
    out = arr.copy()
    np.divide(out, norms, out=out, where=nonzero)
    return np.ascontiguousarray(out, dtype="float32")


def _normalize_chunk(raw: Dict[str, Any], default_index: int = 0) -> Dict[str, Any]:
    """Normalize chunk metadata, filling defaults for legacy chunks missing newer fields."""
    chunk = dict(raw)
    doc_id = chunk.get("document_id")
    if doc_id is None and "doc_id" in chunk:
        doc_id = chunk.get("doc_id")
    chunk_index = chunk.get("chunk_index")
    if chunk_index is None:
        chunk_index = default_index
    else:
        chunk_index = int(chunk_index)

    chunk["text"] = str(chunk.get("text", ""))
    chunk["source"] = str(chunk.get("source", ""))
    chunk["section"] = chunk.get("section", None)
    chunk["page"] = chunk.get("page", None)
    chunk["chunk_index"] = chunk_index
    chunk["document_id"] = doc_id
    chunk["user_id"] = chunk.get("user_id", None)
    return chunk


def _resolve_embedding_dim(model: Any) -> int:
    """Resolve embedding dimension supporting both newer and legacy SentenceTransformer APIs."""
    new_fn = getattr(model, "get_embedding_dimension", None)
    if callable(new_fn):
        return int(new_fn())
    return int(model.get_sentence_embedding_dimension())


class Embedder:
    """SentenceTransformers embedding wrapper with lazy loading and E5 prefix support."""

    def __init__(
        self,
        model_name: str = config.EMBEDDING_MODEL,
        *,
        lazy: bool = True,
        model: Any = None,
        dim: Optional[int] = None,
    ) -> None:
        self.model_name: str = model_name
        self._e5: bool = "e5" in model_name.lower()
        self._lock = threading.RLock()
        self._model: Any = model
        self._dim: Optional[int] = int(dim) if dim is not None else None

        if self._model is not None and self._dim is None:
            self._dim = _resolve_embedding_dim(self._model)
        elif not lazy and self._model is None:
            self._ensure_model()

    def _ensure_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                model = SentenceTransformer(self.model_name)
                if self._e5:
                    model.max_seq_length = 512
                self._model = model
                if self._dim is None:
                    self._dim = _resolve_embedding_dim(model)
        return self._model

    @property
    def model(self) -> Any:
        return self._ensure_model()

    @property
    def dim(self) -> int:
        if self._dim is None:
            self._ensure_model()
        return int(self._dim)  # type: ignore[arg-type]

    @dim.setter
    def dim(self, value: int) -> None:
        self._dim = int(value)

    def _encode(self, texts: Sequence[str]) -> np.ndarray:
        model = self._ensure_model()
        vecs = model.encode(
            list(texts),
            batch_size=32,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        arr = np.asarray(vecs, dtype="float32")
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        return _l2_normalize(arr)

    def embed_passages(self, texts: List[str]) -> np.ndarray:
        """Encode document passages -> float32 (len(texts), dim), L2-normalized."""
        if not texts:
            return np.zeros((0, self.dim), dtype="float32")
        prepared = [("passage: " + t) if self._e5 else t for t in texts]
        return self._encode(prepared)

    def embed_query(self, text: str) -> np.ndarray:
        """Encode a single search query -> float32 (1, dim), L2-normalized."""
        prepared = ("query: " + text) if self._e5 else text
        return self._encode([prepared])


class VectorStore:
    """Thread-safe FAISS IndexFlatIP vector store with atomic persistence and tenant isolation."""

    def __init__(
        self,
        dim: int,
        index_path: Optional[str] = None,
        chunks_path: Optional[str] = None,
    ) -> None:
        if dim <= 0:
            raise ValueError("Chiều vector (dim) phải lớn hơn 0.")
        self.dim: int = int(dim)
        self.index_path: str = (
            index_path if index_path is not None else config.FAISS_INDEX_PATH
        )
        self.chunks_path: str = (
            chunks_path if chunks_path is not None else config.CHUNKS_PATH
        )
        self.chunks: List[Dict[str, Any]] = []
        self.index: faiss.IndexFlatIP = faiss.IndexFlatIP(self.dim)
        self.lock = threading.RLock()
        self.version: int = 0
        self.load()

    # ------------------------------------------------------------------ persistence
    def save(self) -> None:
        """Write both files and restore the previous index if metadata replacement fails."""
        with self.lock:
            for target_path in (self.index_path, self.chunks_path):
                parent = os.path.dirname(os.path.abspath(target_path))
                if parent:
                    os.makedirs(parent, exist_ok=True)

            suffix = f".{os.getpid()}.{threading.get_ident()}.tmp"
            idx_tmp = self.index_path + suffix
            chk_tmp = self.chunks_path + suffix
            idx_backup = idx_tmp + ".bak"
            index_replaced = False
            keep_backup = False
            try:
                faiss.write_index(self.index, idx_tmp)
                with open(chk_tmp, "wb") as f:
                    pickle.dump(self.chunks, f, protocol=pickle.HIGHEST_PROTOCOL)
                    f.flush()
                    os.fsync(f.fileno())
                if os.path.exists(self.index_path):
                    shutil.copyfile(self.index_path, idx_backup)
                os.replace(idx_tmp, self.index_path)
                index_replaced = True
                os.replace(chk_tmp, self.chunks_path)
            except Exception:
                if index_replaced:
                    try:
                        if os.path.exists(idx_backup):
                            os.replace(idx_backup, self.index_path)
                        else:
                            os.remove(self.index_path)
                    except OSError:
                        keep_backup = True
                        logger.exception(
                            "Không thể khôi phục chỉ mục FAISS từ %s", idx_backup
                        )
                raise
            finally:
                temp_files = (
                    (idx_tmp, chk_tmp)
                    if keep_backup
                    else (idx_tmp, chk_tmp, idx_backup)
                )
                for tmp_file in temp_files:
                    if os.path.exists(tmp_file):
                        try:
                            os.remove(tmp_file)
                        except OSError:
                            pass

    def load(self) -> None:
        """Load persisted index and metadata if valid; fill default fields for legacy metadata."""
        with self.lock:
            if not (
                os.path.exists(self.index_path) and os.path.exists(self.chunks_path)
            ):
                return
            try:
                index = faiss.read_index(self.index_path)
                with open(self.chunks_path, "rb") as f:
                    raw_chunks = pickle.load(f)
                if (
                    isinstance(raw_chunks, list)
                    and index.d == self.dim
                    and index.ntotal == len(raw_chunks)
                    and all(isinstance(c, dict) for c in raw_chunks)
                ):
                    self.index = index
                    self.chunks = [
                        _normalize_chunk(c, default_index=i)
                        for i, c in enumerate(raw_chunks)
                    ]
                else:
                    logger.warning(
                        "[VectorStore] Chỉ mục cũ không khớp dim/số lượng "
                        "(index.d=%s, dim=%s, ntotal=%s, chunks=%s). Tạo kho mới.",
                        getattr(index, "d", None),
                        self.dim,
                        getattr(index, "ntotal", None),
                        len(raw_chunks)
                        if isinstance(raw_chunks, list)
                        else type(raw_chunks).__name__,
                    )
                    self.index = faiss.IndexFlatIP(self.dim)
                    self.chunks = []
            except Exception as exc:
                logger.warning(
                    "[VectorStore] Không đọc được chỉ mục cũ (%s). Tạo kho mới.", exc
                )
                self.index = faiss.IndexFlatIP(self.dim)
                self.chunks = []

    # ------------------------------------------------------------------ mutations
    def add(self, chunks: List[Dict[str, Any]], vectors: np.ndarray) -> int:
        """Add L2-normalized vectors (float32, shape (N, dim)) + chunk metadata and persist."""
        if not chunks:
            if vectors is not None and np.asarray(vectors).size != 0:
                raise ValueError("Danh sách chunks rỗng nhưng vectors không rỗng.")
            return 0

        vecs = np.asarray(vectors, dtype="float32")
        if vecs.ndim == 1 and len(chunks) == 1:
            vecs = vecs.reshape(1, -1)
        if vecs.ndim != 2 or vecs.shape[1] != self.dim:
            raise ValueError(
                f"Kích thước vector không hợp lệ: kỳ vọng (*, {self.dim}), nhận được {vecs.shape}."
            )
        if vecs.shape[0] != len(chunks):
            raise ValueError(
                f"Số lượng vector ({vecs.shape[0]}) không khớp số chunk ({len(chunks)})."
            )

        vecs = _l2_normalize(vecs)
        normalized = [
            _normalize_chunk(c, default_index=i) for i, c in enumerate(chunks)
        ]

        with self.lock:
            start = len(self.chunks)
            self.index.add(vecs)
            self.chunks.extend(normalized)
            try:
                self.save()
            except Exception:
                self.index.remove_ids(
                    np.arange(start, self.index.ntotal, dtype=np.int64)
                )
                del self.chunks[start:]
                raise
            self.version += 1
        return len(normalized)

    def _rebuild_keep(self, keep_indices: List[int]) -> int:
        """Rebuild a clean IndexFlatIP retaining only keep_indices, increment version, and persist."""
        removed = len(self.chunks) - len(keep_indices)
        if removed <= 0:
            return 0

        new_index = faiss.IndexFlatIP(self.dim)
        if keep_indices:
            all_vecs = self.index.reconstruct_n(0, self.index.ntotal)
            kept_vecs = np.ascontiguousarray(all_vecs[keep_indices], dtype="float32")
            new_index.add(kept_vecs)
            new_chunks = [self.chunks[i] for i in keep_indices]
        else:
            new_chunks = []

        previous_index, previous_chunks = self.index, self.chunks
        self.index, self.chunks = new_index, new_chunks
        try:
            self.save()
        except Exception:
            self.index, self.chunks = previous_index, previous_chunks
            raise
        self.version += 1
        return removed

    def remove_document(
        self, document_id: int, user_id: Optional[int] = None
    ) -> int:
        """Remove all chunks matching document_id (and user_id if given), rebuild FAISS, persist."""
        with self.lock:
            keep = [
                i
                for i, c in enumerate(self.chunks)
                if not (
                    c.get("document_id") == document_id
                    and (user_id is None or c.get("user_id") == user_id)
                )
            ]
            return self._rebuild_keep(keep)

    def remove_source(
        self, source: str, user_id: Optional[int] = None
    ) -> int:
        """Remove all chunks matching source name (and user_id if given), rebuild FAISS, persist."""
        with self.lock:
            keep = [
                i
                for i, c in enumerate(self.chunks)
                if not (
                    c.get("source") == source
                    and (user_id is None or c.get("user_id") == user_id)
                )
            ]
            return self._rebuild_keep(keep)

    def clear_user(self, user_id: int) -> int:
        """Remove all chunks owned by user_id without affecting other users, rebuild FAISS, persist."""
        with self.lock:
            keep = [
                i for i, c in enumerate(self.chunks) if c.get("user_id") != user_id
            ]
            return self._rebuild_keep(keep)

    def clear(self) -> None:
        """Clear the entire index and persist."""
        with self.lock:
            self.index = faiss.IndexFlatIP(self.dim)
            self.chunks = []
            self.version += 1
            self.save()

    delete_document = remove_document
    delete_user_documents = clear_user
    reset = clear

    # ------------------------------------------------------------------ query & inspection
    def search(
        self,
        query_vec: np.ndarray,
        k: int,
        user_id: Optional[int] = None,
        document_ids: Optional[List[int]] = None,
    ) -> List[Tuple[Dict[str, Any], float]]:
        """Top-k cosine similarity search (descending) with strict pre-filtering by user_id/document_ids."""
        if k <= 0:
            return []

        qvec = np.asarray(query_vec, dtype="float32")
        if qvec.ndim == 1:
            qvec = qvec.reshape(1, -1)
        if qvec.ndim != 2 or qvec.shape[0] != 1 or qvec.shape[1] != self.dim:
            raise ValueError(
                f"Kích thước query vector không hợp lệ: kỳ vọng (1, {self.dim}), nhận được {qvec.shape}."
            )
        qvec = _l2_normalize(qvec)

        with self.lock:
            if self.index.ntotal == 0:
                return []

            allowed_doc_ids = set(document_ids) if document_ids is not None else None
            if allowed_doc_ids is not None and len(allowed_doc_ids) == 0:
                return []

            if user_id is None and allowed_doc_ids is None:
                n_results = min(int(k), self.index.ntotal)
                scores, ids = self.index.search(qvec, n_results)
                return [
                    (dict(self.chunks[idx]), float(score))
                    for score, idx in zip(scores[0], ids[0])
                    if idx != -1
                ]

            eligible = [
                i
                for i, c in enumerate(self.chunks)
                if (user_id is None or c.get("user_id") == user_id)
                and (
                    allowed_doc_ids is None
                    or c.get("document_id") in allowed_doc_ids
                )
            ]
            if not eligible:
                return []

            sub_vecs = np.ascontiguousarray(
                np.vstack([self.index.reconstruct(i) for i in eligible]),
                dtype="float32",
            )
            sub_index = faiss.IndexFlatIP(self.dim)
            sub_index.add(sub_vecs)
            n_results = min(int(k), len(eligible))
            scores, sub_ids = sub_index.search(qvec, n_results)
            return [
                (dict(self.chunks[eligible[sub_i]]), float(score))
                for score, sub_i in zip(scores[0], sub_ids[0])
                if sub_i != -1
            ]

    def count_chunks(self, user_id: Optional[int] = None) -> int:
        with self.lock:
            if user_id is None:
                return len(self.chunks)
            return sum(1 for c in self.chunks if c.get("user_id") == user_id)

    def documents(self, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Return [{"document_id": ..., "name": ..., "chunks": int}, ...]."""
        with self.lock:
            stats: Dict[Tuple[Any, str], int] = {}
            for c in self.chunks:
                if user_id is not None and c.get("user_id") != user_id:
                    continue
                key = (c.get("document_id"), str(c.get("source", "")))
                stats[key] = stats.get(key, 0) + 1
            return [
                {"document_id": doc_id, "name": name, "chunks": cnt}
                for (doc_id, name), cnt in stats.items()
            ]

    def __len__(self) -> int:
        with self.lock:
            return len(self.chunks)


class Retriever:
    """Semantic retriever combining query expansion, section-aware lookup, Embedder, and VectorStore."""

    _SECTION_TARGET_RE = re.compile(
        r"\b(phần|chương|mục)\s+(\d+(?:\.\d+)*|[ivxlcdm]+)\b",
        re.IGNORECASE,
    )

    def __init__(self, embedder: Embedder, store: VectorStore) -> None:
        self.embedder = embedder
        self.store = store

    @classmethod
    def build_query(
        cls,
        question: str,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """Expand short follow-up questions (< 8 words) unless the question specifies its own section."""
        q = (question or "").strip()
        if history and len(q.split()) < 8 and not cls._SECTION_TARGET_RE.search(q):
            prev = [
                str(m.get("content", "")).strip()
                for m in history
                if m.get("role") == "user" and str(m.get("content", "")).strip()
            ]
            if prev:
                return f"{prev[-1]} {q}".strip()
        return q

    def _search_by_section(
        self,
        query: str,
        qvec: np.ndarray,
        min_score: float,
        user_id: Optional[int],
        document_ids: Optional[List[int]],
        max_chunks: int = 30,
    ) -> List[Dict[str, Any]]:
        """Khi câu hỏi chỉ định rõ 'phần X' / 'chương X' / 'mục X.Y', gom đủ các đoạn thuộc mục đó theo đúng thứ tự."""
        matches = list(self._SECTION_TARGET_RE.finditer(query))
        if not matches:
            return []

        # Ưu tiên mục cụ thể (ví dụ "mục 1.4") trước mục lớn ("phần 1") nếu câu hỏi nêu cả hai
        selected = next((m for m in matches if m.group(1).lower() == "mục"), matches[0])
        kind = selected.group(1).lower()
        num = re.escape(selected.group(2))
        if kind == "mục":
            sec_re = re.compile(rf"(?:^|>\s*)(?:mục\s+)?{num}(?:\.|\b)", re.IGNORECASE)
        else:
            sec_re = re.compile(rf"\b{kind}\s+{num}\b", re.IGNORECASE)

        allowed_doc_ids = set(document_ids) if document_ids is not None else None
        if allowed_doc_ids is not None and len(allowed_doc_ids) == 0:
            return []

        with self.store.lock:
            if self.store.index.ntotal == 0:
                return []

            matched_indices: List[int] = []
            for idx, chunk in enumerate(self.store.chunks):
                if user_id is not None and chunk.get("user_id") != user_id:
                    continue
                if allowed_doc_ids is not None and chunk.get("document_id") not in allowed_doc_ids:
                    continue
                sec = str(chunk.get("section") or "")
                if sec and sec_re.search(sec):
                    matched_indices.append(idx)

            if not matched_indices:
                return []

            matched_indices.sort(
                key=lambda i: (
                    self.store.chunks[i].get("document_id") or 0,
                    int(self.store.chunks[i].get("chunk_index", i)),
                )
            )
            matched_indices = matched_indices[:max_chunks]

            hits: List[Dict[str, Any]] = []
            q_flat = _l2_normalize(qvec)[0]
            for i in matched_indices:
                vec = self.store.index.reconstruct(i)
                raw_score = float(np.dot(vec, q_flat))
                hits.append(
                    {
                        "chunk": dict(self.store.chunks[i]),
                        "score": raw_score,
                        "section_match": True,
                    }
                )
            return hits

    def search(
        self,
        question: str,
        history: Optional[List[Dict[str, Any]]] = None,
        top_k: int = config.TOP_K,
        min_score: float = config.MIN_SCORE,
        user_id: Optional[int] = None,
        document_ids: Optional[List[int]] = None,
    ) -> Dict[str, Any]:
        """Run semantic search with section-aware expansion and min_score filtering."""
        query = self.build_query(question, history)
        if not query:
            return {
                "query": "",
                "hits": [],
                "all_scores": [],
                "best_score": 0.0,
            }

        qvec = self.embedder.embed_query(query)

        section_hits = self._search_by_section(
            query,
            qvec,
            min_score=min_score,
            user_id=user_id,
            document_ids=document_ids,
            max_chunks=max(int(top_k), 30),
        )
        if section_hits:
            all_scores = [h["score"] for h in section_hits]
            return {
                "query": query,
                "hits": section_hits,
                "all_scores": all_scores,
                "best_score": max(all_scores),
            }

        results = self.store.search(
            qvec,
            top_k,
            user_id=user_id,
            document_ids=document_ids,
        )
        all_scores = [float(score) for _, score in results]
        hits = [
            {"chunk": chunk, "score": float(score)}
            for chunk, score in results
            if float(score) >= min_score
        ]
        return {
            "query": query,
            "hits": hits,
            "all_scores": all_scores,
            "best_score": all_scores[0] if all_scores else 0.0,
        }


class RAGEngine:
    """Unified facade combining Embedder, VectorStore, and Retriever with lazy initialization."""

    def __init__(
        self,
        embedder: Optional[Embedder] = None,
        store: Optional[VectorStore] = None,
        index_path: Optional[str] = None,
        chunks_path: Optional[str] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._index_path = index_path
        self._chunks_path = chunks_path
        self._embedder: Optional[Embedder] = embedder
        self._store: Optional[VectorStore] = store
        self._retriever: Optional[Retriever] = None

        if self._store is None and self._embedder is not None:
            self._store = VectorStore(
                dim=self._embedder.dim,
                index_path=self._index_path,
                chunks_path=self._chunks_path,
            )

    def _resolved_paths(self) -> Tuple[str, str]:
        idx_path = (
            self._index_path if self._index_path is not None else config.FAISS_INDEX_PATH
        )
        chk_path = (
            self._chunks_path if self._chunks_path is not None else config.CHUNKS_PATH
        )
        return idx_path, chk_path

    def _try_load_existing_store(self) -> Optional[VectorStore]:
        """Load persisted store from disk without forcing SentenceTransformer load if present."""
        if self._store is not None:
            return self._store
        idx_path, chk_path = self._resolved_paths()
        if not (os.path.exists(idx_path) and os.path.exists(chk_path)):
            return None
        with self._lock:
            if self._store is not None:
                return self._store
            try:
                index = faiss.read_index(idx_path)
                if index.d > 0:
                    self._store = VectorStore(
                        dim=int(index.d),
                        index_path=self._index_path,
                        chunks_path=self._chunks_path,
                    )
                    return self._store
            except Exception as exc:
                logger.warning(
                    "[RAGEngine] Không thể mở trước chỉ mục trên đĩa (%s).", exc
                )
        return None

    @property
    def embedder(self) -> Embedder:
        if self._embedder is None:
            with self._lock:
                if self._embedder is None:
                    self._embedder = Embedder(lazy=True)
        return self._embedder

    @property
    def store(self) -> VectorStore:
        if self._store is None:
            with self._lock:
                if self._store is None:
                    existing = self._try_load_existing_store()
                    if existing is None:
                        self._store = VectorStore(
                            dim=self.embedder.dim,
                            index_path=self._index_path,
                            chunks_path=self._chunks_path,
                        )
        return self._store

    def _ensure_store_for_embedder(self) -> VectorStore:
        """Ensure VectorStore is initialized and matches embedder.dim."""
        emb_dim = self.embedder.dim
        with self._lock:
            if self._store is None or self._store.dim != emb_dim:
                self._store = VectorStore(
                    dim=emb_dim,
                    index_path=self._index_path,
                    chunks_path=self._chunks_path,
                )
                self._retriever = None
            return self._store

    @property
    def retriever(self) -> Retriever:
        store = self._ensure_store_for_embedder()
        with self._lock:
            if (
                self._retriever is None
                or self._retriever.embedder is not self.embedder
                or self._retriever.store is not store
            ):
                self._retriever = Retriever(self.embedder, store)
            return self._retriever

    @property
    def version(self) -> int:
        store = self._try_load_existing_store()
        return store.version if store is not None else 0

    def index_chunks(self, chunks: List[Dict[str, Any]]) -> int:
        if not chunks:
            return 0
        texts: List[str] = []
        for c in chunks:
            body = str(c.get("text", ""))
            sec = str(c.get("section") or "").strip()
            if sec and not sec.lower().startswith("trang "):
                texts.append(f"{sec}\n{body}")
            else:
                texts.append(body)
        vectors = self.embedder.embed_passages(texts)
        store = self._ensure_store_for_embedder()
        return store.add(chunks, vectors)

    def remove_document(
        self, document_id: int, user_id: Optional[int] = None
    ) -> int:
        store = self._try_load_existing_store()
        if store is None:
            return 0
        return store.remove_document(document_id=document_id, user_id=user_id)

    def remove_source(
        self, source: str, user_id: Optional[int] = None
    ) -> int:
        store = self._try_load_existing_store()
        if store is None:
            return 0
        return store.remove_source(source=source, user_id=user_id)

    def clear_user(self, user_id: int) -> int:
        store = self._try_load_existing_store()
        if store is None:
            return 0
        return store.clear_user(user_id=user_id)

    def clear(self) -> None:
        store = self._try_load_existing_store()
        if store is None:
            return
        store.clear()

    delete_document = remove_document
    delete_user_documents = clear_user
    reset = clear

    def retrieve(
        self,
        question: str,
        history: Optional[List[Dict[str, Any]]] = None,
        top_k: int = config.TOP_K,
        min_score: float = config.MIN_SCORE,
        user_id: Optional[int] = None,
        document_ids: Optional[List[int]] = None,
    ) -> Dict[str, Any]:
        if self.count_chunks(user_id=user_id) == 0 and (
            self._embedder is None
            or (
                isinstance(self._embedder, Embedder)
                and self._embedder._model is None
            )
        ):
            query = Retriever.build_query(question, history)
            return {
                "query": query,
                "hits": [],
                "all_scores": [],
                "best_score": 0.0,
            }
        return self.retriever.search(
            question=question,
            history=history,
            top_k=top_k,
            min_score=min_score,
            user_id=user_id,
            document_ids=document_ids,
        )

    def count_chunks(self, user_id: Optional[int] = None) -> int:
        store = self._try_load_existing_store()
        if store is None:
            return 0
        return store.count_chunks(user_id=user_id)

    def list_indexed_documents(
        self, user_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        store = self._try_load_existing_store()
        if store is None:
            return []
        return store.documents(user_id=user_id)