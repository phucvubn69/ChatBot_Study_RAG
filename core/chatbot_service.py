"""Dịch vụ LLM & Chatbot RAG sử dụng Google Gemini API (`google-genai` SDK).

Cung cấp:
- `LLMError`: ngoại lệ đã chuẩn hoá thông báo tiếng Việt thân thiện.
- `GeminiClient`: wrapper cho `google.genai.Client` với exponential backoff retry,
  Model Fallback, Cooldown tạm cách ly model quá tải và Timeout chủ động.
- `ChatbotService`: điều phối nạp tài liệu, truy xuất FAISS, kiểm soát ảo giác
  (Abstain), chuẩn hoá & xác thực trích dẫn `[Nguồn i]`, lịch sử hội thoại và LRU cache.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

import config

logger = logging.getLogger(__name__)

try:
    from core.document_processor import DocumentProcessor
except ImportError:  # pragma: no cover
    DocumentProcessor = None  # type: ignore[assignment,misc]

try:
    from core.rag_engine import RAGEngine
except ImportError:  # pragma: no cover
    RAGEngine = None  # type: ignore[assignment,misc]


NOT_FOUND_MSG: str = (
    "Hệ thống chưa tìm thấy thông tin phù hợp trong các tài liệu đã tải lên để trả lời "
    "câu hỏi này. Bạn có thể diễn đạt lại câu hỏi hoặc tải thêm tài liệu liên quan."
)

NO_DOCS_MSG: str = (
    "Bạn chưa tải tài liệu nào. Hãy tải lên file PDF hoặc DOCX trước khi đặt câu hỏi."
)

SYSTEM_PROMPT: str = """Bạn là trợ lý học tập chuyên hỏi đáp dựa trên tài liệu (RAG). Hãy tuân thủ nghiêm ngặt các quy tắc sau:
1. CHỈ sử dụng thông tin có trong phần NGỮ CẢNH được cung cấp để trả lời. Tuyệt đối KHÔNG dùng kiến thức bên ngoài, KHÔNG suy diễn, KHÔNG bịa đặt sự kiện hay số liệu ngoài tài liệu.
2. Nếu NGỮ CẢNH không chứa đủ thông tin để trả lời câu hỏi, hãy từ chối thẳng thắn bằng đúng một câu: "Hệ thống chưa tìm thấy thông tin phù hợp trong các tài liệu đã tải lên để trả lời câu hỏi này."
3. Luôn trả lời bằng tiếng Việt đầy đủ, chi tiết, chính xác, mạch lạc, có cấu trúc (tổng hợp đủ tất cả các mục lớn/nhỏ liên quan trong NGỮ CẢNH). Nếu nội dung gốc là bảng (như mục 1.8 Lỗi thường gặp / Nguyên nhân / Cách khắc phục, bảng thuộc tính, bảng bước làm, bảng điểm...), BẮT BUỘC kẻ bảng Markdown chuẩn (`| Cột 1 | Cột 2 |` và dòng `| --- | --- |`), giữ đủ mọi dòng từ tất cả các nguồn liên quan, KHÔNG chuyển thành gạch đầu dòng. Tuyệt đối KHÔNG dùng LaTeX (như $\rightarrow$); dùng trực tiếp ký tự Unicode (→, ≥, ≤).
4. Bắt buộc trích dẫn nguồn cho các ý chính theo định dạng [Nguồn i] (mỗi nguồn một ngoặc vuông riêng, ví dụ [Nguồn 1] [Nguồn 2]) kèm tên tài liệu và số trang/mục (nếu có trong NGỮ CẢNH), ví dụ: [Nguồn 1] (giao_trinh.pdf, trang 3).
5. Phần LỊCH SỬ HỘI THOẠI chỉ dùng để hiểu ngữ cảnh tham chiếu của câu hỏi nối tiếp (ví dụ "nó", "ý đó", "phần trên"), tuyệt đối KHÔNG dùng làm nguồn kiến thức thay cho NGỮ CẢNH."""


_ABSTAIN_STRONG_PATTERNS: Tuple[str, ...] = (
    "hệ thống chưa tìm thấy thông tin phù hợp",
    "chưa tìm thấy thông tin phù hợp trong các tài liệu",
    "chưa tìm thấy thông tin phù hợp trong tài liệu",
    "không tìm thấy thông tin phù hợp trong các tài liệu",
    "không tìm thấy thông tin phù hợp trong tài liệu",
)

_ABSTAIN_SECONDARY_PATTERNS: Tuple[str, ...] = (
    "ngữ cảnh không chứa đủ thông tin",
    "ngữ cảnh không có thông tin",
    "tài liệu không chứa thông tin",
    "tài liệu đã tải lên không có thông tin",
    "tài liệu không đề cập đến",
    "không đủ thông tin trong tài liệu",
    "không có thông tin liên quan trong tài liệu",
)

_PLACEHOLDER_KEYS = {"", "your_api_key_here", "your-api-key-here", "changeme"}
_GEMINI_KEY_PATTERN = re.compile(r"(?:AIza|AQ\.)[0-9A-Za-z_\-\.]{20,}")
_SOURCE_BLOCK_PATTERN = re.compile(r"\[Nguồn\s+([0-9,\s]+)\]")
_LATEX_SYMBOL_MAP: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"\$\s*\\rightarrow\s*\$"), "→"),
    (re.compile(r"\$\s*\\leftarrow\s*\$"), "←"),
    (re.compile(r"\$\s*\\leftrightarrow\s*\$"), "↔"),
    (re.compile(r"\$\s*\\ge(?:q)?\s*\$"), "≥"),
    (re.compile(r"\$\s*\\le(?:q)?\s*\$"), "≤"),
    (re.compile(r"\$\s*\\neq?\s*\$"), "≠"),
    (re.compile(r"\$\s*\\times\s*\$"), "×"),
    (re.compile(r"\$\s*\\approx\s*\$"), "≈"),
)
_DEFAULT_FALLBACK_MODELS: Tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
)


def _load_fallback_models(override: Optional[Sequence[str]] = None) -> Tuple[str, ...]:
    """Đọc danh sách model dự phòng từ tham số truyền vào hoặc biến môi trường GEMINI_FALLBACK_MODELS."""
    if override is not None:
        return tuple(m.strip() for m in override if m and m.strip())
    raw_env = os.getenv("GEMINI_FALLBACK_MODELS", "").strip()
    if raw_env:
        parsed = tuple(m.strip() for m in raw_env.split(",") if m.strip())
        if parsed:
            return parsed
    return _DEFAULT_FALLBACK_MODELS


class LLMError(Exception):
    """Lỗi gọi Gemini API đã chuẩn hoá sang thông báo tiếng Việt thân thiện."""


class GeminiClient:
    """Wrapper cho `google-genai` SDK với exponential backoff, model fallback, cooldown và timeout."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        max_retries: Optional[int] = None,
        client: Optional[Any] = None,
        sleep_fn: Optional[Callable[[float], None]] = None,
        fallback_models: Optional[Sequence[str]] = None,
        cooldown_seconds: float = 60.0,
        timeout_ms: Optional[int] = None,
    ) -> None:
        self.model: str = (model or config.GEMINI_MODEL).strip()
        retries = config.GEMINI_MAX_RETRIES if max_retries is None else max_retries
        self.max_retries: int = max(1, int(retries))
        self._sleep: Callable[[float], None] = sleep_fn or time.sleep
        self.fallback_models: Tuple[str, ...] = _load_fallback_models(fallback_models)
        self.cooldown_seconds: float = max(0.0, float(cooldown_seconds))
        self._cooldown_until: Dict[str, float] = {}
        self._cooldown_lock = threading.Lock()
        self.last_model_used: str = self.model

        if client is not None:
            self.client = client
            return

        resolved_key = (config.GEMINI_API_KEY if api_key is None else api_key) or ""
        resolved_key = resolved_key.strip()
        if resolved_key.lower() in _PLACEHOLDER_KEYS:
            raise LLMError(
                "Chưa cấu hình GEMINI_API_KEY. Hãy điền khóa API hợp lệ vào file .env (xem .env.example)."
            )

        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise LLMError(
                "Chưa cài đặt thư viện `google-genai`. Vui lòng cài đặt lại môi trường Python."
            ) from exc

        resolved_timeout = timeout_ms
        if resolved_timeout is None:
            raw_to = os.getenv("GEMINI_TIMEOUT_MS", "30000").strip()
            resolved_timeout = int(raw_to) if raw_to.isdigit() else 30000

        try:
            try:
                http_opts = (
                    types.HttpOptions(timeout=resolved_timeout)
                    if resolved_timeout > 0
                    else None
                )
                self.client = genai.Client(api_key=resolved_key, http_options=http_opts)
            except TypeError:
                self.client = genai.Client(api_key=resolved_key)
        except Exception as exc:  # noqa: BLE001
            friendly, _ = self._classify_error(exc)
            raise LLMError(friendly) from exc

    def _classify_error(
        self, exc: Exception, model_name: Optional[str] = None
    ) -> Tuple[str, bool]:
        """Phân loại ngoại lệ Gemini thành `(thông_báo_tiếng_Việt, có_nên_retry)`."""
        active_model = model_name or self.model
        status_code = getattr(exc, "code", None)
        if status_code is None:
            status_code = getattr(exc, "status_code", None)
        status_str = str(getattr(exc, "status", "") or "").lower()
        msg = str(exc or "").lower()
        combined = f"{status_str} {msg}"

        def _has_code(*codes: str) -> bool:
            return any(re.search(rf"\b{c}\b", msg) is not None for c in codes)

        # 1) Kiểm tra Quota / Rate Limit (429) TRƯỚC để tránh cụm "api key" trong lỗi quota bắt nhầm
        if (
            status_code == 429
            or "resource_exhausted" in combined
            or "quota" in combined
            or "rate limit" in combined
            or "rate_limit" in combined
            or "too many requests" in combined
            or _has_code("429")
        ):
            return (
                "Đã vượt giới hạn yêu cầu (quota/rate limit) của Gemini API. "
                "Vui lòng thử lại sau ít phút.",
                True,
            )

        # 2) Lỗi xác thực / API key (401/403) -> KHÔNG retry
        if (
            status_code in (401, 403)
            or "api_key_invalid" in combined
            or "api key not valid" in combined
            or "invalid api key" in combined
            or "api key expired" in combined
            or "api key" in combined
            or "unauthenticated" in combined
            or "permission_denied" in combined
            or "permission denied" in combined
            or _has_code("401", "403")
        ):
            return (
                "API key Gemini không hợp lệ, đã hết hạn hoặc không có quyền truy cập. "
                "Vui lòng kiểm tra GEMINI_API_KEY trong file .env.",
                False,
            )

        # 3) Lỗi sai tên mô hình (404) -> KHÔNG retry ở model chính
        if (
            status_code == 404
            or "not_found" in combined
            or "not found" in combined
            or _has_code("404")
        ):
            return (
                f"Không tìm thấy mô hình Gemini '{active_model}'. "
                "Vui lòng kiểm tra cấu hình GEMINI_MODEL trong file .env.",
                False,
            )

        # 4) Lỗi yêu cầu không hợp lệ (400) -> KHÔNG retry
        if status_code == 400 or "invalid_argument" in combined or "bad request" in combined:
            return (
                "Yêu cầu gửi tới Gemini API không hợp lệ (có thể nội dung vượt giới hạn đầu vào). "
                "Vui lòng rút gọn câu hỏi hoặc giảm số lượng đoạn ngữ cảnh.",
                False,
            )

        # 5) Lỗi mạng, hết thời gian chờ, máy chủ quá tải (5xx) -> CÓ retry + chuyển model
        if (
            isinstance(exc, (TimeoutError, ConnectionError, OSError))
            or status_code in (500, 502, 503, 504)
            or _has_code("500", "502", "503", "504")
            or any(
                token in combined
                for token in (
                    "timeout",
                    "timed out",
                    "deadline_exceeded",
                    "unavailable",
                    "overloaded",
                    "connection",
                    "network",
                    "dns",
                    "ssl",
                    "socket",
                    "temporarily",
                )
            )
        ):
            return (
                "Không thể kết nối tới Gemini API hoặc máy chủ đang quá tải/hết thời gian chờ. "
                "Vui lòng thử lại sau.",
                True,
            )

        safe_detail = _GEMINI_KEY_PATTERN.sub("[REDACTED]", str(exc or "").strip())
        if len(safe_detail) > 200:
            safe_detail = safe_detail[:200] + "…"
        if safe_detail:
            return (f"Lỗi khi gọi Gemini API: {safe_detail}", True)
        return (
            "Đã xảy ra lỗi không xác định khi gọi Gemini API. Vui lòng thử lại sau.",
            True,
        )

    def _build_candidate_models(self) -> List[str]:
        """Xây dựng danh sách model ưu tiên các model đang khoẻ mạnh (không nằm trong cooldown)."""
        ordered: List[str] = []
        for m in (self.model, *self.fallback_models):
            clean = (m or "").strip()
            if clean and clean not in ordered:
                ordered.append(clean)
        if not ordered:
            ordered = [self.model]

        now = time.monotonic()
        healthy: List[str] = []
        degraded: List[str] = []
        with self._cooldown_lock:
            for m in ordered:
                if self._cooldown_until.get(m, 0.0) > now:
                    degraded.append(m)
                else:
                    healthy.append(m)
        return healthy + degraded

    def _mark_model_degraded(
        self, model_name: str, duration: Optional[float] = None
    ) -> None:
        ttl = self.cooldown_seconds if duration is None else max(0.0, float(duration))
        if ttl <= 0:
            return
        with self._cooldown_lock:
            self._cooldown_until[model_name] = time.monotonic() + ttl

    def _clear_model_degraded(self, model_name: str) -> None:
        with self._cooldown_lock:
            self._cooldown_until.pop(model_name, None)

    @staticmethod
    def _extract_response_text(resp: Any) -> str:
        """Trích xuất văn bản an toàn từ đối tượng phản hồi của `google-genai`."""
        if resp is None:
            return ""
        if isinstance(resp, str):
            return resp.strip()

        try:
            text = getattr(resp, "text", None)
            if isinstance(text, str) and text.strip():
                return text.strip()
        except Exception:  # noqa: BLE001
            pass

        candidates = getattr(resp, "candidates", None) or []
        parts_out: List[str] = []
        for cand in candidates:
            content = getattr(cand, "content", None)
            parts = getattr(content, "parts", None) or []
            for part in parts:
                part_text = getattr(part, "text", None)
                if isinstance(part_text, str) and part_text.strip():
                    parts_out.append(part_text.strip())
            if parts_out:
                break
        return "\n".join(parts_out).strip()

    def generate(
        self,
        prompt: str,
        system_prompt: str = SYSTEM_PROMPT,
        temperature: float = 0.2,
        max_output_tokens: int = 8192,
    ) -> str:
        """Gọi `client.models.generate_content(...)` với exponential backoff retry (1s, 2s, 4s),
        tự động chuyển đổi sang model dự phòng khi gặp lỗi tạm thời và tạm cách ly model quá tải.
        """
        from google.genai import types

        cfg = types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )

        candidate_models = self._build_candidate_models()
        last_exc: Optional[Exception] = None
        last_friendly = "Lỗi khi gọi Gemini API. Vui lòng thử lại sau."

        for attempt in range(self.max_retries):
            model_name = candidate_models[min(attempt, len(candidate_models) - 1)]
            try:
                resp = self.client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=cfg,
                )
                text = self._extract_response_text(resp)
                if not text:
                    raise LLMError(
                        "Gemini không trả về nội dung (có thể bị bộ lọc an toàn chặn hoặc phản hồi rỗng)."
                    )
                self._clear_model_degraded(model_name)
                self.last_model_used = model_name
                return text
            except LLMError:
                raise
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                friendly, retryable = self._classify_error(exc, model_name=model_name)
                last_friendly = friendly

                if not retryable:
                    # Nếu model dự phòng (attempt > 0) không tồn tại (404), cách ly 1 giờ và thử tiếp model kế
                    is_not_found = (
                        getattr(exc, "code", None) == 404
                        or getattr(exc, "status_code", None) == 404
                        or "not_found" in str(exc or "").lower()
                        or "not found" in str(exc or "").lower()
                    )
                    if is_not_found and attempt > 0 and attempt < self.max_retries - 1:
                        self._mark_model_degraded(model_name, duration=3600.0)
                        logger.warning(
                            "[Gemini Fallback] Model dự phòng '%s' không khả dụng (404), bỏ qua.",
                            model_name,
                        )
                        continue
                    break

                self._mark_model_degraded(model_name)
                if attempt < self.max_retries - 1:
                    next_model = candidate_models[
                        min(attempt + 1, len(candidate_models) - 1)
                    ]
                    if next_model != model_name:
                        logger.warning(
                            "[Gemini Fallback] Model '%s' quá tải/lỗi tạm thời, chuyển sang '%s' sau %ss.",
                            model_name,
                            next_model,
                            2 ** attempt,
                        )
                    self._sleep(float(2 ** attempt))

        raise LLMError(last_friendly) from last_exc


