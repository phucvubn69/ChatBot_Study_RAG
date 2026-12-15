"""Unit tests for core/rag_engine.py (Embedder, VectorStore, Retriever, RAGEngine)."""
from __future__ import annotations

import hashlib
import os
import pickle
import sys
import tempfile
import threading
import unittest

import numpy as np

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from core.rag_engine import Embedder, RAGEngine, Retriever, VectorStore


class _DummySTModel:
    """Offline stand-in for SentenceTransformer to test Embedder prefixing & normalization."""

    def __init__(self, dim: int = 16) -> None:
        self._dim = dim
        self.calls: list[list[str]] = []

    def get_sentence_embedding_dimension(self) -> int:
        return self._dim

    def encode(self, texts, **kwargs):
        self.calls.append(list(texts))
        out = []
        for t in texts:
            vec = np.zeros(self._dim, dtype="float32")
            for w in t.lower().split():
                idx = int(hashlib.md5(w.encode("utf-8")).hexdigest(), 16) % self._dim
                vec[idx] += 2.0  # intentionally unnormalized to verify _l2_normalize
            if np.linalg.norm(vec) == 0:
                vec[0] = 3.0
            out.append(vec)
        return np.array(out, dtype="float32")


class _DeterministicEmbedder:
    """Fast bag-of-words embedder for offline VectorStore / Retriever / RAGEngine tests."""

    def __init__(self, dim: int = 64) -> None:
        self.model_name = "fake-bow"
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype="float32")
        for w in text.lower().split():
            idx = int(hashlib.md5(w.encode("utf-8")).hexdigest(), 16) % self.dim
            v[idx] += 1.0
        n = np.linalg.norm(v)
        return (v / n).astype("float32") if n > 0 else v

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype="float32")
        return np.vstack([self._vec(t) for t in texts]).astype("float32")

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text).reshape(1, -1)


class TestEmbedder(unittest.TestCase):
    def test_lazy_init_does_not_load_model(self):
        emb = Embedder(model_name="intfloat/multilingual-e5-small", lazy=True)
        self.assertIsNone(emb._model)
        self.assertTrue(emb._e5)

    def test_e5_prefixes_and_l2_normalization(self):
        dummy = _DummySTModel(dim=16)
        emb = Embedder(model_name="intfloat/multilingual-e5-base", model=dummy)
        self.assertEqual(emb.dim, 16)

        p = emb.embed_passages(["xin chào rag", "faiss index"])
        self.assertEqual(p.dtype, np.float32)
        self.assertEqual(p.shape, (2, 16))
        self.assertTrue(np.allclose(np.linalg.norm(p, axis=1), 1.0, atol=1e-5))
        self.assertEqual(dummy.calls[-1], ["passage: xin chào rag", "passage: faiss index"])

        q = emb.embed_query("rag là gì")
        self.assertEqual(q.dtype, np.float32)
        self.assertEqual(q.shape, (1, 16))
        self.assertTrue(np.allclose(np.linalg.norm(q, axis=1), 1.0, atol=1e-5))
        self.assertEqual(dummy.calls[-1], ["query: rag là gì"])

    def test_non_e5_no_prefix_and_empty_passages(self):
        dummy = _DummySTModel(dim=8)
        emb = Embedder(model_name="all-MiniLM-L6-v2", model=dummy)
        self.assertFalse(emb._e5)

        empty = emb.embed_passages([])
        self.assertEqual(empty.shape, (0, 8))
        self.assertEqual(empty.dtype, np.float32)
        self.assertEqual(len(dummy.calls), 0)

        emb.embed_query("hello world")
        self.assertEqual(dummy.calls[-1], ["hello world"])


