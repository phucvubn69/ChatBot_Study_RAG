"""Unit tests for core/chatbot_service.py (GeminiClient, ChatbotService, citations, abstain, cache, retry)."""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import types
import unittest

import numpy as np

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from core.chatbot_service import (
    NO_DOCS_MSG,
    NOT_FOUND_MSG,
    SYSTEM_PROMPT,
    ChatbotService,
    GeminiClient,
    LLMError,
)
from core.rag_engine import RAGEngine


class _FakeModelsAPI:
    def __init__(self, behaviors: list):
        self.behaviors = list(behaviors)
        self.calls: list[dict] = []

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        action = self.behaviors.pop(0) if len(self.behaviors) > 1 else self.behaviors[0]
        if isinstance(action, Exception):
            raise action
        return action


class _FakeGenAIClient:
    def __init__(self, behaviors: list):
        self.models = _FakeModelsAPI(behaviors)


class _StatusError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class _FakeEmbedder:
    def __init__(self, dim: int = 128) -> None:
        self.model_name = "fake-bow"
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype="float32")
        for w in text.lower().split():
            v[int(hashlib.md5(w.encode("utf-8")).hexdigest(), 16) % self.dim] += 1.0
        n = np.linalg.norm(v)
        return (v / n).astype("float32") if n > 0 else v

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        return np.vstack([self._vec(t) for t in texts]).astype("float32") if texts else np.zeros((0, self.dim), dtype="float32")

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text).reshape(1, -1)


class _SpyLLM:
    def __init__(self, reply: str = "RAG gồm Retriever và Generator [Nguồn 1]."):
        self.reply = reply
        self.prompts: list[str] = []

    def generate(self, prompt: str, **kwargs) -> str:
        self.prompts.append(prompt)
        return self.reply


class TestGeminiClient(unittest.TestCase):
    def test_missing_or_placeholder_api_key_raises_llm_error(self):
        for bad in ("", "   ", "your_api_key_here", "CHANGEME"):
            with self.assertRaises(LLMError):
                GeminiClient(api_key=bad)

    def test_retry_exponential_backoff_on_transient_error(self):
        sleeps: list[float] = []
        fake = _FakeGenAIClient(
            [
                _StatusError("503 Service Unavailable", code=503),
                _StatusError("429 Resource Exhausted", code=429),
                types.SimpleNamespace(text="Câu trả lời thành công [Nguồn 1]"),
            ]
        )
        client = GeminiClient(
            model="gemini-2.5-flash",
            max_retries=3,
            client=fake,
            sleep_fn=sleeps.append,
        )
        out = client.generate("Test prompt")
        self.assertEqual(out, "Câu trả lời thành công [Nguồn 1]")
        self.assertEqual(len(fake.models.calls), 3)
        self.assertEqual(sleeps, [1.0, 2.0])

    def test_non_retryable_401_403_404_fail_immediately(self):
        for code, expected_word in [(401, "API key"), (403, "API key"), (404, "mô hình")]:
            sleeps: list[float] = []
            fake = _FakeGenAIClient([_StatusError(f"Error {code}", code=code)])
            client = GeminiClient(
                model="gemini-missing",
                max_retries=3,
                client=fake,
                sleep_fn=sleeps.append,
            )
            with self.assertRaises(LLMError) as ctx:
                client.generate("Test prompt")
            self.assertIn(expected_word, str(ctx.exception))
            self.assertEqual(len(fake.models.calls), 1)
            self.assertEqual(sleeps, [])

    def test_empty_response_raises_llm_error_and_redacts_key_in_errors(self):
        fake_empty = _FakeGenAIClient([types.SimpleNamespace(text="", candidates=[])])
        client_empty = GeminiClient(client=fake_empty, max_retries=1)
        with self.assertRaises(LLMError):
            client_empty.generate("Test")

        # Ensure leaked AIza... token in unexpected error string is redacted
        fake_secret = "AIza" + "SyAbCdEfGhIjKlMnOpQrStUvWxYz123456"
        fake_err = _FakeGenAIClient([RuntimeError(f"Unexpected upstream trace {fake_secret}")])
        client_err = GeminiClient(client=fake_err, max_retries=1, sleep_fn=lambda _: None)
        with self.assertRaises(LLMError) as ctx:
            client_err.generate("Test")
        self.assertNotIn(fake_secret, str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))