class ChatbotService:
    """Dịch vụ điều phối toàn bộ quy trình RAG + LLM + Cache + Kiểm soát ảo giác."""

    def __init__(
        self,
        rag_engine: Optional[Any] = None,
        processor: Optional[Any] = None,
        llm_client: Optional[Any] = None,
        cache_size: Optional[int] = None,
    ) -> None:
        self._rag_engine = rag_engine
        self._processor = processor
        self._llm = llm_client
        self._init_lock = threading.Lock()
        self._llm_lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._cache_size: int = max(
            1, int(config.CACHE_SIZE if cache_size is None else cache_size)
        )
        self._cache: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()

    @property
    def rag_engine(self) -> Any:
        """Khởi tạo lazy thread-safe cho RAGEngine."""
        if self._rag_engine is None:
            with self._init_lock:
                if self._rag_engine is None:
                    cls = RAGEngine
                    if cls is None:
                        from core.rag_engine import RAGEngine as cls  # type: ignore[no-redef]
                    self._rag_engine = cls()
        return self._rag_engine

    @property
    def processor(self) -> Any:
        """Khởi tạo lazy thread-safe cho DocumentProcessor."""
        if self._processor is None:
            with self._init_lock:
                if self._processor is None:
                    cls = DocumentProcessor
                    if cls is None:
                        from core.document_processor import DocumentProcessor as cls  # type: ignore[no-redef]
                    self._processor = cls()
        return self._processor

    @property
    def llm(self) -> Any:
        """Khởi tạo lazy thread-safe để ứng dụng vẫn khởi động khi chưa cấu hình API key."""
        if self._llm is None:
            with self._llm_lock:
                if self._llm is None:
                    self._llm = GeminiClient()
        return self._llm

    # --------------------------------------------------------- Quản lý tài liệu & Vector
    def ingest_document(
        self,
        file_path: str,
        original_name: str,
        document_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Xử lý file PDF/DOCX -> lập chỉ mục FAISS -> vô hiệu cache."""
        processed = self.processor.process_file(
            file_path,
            original_name,
            document_id=document_id,
            user_id=user_id,
        )
        chunks = processed.get("chunks") or []
        indexed_count = self.rag_engine.index_chunks(chunks)
        self.invalidate_cache(user_id=user_id)
        return {
            "filename": processed.get("filename", original_name),
            "file_type": processed.get("file_type", ""),
            "page_count": int(processed.get("page_count", 0)),
            "section_count": int(processed.get("section_count", 0)),
            "chunk_count": int(indexed_count if indexed_count is not None else len(chunks)),
        }

    def delete_document_vectors(
        self, document_id: int, user_id: Optional[int] = None
    ) -> int:
        """Xoá vector của một tài liệu theo `document_id` và vô hiệu cache."""
        removed = int(self.rag_engine.remove_document(document_id, user_id=user_id))
        self.invalidate_cache(user_id=user_id)
        return removed

    def delete_source_vectors(
        self, source: str, user_id: Optional[int] = None
    ) -> int:
        """Xoá vector theo tên tệp `source` và vô hiệu cache."""
        removed = int(self.rag_engine.remove_source(source, user_id=user_id))
        self.invalidate_cache(user_id=user_id)
        return removed

    def clear_user_vectors(self, user_id: int) -> int:
        """Xoá toàn bộ vector thuộc `user_id` và vô hiệu cache của người dùng đó."""
        removed = int(self.rag_engine.clear_user(user_id))
        self.invalidate_cache(user_id=user_id)
        return removed

    def invalidate_cache(self, user_id: Optional[int] = None) -> None:
        """Xoá toàn bộ cache hoặc chỉ các mục liên quan tới `user_id`."""
        with self._cache_lock:
            if user_id is None:
                self._cache.clear()
                return
            stale_keys = [k for k in self._cache if k[0] == user_id or k[0] is None]
            for key in stale_keys:
                del self._cache[key]

    # --------------------------------------------------------- Prompt, Citations & Abstain
    @staticmethod
    def build_prompt(
        question: str, hits: List[Dict[str, Any]], history: List[Dict[str, Any]]
    ) -> str:
        """Ghép LỊCH SỬ HỘI THOẠI + NGỮ CẢNH (`[Nguồn i]` kèm file, mục, trang) + CÂU HỎI."""
        ctx_blocks: List[str] = []
        for idx, hit in enumerate(hits, start=1):
            chunk = hit.get("chunk", hit) if isinstance(hit, dict) else {}
            source = str(chunk.get("source") or "Tài liệu không rõ tên").strip()
            section = chunk.get("section")
            page = chunk.get("page")

            where_parts = [source]
            if section is not None:
                section_str = str(section).strip()
                is_redundant_page_label = (
                    page is not None and section_str.lower() == f"trang {page}"
                )
                if section_str and not is_redundant_page_label:
                    where_parts.append(f"mục: {section_str}")
            if page is not None:
                where_parts.append(f"trang {page}")

            where = ", ".join(where_parts)
            chunk_text = str(chunk.get("text") or "").strip()
            ctx_blocks.append(f"[Nguồn {idx}] ({where})\n{chunk_text}")

        hist_block = ""
        max_msgs = max(0, int(config.MAX_HISTORY_TURNS)) * 2
        if history and max_msgs > 0:
            hist_lines: List[str] = []
            for msg in history[-max_msgs:]:
                if not isinstance(msg, dict):
                    continue
                content = str(msg.get("content") or "").strip()[:600]
                if not content:
                    continue
                role = str(msg.get("role") or "").strip().lower()
                speaker = "Người dùng" if role == "user" else "Trợ lý"
                hist_lines.append(f"{speaker}: {content}")
            if hist_lines:
                hist_block = "LỊCH SỬ HỘI THOẠI:\n" + "\n".join(hist_lines) + "\n\n"

        context_section = "\n\n".join(ctx_blocks)
        return (
            f"{hist_block}NGỮ CẢNH:\n{context_section}\n\n"
            f"CÂU HỎI: {(question or '').strip()}\n\n"
            "CÂU TRẢ LỜI:"
        )

    @staticmethod
    def format_sources(hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Chuẩn hoá danh sách nguồn trích dẫn trả về cho API và giao diện."""
        formatted: List[Dict[str, Any]] = []
        for idx, hit in enumerate(hits, start=1):
            chunk = hit.get("chunk", hit) if isinstance(hit, dict) else {}
            doc_id = chunk.get("document_id") if "document_id" in chunk else chunk.get("doc_id")
            raw_text = str(chunk.get("text") or "")
            excerpt = raw_text[:400] + ("…" if len(raw_text) > 400 else "")
            formatted.append(
                {
                    "index": idx,
                    "document_id": doc_id,
                    "source": str(chunk.get("source") or ""),
                    "section": chunk.get("section"),
                    "page": chunk.get("page"),
                    "score": round(float(hit.get("score", 0.0)), 3),
                    "text": excerpt,
                }
            )
        return formatted

    @staticmethod
    def _normalize_citations(answer: str) -> str:
        """Tách dạng gộp `[Nguồn 1, 2]` thành `[Nguồn 1] [Nguồn 2]` để đồng bộ với giao diện."""
        def _expand(match: re.Match) -> str:
            nums = [p.strip() for p in match.group(1).split(",") if p.strip().isdigit()]
            return " ".join(f"[Nguồn {n}]" for n in nums) if nums else match.group(0)

        return _SOURCE_BLOCK_PATTERN.sub(_expand, answer or "")
    @staticmethod
    def _clean_latex(answer: str) -> str:
        """Chuyển các ký hiệu LaTeX phổ biến sang ký tự Unicode để hiển thị sạch trên web."""
        text = answer or ""
        for pattern, replacement in _LATEX_SYMBOL_MAP:
            text = pattern.sub(replacement, text)
        return text
    @staticmethod
    def _extract_cited_indices(answer: str) -> Set[str]:
        """Trích xuất tập chỉ số nguồn từ `[Nguồn i]`."""
        indices: Set[str] = set()
        for group in _SOURCE_BLOCK_PATTERN.findall(answer or ""):
            for part in group.split(","):
                num = part.strip()
                if num.isdigit():
                    indices.add(num)
        return indices

    @staticmethod
    def _is_abstain_response(answer: str) -> bool:
        """Nhận diện trường hợp LLM tự từ chối trả lời do ngữ cảnh không đủ thông tin."""
        normalized = " ".join((answer or "").lower().split())
        if not normalized:
            return True
        if any(pat in normalized for pat in _ABSTAIN_STRONG_PATTERNS):
            return True
        has_citation = "[nguồn " in normalized
        if not has_citation and any(pat in normalized for pat in _ABSTAIN_SECONDARY_PATTERNS):
            return True
        return False

    @staticmethod
    def _normalize_question(question: str) -> str:
        return " ".join((question or "").strip().lower().split())

    @staticmethod
    def _make_history_key(history: List[Dict[str, Any]]) -> Tuple[Tuple[str, str], ...]:
        max_msgs = max(0, int(config.MAX_HISTORY_TURNS)) * 2
        if not history or max_msgs <= 0:
            return ()
        items: List[Tuple[str, str]] = []
        for msg in history[-max_msgs:]:
            if not isinstance(msg, dict):
                continue
            role = str(msg.get("role") or "").strip().lower()
            content = " ".join(str(msg.get("content") or "").strip()[:600].lower().split())
            if content:
                items.append((role, content))
        return tuple(items)

    @staticmethod
    def _clone_result(result: Dict[str, Any], cached: bool = False) -> Dict[str, Any]:
        return {
            "answer": result["answer"],
            "sources": [dict(src) for src in result.get("sources", [])],
            "abstained": bool(result["abstained"]),
            "best_score": float(result.get("best_score", 0.0)),
            "timing": dict(result.get("timing", {"retrieval_ms": 0, "generation_ms": 0})),
            "cached": cached,
        }

    # --------------------------------------------------------- Quy trình hỏi đáp RAG
    def ask(
        self,
        question: str,
        history: Optional[List[Dict[str, Any]]] = None,
        user_id: Optional[int] = None,
        document_ids: Optional[List[int]] = None,
        use_llm: bool = True,
        top_k: int = config.TOP_K,
        min_score: float = config.MIN_SCORE,
    ) -> Dict[str, Any]:
        """Thực thi quy trình hỏi đáp RAG đầy đủ kèm kiểm soát ảo giác & cache."""
        clean_question = (question or "").strip()
        if not clean_question:
            raise ValueError("Câu hỏi không được để trống.")

        history_list = list(history) if history else []
        if document_ids is None:
            doc_ids_arg: Optional[List[int]] = None
            doc_scope: Optional[Tuple[int, ...]] = None
        else:
            doc_ids_arg = list(document_ids)
            doc_scope = tuple(sorted(set(doc_ids_arg)))

        # 1) Kiểm tra kho tài liệu của người dùng -> rỗng thì hướng dẫn tải lên (Abstain)
        if self.rag_engine.count_chunks(user_id=user_id) == 0:
            return {
                "answer": NO_DOCS_MSG,
                "sources": [],
                "abstained": True,
                "best_score": 0.0,
                "timing": {"retrieval_ms": 0, "generation_ms": 0},
                "cached": False,
            }

        # 2) Kiểm tra LRU cache cho câu hỏi độc lập (history rỗng & use_llm=True)
        index_version = getattr(self.rag_engine, "version", 0)
        history_key = self._make_history_key(history_list)
        is_cacheable = bool(use_llm) and len(history_key) == 0
        cache_key = (
            user_id,
            doc_scope,
            self._normalize_question(clean_question),
            index_version,
            history_key,
            int(top_k),
            round(float(min_score), 6),
        )

        if is_cacheable:
            with self._cache_lock:
                cached_entry = self._cache.get(cache_key)
                if cached_entry is not None:
                    self._cache.move_to_end(cache_key)
                    return self._clone_result(cached_entry, cached=True)

        # 3) Truy xuất ngữ nghĩa Top-K / theo mục bằng FAISS + lọc ngưỡng min_score
        t0 = time.perf_counter()
        found = self.rag_engine.retrieve(
            clean_question,
            history=history_list,
            top_k=top_k,
            min_score=min_score,
            user_id=user_id,
            document_ids=doc_ids_arg,
        )
        retrieval_ms = int(round((time.perf_counter() - t0) * 1000))

        raw_hits = found.get("hits") or []
        hits = [
            h
            for h in raw_hits
            if h.get("section_match") or float(h.get("score", 0.0)) >= min_score
        ]
        max_hit_score = max((float(h.get("score", 0.0)) for h in raw_hits), default=0.0)
        raw_best = (
            float(found["best_score"])
            if "best_score" in found and found["best_score"] is not None
            else max_hit_score
        )
        if hits:
            raw_best = max(raw_best, max(float(h.get("score", 0.0)) for h in hits))
        best_score = round(raw_best, 3)

        # 4) Không có đoạn nào đạt ngưỡng (và không khớp mục chỉ định) -> từ chối trả lời (Abstain)
        has_section_match = any(h.get("section_match") for h in hits)
        if not hits or (raw_best < min_score and not has_section_match):
            return {
                "answer": NOT_FOUND_MSG,
                "sources": [],
                "abstained": True,
                "best_score": best_score,
                "timing": {"retrieval_ms": retrieval_ms, "generation_ms": 0},
                "cached": False,
            }

        sources = self.format_sources(hits)

        # 5) Chế độ chỉ đánh giá truy xuất (evaluate.py không bật --llm)
        if not use_llm:
            return {
                "answer": "",
                "sources": sources,
                "abstained": False,
                "best_score": best_score,
                "timing": {"retrieval_ms": retrieval_ms, "generation_ms": 0},
                "cached": False,
            }

        # 6) Gọi Gemini sinh câu trả lời + chuẩn hoá & xác thực chỉ số [Nguồn i]
        prompt = self.build_prompt(clean_question, hits, history_list)
        t1 = time.perf_counter()
        raw_answer = self.llm.generate(prompt)
        generation_ms = int(round((time.perf_counter() - t1) * 1000))

        answer = self._clean_latex(self._normalize_citations(raw_answer))
        llm_abstained = self._is_abstain_response(answer)
        cited = self._extract_cited_indices(answer)
        cited_sources = [source for source in sources if str(source["index"]) in cited]
        if not llm_abstained and (not cited_sources or len(cited_sources) != len(cited)):
            answer = NOT_FOUND_MSG
            llm_abstained = True

        result: Dict[str, Any] = {
            "answer": answer,
            "sources": [] if llm_abstained else cited_sources,
            "abstained": llm_abstained,
            "best_score": best_score,
            "timing": {
                "retrieval_ms": retrieval_ms,
                "generation_ms": generation_ms,
            },
            "cached": False,
        }

        # 7) Lưu vào LRU cache (chỉ cho câu hỏi độc lập)
        if is_cacheable:
            with self._cache_lock:
                self._cache[cache_key] = self._clone_result(result, cached=False)
                self._cache.move_to_end(cache_key)
                while len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)

        return result