class TestVectorStore(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="test_rag_vs_")
        self.idx_path = os.path.join(self.tmpdir.name, "faiss_index.bin")
        self.chk_path = os.path.join(self.tmpdir.name, "chunks.pkl")

    def tearDown(self):
        self.tmpdir.cleanup()

    def _basis(self, dim: int, axis: int) -> np.ndarray:
        v = np.zeros((1, dim), dtype="float32")
        v[0, axis] = 1.0
        return v

    def test_invalid_dim_raises(self):
        with self.assertRaises(ValueError):
            VectorStore(dim=0, index_path=self.idx_path, chunks_path=self.chk_path)

    def test_add_persist_and_reload(self):
        store = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        chunks = [
            {"text": "doc A", "source": "a.pdf", "document_id": 1, "user_id": 10, "page": 1, "chunk_index": 0},
            {"text": "doc B", "source": "b.pdf", "document_id": 2, "user_id": 10, "page": 2, "chunk_index": 0},
        ]
        vecs = np.vstack([self._basis(4, 0), self._basis(4, 1)])
        added = store.add(chunks, vecs)
        self.assertEqual(added, 2)
        self.assertEqual(store.version, 1)
        self.assertEqual(len(store), 2)
        self.assertTrue(os.path.exists(self.idx_path))
        self.assertTrue(os.path.exists(self.chk_path))

        reloaded = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        self.assertEqual(len(reloaded), 2)
        res = reloaded.search(self._basis(4, 1), k=1, user_id=10)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0][0]["source"], "b.pdf")
        self.assertAlmostEqual(res[0][1], 1.0, places=5)

    def test_tenant_isolation_no_global_topk_crowding(self):
        """User 2 has many high-scoring chunks; User 1 search must STILL find User 1's chunk and never leak User 2."""
        store = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        q = self._basis(4, 0)

        # 10 chunks for user 2 with exact match (score 1.0)
        u2_chunks = [
            {"text": f"secret u2 {i}", "source": "secret.pdf", "document_id": 200, "user_id": 2, "chunk_index": i}
            for i in range(10)
        ]
        u2_vecs = np.repeat(q, 10, axis=0)
        store.add(u2_chunks, u2_vecs)

        # 1 chunk for user 1 with lower score (~0.707)
        u1_vec = np.array([[1.0, 1.0, 0.0, 0.0]], dtype="float32")
        u1_chunks = [
            {"text": "u1 study notes", "source": "notes.pdf", "document_id": 101, "user_id": 1, "chunk_index": 0}
        ]
        store.add(u1_chunks, u1_vec)

        res_u1 = store.search(q, k=3, user_id=1)
        self.assertEqual(len(res_u1), 1)
        self.assertEqual(res_u1[0][0]["user_id"], 1)
        self.assertEqual(res_u1[0][0]["document_id"], 101)
        self.assertGreater(res_u1[0][1], 0.7)

        # Non-existent user gets empty results
        self.assertEqual(store.search(q, k=3, user_id=999), [])

    def test_document_ids_filter_and_empty_list(self):
        store = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        q = self._basis(4, 0)
        store.add(
            [
                {"text": "d1", "source": "1.pdf", "document_id": 1, "user_id": 5},
                {"text": "d2", "source": "2.pdf", "document_id": 2, "user_id": 5},
            ],
            np.vstack([q, q]),
        )
        res = store.search(q, k=5, user_id=5, document_ids=[2])
        self.assertEqual([c["document_id"] for c, _ in res], [2])

        # Explicitly empty document_ids -> no matches
        self.assertEqual(store.search(q, k=5, user_id=5, document_ids=[]), [])

    def test_remove_document_rebuild_and_cross_user_protection(self):
        store = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        store.add(
            [
                {"text": "u1 d1", "source": "a.pdf", "document_id": 1, "user_id": 1},
                {"text": "u1 d2", "source": "b.pdf", "document_id": 2, "user_id": 1},
                {"text": "u2 d3", "source": "c.pdf", "document_id": 3, "user_id": 2},
            ],
            np.vstack([self._basis(4, 0), self._basis(4, 1), self._basis(4, 2)]),
        )
        v_before = store.version

        # User 2 cannot delete User 1's document 1
        removed_wrong = store.remove_document(document_id=1, user_id=2)
        self.assertEqual(removed_wrong, 0)
        self.assertEqual(len(store), 3)
        self.assertEqual(store.version, v_before)

        # User 1 deletes document 1 -> index rebuilt and persisted
        removed_ok = store.remove_document(document_id=1, user_id=1)
        self.assertEqual(removed_ok, 1)
        self.assertEqual(len(store), 2)
        self.assertEqual(store.version, v_before + 1)

        reloaded = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        self.assertEqual(len(reloaded), 2)
        self.assertEqual(reloaded.count_chunks(user_id=1), 1)
        self.assertEqual(reloaded.count_chunks(user_id=2), 1)
        # Ensure remaining vectors still match their exact basis directions
        res = reloaded.search(self._basis(4, 2), k=1, user_id=2)
        self.assertEqual(res[0][0]["document_id"], 3)
        self.assertAlmostEqual(res[0][1], 1.0, places=5)

    def test_clear_user_preserves_other_users(self):
        store = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        store.add(
            [
                {"text": "u1a", "source": "a.pdf", "document_id": 1, "user_id": 1},
                {"text": "u1b", "source": "b.pdf", "document_id": 2, "user_id": 1},
                {"text": "u2a", "source": "c.pdf", "document_id": 3, "user_id": 2},
            ],
            np.vstack([self._basis(4, 0), self._basis(4, 1), self._basis(4, 2)]),
        )
        removed = store.clear_user(1)
        self.assertEqual(removed, 2)
        self.assertEqual(store.count_chunks(1), 0)
        self.assertEqual(store.count_chunks(2), 1)

        reloaded = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        self.assertEqual(reloaded.documents(user_id=2), [{"document_id": 3, "name": "c.pdf", "chunks": 1}])
        self.assertEqual(reloaded.documents(user_id=1), [])

    def test_legacy_metadata_backfill_and_corrupted_disk_recovery(self):
        store = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        store.add([{"text": "legacy text", "source": "old.pdf"}], self._basis(4, 0))
        # Overwrite chunks.pkl with legacy minimal dict missing user_id/document_id/chunk_index
        with open(self.chk_path, "wb") as f:
            pickle.dump([{"text": "legacy text", "source": "old.pdf"}], f)

        reloaded = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        self.assertEqual(len(reloaded), 1)
        self.assertIsNone(reloaded.chunks[0]["user_id"])
        self.assertIsNone(reloaded.chunks[0]["document_id"])
        self.assertEqual(reloaded.chunks[0]["chunk_index"], 0)

        # Corrupt chunks file -> recovers to empty store without crashing
        with open(self.chk_path, "wb") as f:
            f.write(b"not-valid-pickle")
        recovered = VectorStore(dim=4, index_path=self.idx_path, chunks_path=self.chk_path)
        self.assertEqual(len(recovered), 0)

    def test_thread_safety_concurrent_add_search_delete(self):
        store = VectorStore(dim=8, index_path=self.idx_path, chunks_path=self.chk_path)
        errors: list[Exception] = []

        def worker(uid: int):
            try:
                for i in range(5):
                    v = np.zeros((1, 8), dtype="float32")
                    v[0, (uid + i) % 8] = 1.0
                    doc_id = uid * 100 + i
                    store.add(
                        [{"text": f"u{uid} d{i}", "source": f"{i}.pdf", "document_id": doc_id, "user_id": uid}],
                        v,
                    )
                    store.search(v, k=3, user_id=uid)
                store.remove_document(uid * 100, user_id=uid)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(u,)) for u in range(1, 5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(len(store), 4 * 4)


class TestRetrieverAndRAGEngine(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="test_rag_eng_")
        self.idx_path = os.path.join(self.tmpdir.name, "faiss_index.bin")
        self.chk_path = os.path.join(self.tmpdir.name, "chunks.pkl")

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_build_query_followup_expansion(self):
        history = [
            {"role": "user", "content": "Kiến trúc RAG hoạt động như thế nào?"},
            {"role": "assistant", "content": "RAG gồm Retriever và Generator."},
        ]
        # Short follow-up (< 8 words) -> expanded with previous user turn
        expanded = Retriever.build_query("Nó có ưu điểm gì?", history)
        self.assertIn("Kiến trúc RAG", expanded)
        self.assertIn("ưu điểm gì", expanded)

        # Long standalone question (>= 8 words) -> not expanded
        long_q = "Hãy giải thích chi tiết cơ chế chia đoạn văn bản với overlap trong FAISS"
        self.assertEqual(Retriever.build_query(long_q, history), long_q)

        # Short explicit section query -> must NOT merge previous section turn
        sec_history = [
            {"role": "user", "content": "Tóm tắt phần 1"},
            {"role": "assistant", "content": "Nội dung phần 1..."},
        ]
        self.assertEqual(Retriever.build_query("Tóm tắt phần 2", sec_history), "Tóm tắt phần 2")

    def test_section_search_keeps_raw_score_and_marks_section_match(self):
        emb = _DeterministicEmbedder(dim=64)
        engine = RAGEngine(embedder=emb, index_path=self.idx_path, chunks_path=self.chk_path)
        engine.index_chunks(
            [
                {
                    "text": "Nội dung hoàn toàn khác biệt về toán học xác suất",
                    "source": "doc.docx",
                    "section": "Phần 2 > Mục 2.1",
                    "page": 2,
                    "chunk_index": 0,
                    "document_id": 1,
                    "user_id": 1,
                }
            ]
        )
        res = engine.retrieve("Tóm tắt phần 2", user_id=1, min_score=0.80)
        self.assertEqual(len(res["hits"]), 1)
        self.assertTrue(res["hits"][0].get("section_match"))
        # Score must reflect true cosine similarity, NOT artificially bumped to min_score (0.80)
        self.assertLess(res["hits"][0]["score"], 0.80)

    def test_rag_engine_lazy_empty_retrieve_and_full_lifecycle(self):
        # Empty engine should not load SentenceTransformer on retrieve/count
        lazy_engine = RAGEngine(index_path=self.idx_path, chunks_path=self.chk_path)
        self.assertEqual(lazy_engine.count_chunks(), 0)
        empty_res = lazy_engine.retrieve("RAG là gì?", user_id=1)
        self.assertEqual(empty_res["hits"], [])
        self.assertEqual(empty_res["best_score"], 0.0)
        self.assertIsNone(lazy_engine._embedder)

        # Full DI lifecycle
        emb = _DeterministicEmbedder(dim=64)
        engine = RAGEngine(embedder=emb, index_path=self.idx_path, chunks_path=self.chk_path)
        chunks = [
            {
                "text": "Hệ thống RAG gồm thành phần Retriever tìm kiếm và Generator sinh câu trả lời",
                "source": "rag.docx",
                "section": "Kiến trúc",
                "page": None,
                "chunk_index": 0,
                "document_id": 10,
                "user_id": 1,
            },
            {
                "text": "FAISS hỗ trợ chỉ mục IndexFlatIP và HNSW tốc độ cao",
                "source": "faiss.pdf",
                "section": "Trang 2",
                "page": 2,
                "chunk_index": 0,
                "document_id": 11,
                "user_id": 1,
            },
            {
                "text": "Bí mật riêng tư của người dùng hai về tài chính",
                "source": "private.pdf",
                "section": "Trang 1",
                "page": 1,
                "chunk_index": 0,
                "document_id": 20,
                "user_id": 2,
            },
        ]
        self.assertEqual(engine.index_chunks(chunks), 3)
        self.assertEqual(engine.count_chunks(user_id=1), 2)
        self.assertEqual(engine.count_chunks(user_id=2), 1)

        found = engine.retrieve("thành phần Retriever Generator RAG", user_id=1, min_score=0.25)
        self.assertGreaterEqual(len(found["hits"]), 1)
        self.assertEqual(found["hits"][0]["chunk"]["document_id"], 10)
        self.assertTrue(all(h["chunk"]["user_id"] == 1 for h in found["hits"]))

        # Out-of-domain query -> below min_score -> empty hits
        miss = engine.retrieve("công thức nấu phở bò", user_id=1, min_score=0.5)
        self.assertEqual(miss["hits"], [])

        # Delete document 10 -> no longer retrieved even after reload
        self.assertEqual(engine.remove_document(10, user_id=1), 1)
        reloaded = RAGEngine(embedder=emb, index_path=self.idx_path, chunks_path=self.chk_path)
        after_del = reloaded.retrieve("Retriever Generator", user_id=1, min_score=0.1)
        self.assertNotIn(10, [h["chunk"]["document_id"] for h in after_del["hits"]])
        self.assertEqual(reloaded.count_chunks(user_id=1), 1)
        self.assertEqual(reloaded.count_chunks(user_id=2), 1)


if __name__ == "__main__":
    unittest.main()