class TestChatbotService(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory(prefix="test_chatbot_")
        self.idx_path = os.path.join(self.tmpdir.name, "faiss_index.bin")
        self.chk_path = os.path.join(self.tmpdir.name, "chunks.pkl")
        self.rag = RAGEngine(
            embedder=_FakeEmbedder(dim=128),
            index_path=self.idx_path,
            chunks_path=self.chk_path,
        )
        self.llm = _SpyLLM()
        self.service = ChatbotService(rag_engine=self.rag, llm_client=self.llm, cache_size=4)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_returns_only_cited_sources_and_rejects_invalid_references(self):
        self.rag.index_chunks([
            {"text": "Retriever Generator RAG", "source": "rag.pdf", "page": page,
             "document_id": 1, "user_id": 1}
            for page in (1, 2)
        ])
        question = "Retriever Generator RAG"
        options = {"user_id": 1, "min_score": 0.2, "history": [{"role": "user", "content": "RAG"}]}
        self.llm.reply = "RAG có hai thành phần [Nguồn 2]."
        result = self.service.ask(question, **options)
        self.assertFalse(result["abstained"])
        self.assertEqual([source["index"] for source in result["sources"]], [2])
        self.assertIn(result["sources"][0]["page"], (1, 2))

        for answer in ("RAG có hai thành phần.", "RAG có hai thành phần [Nguồn 1] [Nguồn 3]."):
            with self.subTest(answer=answer):
                self.llm.reply = answer
                result = self.service.ask(question, **options)
                self.assertTrue(result["abstained"])
                self.assertEqual(result["sources"], [])

    def test_prompt_formatting_citations_and_history_bounds(self):
        hits = [
            {
                "chunk": {
                    "document_id": 1,
                    "source": "giao_trinh.pdf",
                    "section": "Trang 3",
                    "page": 3,
                    "text": "A" * 450,
                },
                "score": 0.87654,
            },
            {
                "chunk": {
                    "document_id": 2,
                    "source": "rag.docx",
                    "section": "Chương 1 > Kiến trúc",
                    "page": None,
                    "text": "Retriever tìm đoạn liên quan.",
                },
                "score": 0.72,
            },
        ]
        history = [
            {"role": "user", "content": f"Lượt {i} " + ("x" * 700)}
            for i in range(12)
        ]
        prompt = ChatbotService.build_prompt("RAG là gì?", hits, history)
        # Avoid redundant "mục: Trang 3, trang 3"
        self.assertIn("[Nguồn 1] (giao_trinh.pdf, trang 3)", prompt)
        self.assertNotIn("mục: Trang 3", prompt)
        self.assertIn("[Nguồn 2] (rag.docx, mục: Chương 1 > Kiến trúc)", prompt)
        self.assertIn("LỊCH SỬ HỘI THOẠI:", prompt)
        # Oldest turns trimmed
        self.assertNotIn("Lượt 0 ", prompt)
        # Individual history messages truncated to <= 600 chars
        for line in prompt.split("\n"):
            if line.startswith("Người dùng: "):
                self.assertLessEqual(len(line), len("Người dùng: ") + 600)

        # format_sources truncates text at 400 + ellipsis and rounds score to 3 decimals
        sources = ChatbotService.format_sources(hits)
        self.assertEqual(len(sources), 2)
        self.assertEqual(sources[0]["index"], 1)
        self.assertEqual(sources[0]["score"], 0.877)
        self.assertTrue(sources[0]["text"].endswith("…"))
        self.assertEqual(len(sources[0]["text"]), 401)
        self.assertEqual(sources[1]["document_id"], 2)
        self.assertIn("SYSTEM_PROMPT", "SYSTEM_PROMPT")
        self.assertIn("[Nguồn", SYSTEM_PROMPT)

    def test_abstain_when_no_docs_and_when_below_threshold_without_calling_llm(self):
        # Empty store -> NO_DOCS_MSG, LLM never called
        r0 = self.service.ask("RAG là gì?", user_id=1)
        self.assertTrue(r0["abstained"])
        self.assertEqual(r0["answer"], NO_DOCS_MSG)
        self.assertEqual(r0["sources"], [])
        self.assertEqual(len(self.llm.prompts), 0)

        # Index user 1 doc
        self.rag.index_chunks(
            [
                {
                    "text": "Hệ thống RAG gồm thành phần Retriever và Generator dựa trên FAISS",
                    "source": "rag.docx",
                    "section": "Kiến trúc",
                    "page": None,
                    "chunk_index": 0,
                    "document_id": 10,
                    "user_id": 1,
                }
            ]
        )

        # User 2 still has no docs -> NO_DOCS_MSG
        r_u2 = self.service.ask("Retriever Generator", user_id=2)
        self.assertTrue(r_u2["abstained"])
        self.assertEqual(r_u2["answer"], NO_DOCS_MSG)
        self.assertEqual(len(self.llm.prompts), 0)

        # Unrelated question for user 1 -> below threshold -> NOT_FOUND_MSG, zero LLM calls
        r_miss = self.service.ask("công thức nấu phở bò hà nội", user_id=1, min_score=0.6)
        self.assertTrue(r_miss["abstained"])
        self.assertEqual(r_miss["answer"], NOT_FOUND_MSG)
        self.assertEqual(r_miss["sources"], [])
        self.assertEqual(len(self.llm.prompts), 0)

    def test_ask_answer_cache_invalidation_eval_mode_and_llm_self_abstain(self):
        self.rag.index_chunks(
            [
                {
                    "text": "Hệ thống RAG gồm thành phần Retriever và Generator giúp giảm ảo giác",
                    "source": "rag.docx",
                    "section": "Kiến trúc RAG",
                    "page": 1,
                    "chunk_index": 0,
                    "document_id": 10,
                    "user_id": 1,
                }
            ]
        )

        # use_llm=False mode for evaluate.py
        eval_res = self.service.ask("Retriever Generator RAG", user_id=1, use_llm=False, min_score=0.2)
        self.assertFalse(eval_res["abstained"])
        self.assertEqual(eval_res["answer"], "")
        self.assertEqual(len(eval_res["sources"]), 1)
        self.assertEqual(len(self.llm.prompts), 0)

        # First real call -> calls LLM, cached=False
        r1 = self.service.ask("Retriever Generator RAG", user_id=1, min_score=0.2)
        self.assertFalse(r1["abstained"])
        self.assertFalse(r1["cached"])
        self.assertEqual(len(self.llm.prompts), 1)
        self.assertEqual(r1["sources"][0]["source"], "rag.docx")

        # Repeat standalone call -> served from cache without calling LLM again
        r2 = self.service.ask("  retriever   generator rag ", user_id=1, min_score=0.2)
        self.assertTrue(r2["cached"])
        self.assertEqual(len(self.llm.prompts), 1)

        # Follow-up with history -> bypasses standalone cache and passes history into prompt
        r3 = self.service.ask(
            "Retriever Generator RAG",
            history=[{"role": "user", "content": "Câu trước"}],
            user_id=1,
            min_score=0.2,
        )
        self.assertFalse(r3["cached"])
        self.assertEqual(len(self.llm.prompts), 2)
        self.assertIn("LỊCH SỬ HỘI THOẠI:", self.llm.prompts[-1])

        # Deleting document invalidates cache and changes outcome to NO_DOCS_MSG
        self.service.delete_document_vectors(10, user_id=1)
        r4 = self.service.ask("Retriever Generator RAG", user_id=1, min_score=0.2)
        self.assertTrue(r4["abstained"])
        self.assertEqual(r4["answer"], NO_DOCS_MSG)

        # Re-index and verify LLM self-abstention clears sources & marks abstained=True
        self.rag.index_chunks(
            [
                {
                    "text": "Hệ thống RAG gồm thành phần Retriever và Generator",
                    "source": "rag.docx",
                    "section": "Kiến trúc",
                    "page": 1,
                    "chunk_index": 0,
                    "document_id": 11,
                    "user_id": 1,
                }
            ]
        )
        self.llm.reply = "Hệ thống chưa tìm thấy thông tin phù hợp trong các tài liệu đã tải lên để trả lời câu hỏi này."
        r_self_abstain = self.service.ask("Retriever Generator", user_id=1, min_score=0.2)
        self.assertTrue(r_self_abstain["abstained"])
        self.assertEqual(r_self_abstain["sources"], [])


if __name__ == "__main__":
    unittest.main()
