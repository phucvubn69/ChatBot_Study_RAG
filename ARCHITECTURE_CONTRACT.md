# ARCHITECTURE CONTRACT — RAG Study Bot (`API_PDF_CHATBOT`)

Tài liệu hợp đồng kiến trúc chính thức cho dự án **API_PDF_CHATBOT** (Chatbot hỏi đáp tài liệu học tập sử dụng kiến trúc RAG).  
Mọi agent triển khai (Backend/DB, Document Processor, RAG Engine, LLM/Chatbot, Frontend, Verifier) **bắt buộc tuân thủ chính xác** chữ ký hàm, cấu trúc JSON, schema SQLite, quyền sở hữu file và quy tắc bảo mật dưới đây.

---

## 1. Bối cảnh & Môi trường thực thi đã kiểm chứng

- **Thư mục dự án:** `C:\Users\DELL\Downloads\API_PDF_CHATBOT\API_PDF_CHATBOT`
- **Bản sao lưu đầy đủ trước khi tái cấu trúc:** `C:\Users\DELL\Downloads\API_PDF_CHATBOT\backup_legacy_API_PDF_CHATBOT`
- **Python runtime (`venv`):** `API_PDF_CHATBOT\venv\Scripts\python.exe` (Python `3.10.11`, WindowsApps base; trên Windows chạy qua terminal cần `BypassSandbox: true`).
- **Thư viện đã cài sẵn trong `venv` (không cài thêm gói ngoài trừ khi có yêu cầu):**
  - `flask==3.1.3`, `werkzeug==3.1.9` (`generate_password_hash`, `check_password_hash`)
  - `sqlite3` (Python stdlib)
  - `langchain-text-splitters==1.1.3` (**lưu ý:** gói `langchain` đầy đủ KHÔNG cài; luôn import `from langchain_text_splitters import RecursiveCharacterTextSplitter`)
  - `sentence-transformers==6.3.0`, `numpy==2.2.6`
  - `faiss-cpu==1.16.0`
  - `google-genai==2.33.0` (**lưu ý:** `google-generativeai` KHÔNG cài; luôn import `from google import genai` và `from google.genai import types`)
  - `PyPDF2==3.0.1` (`from PyPDF2 import PdfReader`)
  - `python-docx==1.2.0` (`from docx import Document`)
  - `python-dotenv==1.2.4`
  - Kiểm thử: dùng `unittest` chuẩn Python (`python -m unittest discover -s tests -v`), vì `pytest` không cài trong `venv`.
- **Frontend:** Vanilla HTML/CSS/JS (Jinja2 + CSS custom properties + JS thuần, **không** dùng Node/React/Tailwind build step), tuân thủ `AGENTS.md`.
- **Bảo mật bí mật:** **TUYỆT ĐỐI KHÔNG** đọc, in hoặc ghi log giá trị thật của `GEMINI_API_KEY` trong `API_PDF_CHATBOT/.env`.

---

## 2. Cấu trúc thư mục mục tiêu

```text
API_PDF_CHATBOT/
├── .env                          # Bí mật thực tế (KHÔNG đọc/in/sửa)
├── .env.example                  # Mẫu cấu hình đầy đủ (Phase 1 - architect)
├── ARCHITECTURE_CONTRACT.md      # Tài liệu hợp đồng kiến trúc (Phase 1 - architect)
├── config.py                     # Cấu hình tập trung (Phase 1 - architect)
├── app.py                        # Flask app factory create_app() + entrypoint (backend)
├── core/
│   ├── __init__.py               # Package marker (Phase 1 - architect)
│   ├── database.py               # SQLite schema & CRUD cho users/documents/conversations/messages (backend)
│   ├── document_processor.py     # Trích xuất PDF/DOCX, làm sạch, phát hiện scan/lỗi, LangChain chunking (docproc)
│   ├── rag_engine.py             # Embedder (SentenceTransformers), VectorStore (FAISS), Retriever, RAGEngine (rag)
│   └── chatbot_service.py        # GeminiClient (google-genai), Prompt, Abstain, Citations, Cache, ChatbotService (llm)
├── routes/
│   ├── __init__.py               # Package marker (Phase 1 - architect)
│   ├── auth_routes.py            # Blueprint /api/auth/* (backend)
│   ├── document_routes.py        # Blueprint /api/documents/* (backend)
│   └── chat_routes.py            # Blueprint /api/conversations/*, /api/chat, /api/dashboard/stats (backend)
├── templates/
│   └── index.html                # Giao diện SPA (Auth + Dashboard + Documents + Chat + History) (frontend)
├── static/
│   ├── style.css                 # Hệ thống thiết kế Operate mode, font tiếng Việt, responsive (frontend)
│   └── script.js                 # Logic Vanilla JS gọi REST API, XSS-safe Markdown & citation cards (frontend)
├── tests/
│   ├── __init__.py               # Package marker (Phase 1 - architect)
│   ├── test_database.py          # Unit test SQLite & auth hashing (verifier)
│   ├── test_document_processor.py# Unit test PDF/DOCX, scan/corrupt detection, chunking (verifier)
│   ├── test_rag_engine.py        # Unit test FAISS scoped search, delete/rebuild, persistence (verifier)
│   ├── test_chatbot_service.py   # Unit test prompt, citations, abstain, cache, retry (verifier)
│   └── test_api.py               # Integration & security tests Flask test_client() (verifier)
├── uploads/                      # File tải lên phân tách theo uploads/user_<id>/<uuid>_<name>
├── sample_docs/                  # Tài liệu mẫu & bo_cau_hoi.json
├── chatbot.py                    # Wrapper tương thích ngược (Final Integration)
├── main.py                       # CLI terminal (Final Integration)
├── evaluate.py                   # Script đánh giá truy xuất + LLM (Final Integration)
├── test_offline.py               # Script kiểm thử nhanh offline (Final Integration)
├── run.bat / run.sh              # Script khởi động nhanh (Final Integration)
└── README.md                     # Tài liệu hướng dẫn cập nhật (Final Integration)
```

---

## 3. Phân quyền sở hữu file nghiêm ngặt (File Ownership Matrix)

Hai agent **không bao giờ** chỉnh sửa cùng một file trong cùng pha:

| Agent | Vai trò | File sở hữu độc quyền | Không được sửa |
|---|---|---|---|
| **Agent 1 (`architect`)** | Kiến trúc & Hợp đồng | `ARCHITECTURE_CONTRACT.md`, `config.py`, `.env.example`, `core/__init__.py`, `routes/__init__.py`, `tests/__init__.py` | File triển khai của Agent 2–7 trong Phase 2–5 |
| **Agent 2 (`backend`)** | SQLite DB, Auth & Flask API | `core/database.py`, `routes/auth_routes.py`, `routes/document_routes.py`, `routes/chat_routes.py`, `app.py` | `core/document_processor.py`, `core/rag_engine.py`, `core/chatbot_service.py`, `templates/*`, `static/*`, `tests/*` |
| **Agent 3 (`docproc`)** | Xử lý PDF/DOCX & Chunking | `core/document_processor.py` | Mọi file khác |
| **Agent 4 (`rag`)** | Embedding & FAISS RAG Engine | `core/rag_engine.py` | Mọi file khác |
| **Agent 5 (`llm`)** | Gemini LLM & Chatbot Service | `core/chatbot_service.py` | Mọi file khác |
| **Agent 6 (`frontend`)** | Giao diện Web (HTML/CSS/JS) | `templates/index.html`, `static/style.css`, `static/script.js` | Mọi file Python backend/core/tests |
| **Agent 7 (`verifier`)** | Kiểm thử & Bảo mật (`unittest`) | `tests/test_*.py` | Không sửa code sản phẩm; báo lỗi về đúng owner để sửa |
| **Final Integration** | Tương thích CLI/Eval & Docs | `chatbot.py`, `main.py`, `evaluate.py`, `test_offline.py`, `run.bat`, `README.md` | Chỉ thực hiện sau khi Phase 2–6 hoàn tất |

---

## 4. Schema Cơ sở dữ liệu SQLite (`core/database.py`)

- Mở kết nối mới theo từng thao tác (`sqlite3.connect(self.db_path, timeout=30.0)` với `conn.row_factory = sqlite3.Row`) để an toàn đa luồng dưới Flask `threaded=True`.
- Bật `PRAGMA foreign_keys = ON;` trên mọi kết nối và `PRAGMA journal_mode = WAL;` khi khởi tạo DB.
- Mật khẩu băm bằng `werkzeug.security.generate_password_hash` và kiểm tra bằng `werkzeug.security.check_password_hash`. **Không bao giờ** trả trường `password_hash` ra ngoài `Database`.

```sql
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    original_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    file_type TEXT NOT NULL CHECK(file_type IN ('pdf', 'docx')),
    file_size INTEGER NOT NULL DEFAULT 0,
    page_count INTEGER NOT NULL DEFAULT 0,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ready' CHECK(status IN ('processing', 'ready', 'error')),
    error_message TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_documents_user_id ON documents(user_id);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT 'Cuộc trò chuyện mới',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_conversations_user_updated ON conversations(user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    sources_json TEXT NOT NULL DEFAULT '[]',
    abstained INTEGER NOT NULL DEFAULT 0,
    timing_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation_id ON messages(conversation_id, id ASC);
```

---

## 5. Hợp đồng Python Module & Chữ ký lớp/hàm

### 5.1. `core/database.py` (Owner: `backend`)

```python
class DatabaseError(Exception): ...
class DuplicateUserError(DatabaseError): ...

class Database:
    def __init__(self, db_path: str = config.SQLITE_DB_PATH) -> None: ...
    def init_db(self) -> None: ...

    # --- Users ---
    def create_user(
        self, username: str, email: str, password: str, full_name: str = ""
    ) -> dict:
        """Trả về {"id", "username", "email", "full_name", "created_at"}.
        Ném DuplicateUserError nếu trùng username/email, ValueError nếu dữ liệu không hợp lệ."""

    def authenticate_user(self, identifier: str, password: str) -> Optional[dict]:
        """identifier khớp username hoặc email (không phân biệt hoa thường).
        Trả về user dict (không có password_hash) hoặc None."""

    def get_user_by_id(self, user_id: int) -> Optional[dict]: ...
    def get_user_by_username(self, username: str) -> Optional[dict]: ...

    # --- Documents ---
    def create_document(
        self,
        user_id: int,
        original_name: str,
        stored_name: str,
        file_path: str,
        file_type: str,
        file_size: int,
        page_count: int = 0,
        chunk_count: int = 0,
        status: str = "ready",
        error_message: Optional[str] = None,
    ) -> dict:
        """Trả về full document row dict."""

    def list_documents(self, user_id: int) -> list[dict]:
        """Danh sách tài liệu của user_id, sắp xếp mới nhất trước (created_at DESC, id DESC)."""

    def get_document(self, doc_id: int, user_id: Optional[int] = None) -> Optional[dict]:
        """Nếu user_id != None, bắt buộc khớp chủ sở hữu."""

    def get_document_by_name(self, user_id: int, original_name: str) -> Optional[dict]: ...

    def update_document_status(
        self,
        doc_id: int,
        status: str,
        chunk_count: Optional[int] = None,
        page_count: Optional[int] = None,
        error_message: Optional[str] = None,
    ) -> bool: ...

    def delete_document(self, doc_id: int, user_id: int) -> Optional[dict]:
        """Xoá bản ghi nếu thuộc user_id; trả về bản ghi đã xoá (kèm file_path) hoặc None."""

    def delete_all_documents(self, user_id: int) -> list[dict]:
        """Xoá toàn bộ bản ghi tài liệu của user_id; trả về danh sách đã xoá."""

    # --- Conversations & Messages ---
    def create_conversation(self, user_id: int, title: str = "Cuộc trò chuyện mới") -> dict:
        """Trả về {"id", "user_id", "title", "message_count": 0, "created_at", "updated_at"}."""

    def list_conversations(self, user_id: int, limit: int = 50) -> list[dict]:
        """Mỗi phần tử: {"id", "user_id", "title", "message_count", "created_at", "updated_at"}
        sắp xếp theo updated_at DESC, id DESC."""

    def get_conversation(self, conversation_id: int, user_id: int) -> Optional[dict]: ...

    def update_conversation_title(
        self, conversation_id: int, user_id: int, title: str
    ) -> Optional[dict]: ...

    def delete_conversation(self, conversation_id: int, user_id: int) -> bool: ...

    def add_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        sources: Optional[list[dict]] = None,
        abstained: bool = False,
        timing: Optional[dict] = None,
    ) -> dict:
        """Lưu tin nhắn + cập nhật conversations.updated_at.
        Trả về {"id", "conversation_id", "role", "content", "sources": list, "abstained": bool, "timing": dict, "created_at"}."""

    def get_messages(
        self, conversation_id: int, user_id: Optional[int] = None, limit: Optional[int] = None
    ) -> list[dict]:
        """Trả về danh sách tin nhắn theo thứ tự thời gian tăng dần (ASC), đã parse JSON."""

    def get_conversation_with_messages(
        self, conversation_id: int, user_id: int
    ) -> Optional[dict]:
        """Trả về {"conversation": {...}, "messages": [...]} hoặc None nếu không thuộc user_id."""

    def get_recent_history(
        self, conversation_id: int, max_turns: int = config.MAX_HISTORY_TURNS
    ) -> list[dict]:
        """Trả về tối đa max_turns*2 tin nhắn gần nhất dạng [{"role": ..., "content": ...}] theo thứ tự tăng dần."""

    # --- Dashboard Stats ---
    def get_user_stats(self, user_id: int) -> dict:
        """Trả về:
        {
            "total_documents": int,
            "total_chunks": int,
            "total_conversations": int,
            "total_messages": int,
            "total_storage_bytes": int,
            "pdf_count": int,
            "docx_count": int,
            "recent_documents": list[dict],     # tối đa 5, không lộ file_path
            "recent_conversations": list[dict], # tối đa 5
        }"""
```

**Hàm chuyển đổi DTO an toàn cho Document (không lộ đường dẫn vật lý trên server):**
`serialize_document(doc: dict) -> dict` trả về chỉ các trường:
`{"id", "original_name", "file_type", "file_size", "page_count", "chunk_count", "status", "error_message", "created_at"}`.

---

### 5.2. `core/document_processor.py` (Owner: `docproc`)

```python
class DocumentProcessingError(ValueError): ...
class UnsupportedFormatError(DocumentProcessingError): ...
class CorruptedFileError(DocumentProcessingError): ...
class EncryptedFileError(DocumentProcessingError): ...
class ScannedPDFError(DocumentProcessingError): ...
class EmptyDocumentError(DocumentProcessingError): ...

def normalize_text(text: str) -> str:
    """Chuẩn hoá Unicode NFC, bỏ ký tự điều khiển, nối từ gạch nối cuối dòng,
    lọc dòng số trang đứng riêng, chuẩn hoá khoảng trắng/xuống dòng."""

def remove_header_footer(pages: list[str], min_pages: int = 3, ratio: float = 0.5) -> list[str]:
    """Loại các dòng lặp lại ở đầu/cuối trên >= ratio số trang."""

class DocumentProcessor:
    def __init__(
        self,
        chunk_size: int = config.CHUNK_SIZE,
        chunk_overlap: int = config.CHUNK_OVERLAP,
        min_chunk_length: int = config.MIN_CHUNK_LENGTH,
    ) -> None: ...

    def extract_pdf(self, path: str) -> dict:
        """Trích xuất văn bản PDF bằng PyPDF2.
        - Bắt lỗi file hỏng -> CorruptedFileError.
        - Phát hiện PDF mã hoá mật khẩu -> thử decrypt(""), lỗi -> EncryptedFileError.
        - Phát hiện PDF rỗng (0 trang) -> EmptyDocumentError.
        - Phát hiện PDF dạng ảnh/scan (tổng ký tự có nghĩa < 30 hoặc trung bình < 15 ký tự/trang khi tổng < 50) -> ScannedPDFError.
        Trả về: {"sections": [{"section": "Trang 1", "page": 1, "text": "..."}], "page_count": int, "file_type": "pdf"}."""

    def extract_docx(self, path: str) -> dict:
        """Trích xuất văn bản DOCX bằng python-docx, giữ đúng thứ tự đoạn văn & bảng theo Heading/Title.
        - Bắt lỗi file hỏng/BadZipFile/PackageNotFoundError -> CorruptedFileError.
        - Không có nội dung -> EmptyDocumentError.
        - Ước lượng page_count (>= 1) dựa trên ngắt trang hoặc độ dài văn bản.
        Trả về: {"sections": [{"section": str, "page": None, "text": "..."}], "page_count": int, "file_type": "docx"}."""

    def split_text(self, text: str) -> list[str]:
        """Dùng langchain_text_splitters.RecursiveCharacterTextSplitter với chunk_size & chunk_overlap
        (có fallback thuần Python nếu import lỗi)."""

    def chunk_sections(
        self,
        sections: list[dict],
        source: str,
        document_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> list[dict]:
        """Trả về danh sách chunk dict:
        {
            "text": str,
            "source": str,
            "section": Optional[str],
            "page": Optional[int],
            "chunk_index": int,        # đánh số liên tục 0..N-1 trong tài liệu
            "document_id": Optional[int],
            "user_id": Optional[int],
        }
        Ném EmptyDocumentError nếu không tạo được chunk nào >= min_chunk_length."""

    def process_file(
        self,
        path: str,
        filename: str,
        document_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> dict:
        """Định tuyến theo đuôi .pdf / .docx (khác -> UnsupportedFormatError), trích xuất & chia chunk.
        Trả về:
        {
            "filename": str,
            "file_type": "pdf" | "docx",
            "page_count": int,
            "section_count": int,
            "chunk_count": int,
            "chunks": list[dict],
        }"""
```

---

### 5.3. `core/rag_engine.py` (Owner: `rag`)

```python
class Embedder:
    def __init__(self, model_name: str = config.EMBEDDING_MODEL) -> None: ...
    # Thuộc tính bắt buộc: self.model_name: str, self.dim: int
    def embed_passages(self, texts: list[str]) -> np.ndarray:
        """float32, shape (len(texts), dim), chuẩn hoá L2; hỗ trợ tiền tố 'passage: ' cho dòng e5;
        nếu texts rỗng trả về np.zeros((0, self.dim), dtype='float32')."""
    def embed_query(self, text: str) -> np.ndarray:
        """float32, shape (1, dim), chuẩn hoá L2; hỗ trợ tiền tố 'query: ' cho dòng e5."""

class VectorStore:
    def __init__(
        self,
        dim: int,
        index_path: Optional[str] = None,
        chunks_path: Optional[str] = None,
    ) -> None: ...
    # Thuộc tính bắt buộc: self.dim: int, self.chunks: list[dict], self.index, self.version: int
    def save(self) -> None:
        """Lưu nguyên tử (ghi file .tmp rồi os.replace) cho faiss_index.bin và chunks.pkl."""
    def load(self) -> None:
        """Đọc lại chỉ mục + metadata nếu hợp lệ; tự điền giá trị mặc định cho metadata cũ (user_id/document_id/chunk_index)."""
    def add(self, chunks: list[dict], vectors: np.ndarray) -> int:
        """Thêm vectors (float32, shape (N, dim)) + chunks, tăng version, save(), trả về N."""
    def remove_document(self, document_id: int, user_id: Optional[int] = None) -> int:
        """Xoá mọi chunk có document_id khớp (và user_id nếu truyền), rebuild IndexFlatIP sạch sẽ, save(), trả về số chunk đã xoá."""
    def remove_source(self, source: str, user_id: Optional[int] = None) -> int:
        """Xoá mọi chunk theo tên source (và user_id nếu truyền), rebuild IndexFlatIP, save()."""
    def clear_user(self, user_id: int) -> int:
        """Xoá toàn bộ chunk thuộc user_id mà KHÔNG ảnh hưởng user khác, rebuild IndexFlatIP, save()."""
    def clear(self) -> None:
        """Xoá sạch toàn bộ chỉ mục."""
    def search(
        self,
        query_vec: np.ndarray,
        k: int,
        user_id: Optional[int] = None,
        document_ids: Optional[list[int]] = None,
    ) -> list[tuple[dict, float]]:
        """Tìm Top-k cosine similarity giảm dần.
        - Nếu user_id/document_ids được chỉ định: PHẢI lọc nghiêm ngặt trước khi chọn Top-k
          (reconstruct vectors thuộc tập hợp lệ -> tạo IndexFlatIP tạm tìm đúng Top-k trong phạm vi người dùng,
          tuyệt đối không để rò rỉ dữ liệu user khác hoặc bị đẩy khỏi Top-k toàn cục)."""
    def count_chunks(self, user_id: Optional[int] = None) -> int: ...
    def documents(self, user_id: Optional[int] = None) -> list[dict]:
        """Trả về [{"document_id": ..., "name": ..., "chunks": int}, ...]."""
    def __len__(self) -> int: ...

class Retriever:
    def __init__(self, embedder: Embedder, store: VectorStore) -> None: ...
    @staticmethod
    def build_query(question: str, history: Optional[list[dict]] = None) -> str:
        """Mở rộng câu hỏi nối tiếp ngắn (< 8 từ) bằng cách ghép câu hỏi user gần nhất từ history."""
    def search(
        self,
        question: str,
        history: Optional[list[dict]] = None,
        top_k: int = config.TOP_K,
        min_score: float = config.MIN_SCORE,
        user_id: Optional[int] = None,
        document_ids: Optional[list[int]] = None,
    ) -> dict:
        """Trả về:
        {
            "query": str,
            "hits": [{"chunk": dict, "score": float}, ...],  # chỉ giữ score >= min_score
            "all_scores": list[float],
            "best_score": float,
        }"""

class RAGEngine:
    """Facade hợp nhất Embedder + VectorStore + Retriever (hỗ trợ dependency injection cho test)."""
    def __init__(
        self,
        embedder: Optional[Embedder] = None,
        store: Optional[VectorStore] = None,
        index_path: Optional[str] = None,
        chunks_path: Optional[str] = None,
    ) -> None: ...
    @property
    def version(self) -> int: ...
    def index_chunks(self, chunks: list[dict]) -> int: ...
    def remove_document(self, document_id: int, user_id: Optional[int] = None) -> int: ...
    def remove_source(self, source: str, user_id: Optional[int] = None) -> int: ...
    def clear_user(self, user_id: int) -> int: ...
    def clear(self) -> None: ...
    def retrieve(
        self,
        question: str,
        history: Optional[list[dict]] = None,
        top_k: int = config.TOP_K,
        min_score: float = config.MIN_SCORE,
        user_id: Optional[int] = None,
        document_ids: Optional[list[int]] = None,
    ) -> dict: ...
    def count_chunks(self, user_id: Optional[int] = None) -> int: ...
    def list_indexed_documents(self, user_id: Optional[int] = None) -> list[dict]: ...
```

---

### 5.4. `core/chatbot_service.py` (Owner: `llm`)

```python
NOT_FOUND_MSG: str = (
    "Hệ thống chưa tìm thấy thông tin phù hợp trong các tài liệu đã tải lên để trả lời "
    "câu hỏi này. Bạn có thể diễn đạt lại câu hỏi hoặc tải thêm tài liệu liên quan."
)
NO_DOCS_MSG: str = (
    "Bạn chưa tải tài liệu nào. Hãy tải lên file PDF hoặc DOCX trước khi đặt câu hỏi."
)
SYSTEM_PROMPT: str  # Prompt tiếng Việt ràng buộc: chỉ dùng NGỮ CẢNH, trích dẫn [Nguồn i], biết Abstain, dùng LỊCH SỬ chỉ để hiểu đại từ nối tiếp.

class LLMError(Exception):
    """Lỗi gọi Gemini API đã chuẩn hoá sang thông báo tiếng Việt thân thiện."""

class GeminiClient:
    """Wrapper cho google-genai SDK (`from google import genai`, `from google.genai import types`)."""
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        max_retries: Optional[int] = None,
    ) -> None: ...
    def generate(
        self,
        prompt: str,
        system_prompt: str = SYSTEM_PROMPT,
        temperature: float = 0.2,
        max_output_tokens: int = 2048,
    ) -> str:
        """Gọi client.models.generate_content(...) với exponential backoff retry (1s, 2s, 4s).
        Không retry lỗi API key (401/403) hoặc sai tên model (404). Ném LLMError thân thiện."""

class ChatbotService:
    def __init__(
        self,
        rag_engine: Optional[RAGEngine] = None,
        processor: Optional[DocumentProcessor] = None,
        llm_client: Optional[GeminiClient] = None,
    ) -> None: ...

    @property
    def llm(self) -> GeminiClient:
        """Khởi tạo lazy thread-safe để ứng dụng vẫn khởi động khi chưa cấu hình API key."""

    def ingest_document(
        self,
        file_path: str,
        original_name: str,
        document_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> dict:
        """Xử lý file -> index FAISS -> vô hiệu cache.
        Trả về {"filename", "file_type", "page_count", "section_count", "chunk_count"}."""

    def delete_document_vectors(self, document_id: int, user_id: Optional[int] = None) -> int: ...
    def delete_source_vectors(self, source: str, user_id: Optional[int] = None) -> int: ...
    def clear_user_vectors(self, user_id: int) -> int: ...
    def invalidate_cache(self) -> None: ...

    @staticmethod
    def build_prompt(question: str, hits: list[dict], history: list[dict]) -> str:
        """Ghép LỊCH SỬ HỘI THOẠI (tối đa MAX_HISTORY_TURNS*2 tin, cắt 600 ký tự) +
        NGỮ CẢNH ([Nguồn i] (file, mục, trang) + text) + CÂU HỎI."""

    @staticmethod
    def format_sources(hits: list[dict]) -> list[dict]:
        """Trả về list citation dicts:
        [{"index": 1, "document_id": int|None, "source": str, "section": str|None,
          "page": int|None, "score": float (round 3), "text": str (<= 400 chars + '…')}]"""

    def ask(
        self,
        question: str,
        history: Optional[list[dict]] = None,
        user_id: Optional[int] = None,
        document_ids: Optional[list[int]] = None,
        use_llm: bool = True,
        top_k: int = config.TOP_K,
        min_score: float = config.MIN_SCORE,
    ) -> dict:
        """Quy trình RAG đầy đủ:
        1. Kiểm tra kho chunk của user -> rỗng: Abstain với NO_DOCS_MSG.
        2. Kiểm tra LRU cache (chỉ cho câu hỏi độc lập history rỗng & use_llm=True), key gồm
           (user_id, tuple(sorted(document_ids or [])), question.strip().lower(), rag.version, top_k, min_score).
        3. Truy xuất FAISS Top-K + lọc ngưỡng min_score.
        4. Không có hit đạt ngưỡng -> Abstain với NOT_FOUND_MSG (KHÔNG gọi Gemini).
        5. Nếu use_llm=False -> trả về sources + timing['retrieval_ms'] (phục vụ evaluate.py).
        6. Gọi GeminiClient.generate(build_prompt(...)), kiểm tra xem LLM có tự Abstain không.
        7. Lưu cache (nếu standalone) và trả về:
        {
            "answer": str,
            "sources": list[dict],
            "abstained": bool,
            "best_score": float,
            "timing": {"retrieval_ms": int, "generation_ms": int},
            "cached": bool,
        }"""
```

---

### 5.5. Flask Application Factory (`app.py`, Owner: `backend`)

```python
def create_app(
    db: Optional[Database] = None,
    chatbot_service: Optional[ChatbotService] = None,
    test_config: Optional[dict] = None,
) -> Flask:
    """Khởi tạo Flask app, cấu hình session bảo mật, lưu db & chatbot_service vào app.extensions:
      app.extensions["db"] = db
      app.extensions["chatbot"] = chatbot_service
    Đăng ký các Blueprints (auth_bp, document_bp, chat_bp) và error handlers (400, 401, 403, 404, 413, 500)."""
```
- **Lưu ý quan trọng để test nhanh không cần tải mô hình 470MB:** Không khởi tạo `SentenceTransformer` tại thời điểm `import app` nếu chỉ gọi `create_app(db=..., chatbot_service=mock_bot)` trong unit test! Khi chạy thực tế (`if __name__ == "__main__":` hoặc tạo `app` mặc định dùng lazy getter), dịch vụ được khởi tạo bình thường.

---

## 6. Hợp đồng REST API (`routes/*` & `app.py`)

Tất cả endpoint API nhận/trả `application/json` (trừ upload dùng `multipart/form-data`).
- Lỗi chung: `{"error": "<Thông báo tiếng Việt rõ ràng>"}`.
- Endpoint yêu cầu đăng nhập kiểm tra `session.get("user_id")`; nếu chưa đăng nhập trả `401 {"error": "Vui lòng đăng nhập để tiếp tục."}`.
- Mọi thao tác theo `doc_id` / `conv_id` bắt buộc lọc theo `user_id` hiện tại; không tìm thấy hoặc thuộc user khác đều trả `404` (không làm lộ sự tồn tại tài nguyên của user khác).

### 6.1. Trang chính & Kiểm tra hệ thống (`app.py`)
| Method | Path | Auth | Response |
|---|---|---|---|
| `GET` | `/` | Không | Render `templates/index.html` (`max_mb`, `gemini_configured`) |
| `GET` | `/health` và `/api/health` | Không | `200` `{"status": "ok", "gemini_configured": bool, "model": str, "embedding_model": str, "total_chunks": int}` |

### 6.2. Xác thực người dùng (`routes/auth_routes.py`)
| Method | Path | Request JSON | Status & Response JSON |
|---|---|---|---|
| `POST` | `/api/auth/register` | `{"username": str, "email": str, "password": str, "full_name": str?}` | `201` `{"user": UserDTO}` (tự đăng nhập vào session); `400` lỗi hợp lệ (username 3–40 ký tự `[a-zA-Z0-9_.-]`, email hợp lệ, password >= 6 ký tự); `409` trùng username/email |
| `POST` | `/api/auth/login` | `{"identifier": str, "password": str}` (chấp nhận cả key `"username"` thay cho `"identifier"`) | `200` `{"user": UserDTO}` (đặt `session["user_id"]`, `session.permanent = True`); `400` thiếu trường; `401` sai thông tin |
| `POST` | `/api/auth/logout` | — | `200` `{"ok": true}` (xoá sạch session) |
| `GET` | `/api/auth/me` | — | `200` `{"authenticated": true, "user": UserDTO}` hoặc `200` `{"authenticated": false, "user": null}` |

`UserDTO`: `{"id": int, "username": str, "email": str, "full_name": str, "created_at": str}`

### 6.3. Quản lý tài liệu (`routes/document_routes.py`)
| Method | Path | Auth | Request | Status & Response JSON |
|---|---|---|---|---|
| `GET` | `/api/documents` | Có | — | `200` `{"documents": [DocumentDTO, ...]}` |
| `POST` | `/api/documents/upload` | Có | `multipart/form-data` (`files` hoặc `file`, hỗ trợ nhiều file) | `200` `{"results": [{"ok": true, "name": str, "document": DocumentDTO} \| {"ok": false, "name": str, "error": str}], "documents": [DocumentDTO, ...]}`; `400` chưa chọn file; `413` vượt `MAX_UPLOAD_MB` |
| `DELETE` | `/api/documents/<int:doc_id>` | Có | — | `200` `{"ok": true, "deleted_id": int, "documents": [DocumentDTO, ...]}`; `404` không tìm thấy |
| `POST` | `/api/documents/reset` | Có | — | `200` `{"ok": true, "deleted_count": int, "documents": []}` (chỉ xoá tài liệu của user hiện tại) |

**Quy tắc upload an toàn (Bắt buộc trong `document_routes.py`):**
1. Làm sạch tên file (`safe_filename`): giữ dấu tiếng Việt, bỏ đường dẫn `../` và ký tự nguy hiểm.
2. Lưu vào `os.path.join(config.UPLOAD_DIR, f"user_{user_id}", f"{uuid4().hex[:8]}_{safe_name}")` và kiểm tra `os.path.commonpath` nằm trong `UPLOAD_DIR`.
3. Xử lý trích xuất & tạo vector cho bản mới trước; nếu thành công mới ghi DB và dọn bản trùng tên cũ (nếu có) gồm vector cũ + file cũ + dòng DB cũ. Nếu thất bại, xoá ngay file tạm vừa lưu.

`DocumentDTO`: `{"id": int, "original_name": str, "file_type": "pdf"|"docx", "file_size": int, "page_count": int, "chunk_count": int, "status": str, "error_message": str|None, "created_at": str}`

### 6.4. Hội thoại, Hỏi đáp RAG & Dashboard (`routes/chat_routes.py`)
| Method | Path | Auth | Request JSON | Status & Response JSON |
|---|---|---|---|---|
| `GET` | `/api/dashboard/stats` | Có | — | `200` `{total_documents, total_chunks, total_conversations, total_messages, total_storage_bytes, pdf_count, docx_count, gemini_configured, model, recent_documents, recent_conversations}` |
| `GET` | `/api/conversations` | Có | — | `200` `{"conversations": [ConversationDTO, ...]}` |
| `POST` | `/api/conversations` | Có | `{"title": str?}` | `201` `{"conversation": ConversationDTO}` |
| `GET` | `/api/conversations/<int:conv_id>` | Có | — | `200` `{"conversation": ConversationDTO, "messages": [MessageDTO, ...]}`; `404` |
| `PATCH` | `/api/conversations/<int:conv_id>` | Có | `{"title": str}` | `200` `{"conversation": ConversationDTO}`; `400` rỗng; `404` |
| `DELETE` | `/api/conversations/<int:conv_id>` | Có | — | `200` `{"ok": true, "deleted_id": int}`; `404` |
| `POST` | `/api/chat` | Có | `{"question": str, "conversation_id": int?, "document_ids": [int]?}` | `200` `{"conversation_id": int, "conversation_title": str, "user_message": MessageDTO, "assistant_message": MessageDTO, "answer": str, "sources": [SourceDTO], "abstained": bool, "best_score": float, "timing": dict, "cached": bool}`; `400` câu hỏi rỗng / > 2000 ký tự; `404` conversation_id không tồn tại; `502` `LLMError`; `500` lỗi hệ thống |

**Hành vi tự động của `POST /api/chat`:**
- Nếu `conversation_id` là `null`/bỏ qua -> tự tạo hội thoại mới có tiêu đề lấy từ 60 ký tự đầu của `question`.
- Nếu hội thoại hiện tại đang có tiêu đề mặc định `"Cuộc trò chuyện mới"` và chưa có tin nhắn nào -> tự cập nhật tiêu đề theo câu hỏi đầu tiên.
- Nếu `document_ids` được truyền -> chỉ giữ các ID thuộc sở hữu của `user_id` hiện tại.
- Lưu cả `user_message` và `assistant_message` vào SQLite chỉ khi gọi RAG/LLM thành công (nếu gặp `LLMError` 502 thì không lưu tin nhắn lỗi hỏng vào lịch sử).

---

## 7. Quy tắc Bảo mật & Cô lập dữ liệu

1. **Mật khẩu:** Hash bằng Werkzeug (`scrypt`/`pbkdf2:sha256`), không bao giờ lưu plain text hay trả `password_hash` trong API.
2. **Session cookie:** `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = "Lax"`, dùng `config.SECRET_KEY`.
3. **Cô lập đa người dùng (Tenant Isolation):**
   - SQLite: mọi truy vấn `documents`, `conversations`, `messages` đều kiểm tra `user_id`.
   - File trên đĩa: tách theo `uploads/user_<user_id>/`.
   - FAISS VectorStore: mọi chunk mang `user_id` + `document_id`; `search()` lọc nghiêm ngặt theo `user_id` trước khi xếp hạng Top-K; `delete`/`reset` chỉ tác động dữ liệu của `user_id`.
4. **Chống Path Traversal & Upload độc hại:** Chuẩn hoá tên file, chỉ chấp nhận `.pdf`/`.docx`, giới hạn `MAX_CONTENT_LENGTH`, xoá file hỏng ngay khi trích xuất lỗi.
5. **Chống XSS ở Frontend:** Escape HTML toàn bộ nội dung từ người dùng, tên file, tiêu đề hội thoại, nội dung trích dẫn và câu trả lời LLM trước khi áp dụng định dạng Markdown tối giản.

---

## 8. Yêu cầu Giao diện Web (`frontend`, tuân thủ `AGENTS.md`)

- **Ngôn ngữ & Font chữ:** `lang="vi"`, font hỗ trợ đầy đủ dấu tiếng Việt (`Be Vietnam Pro` + `JetBrains Mono` fallback `"Segoe UI", system-ui, sans-serif`).
- **Chế độ bề mặt:** **Operate** (công cụ học thuật & tra cứu tài liệu) — nền trung tính sáng rõ, thẻ sắc nét, tương phản WCAG AA, hạn chế màu tím-xanh rập khuôn AI slop, dùng icon SVG đồng bộ thay cho emoji rời rạc.
- **Các khu vực bắt buộc:**
  1. **Màn hình Đăng nhập / Đăng ký** (chuyển tab mượt, thông báo lỗi rõ ràng, tự khôi phục phiên qua `GET /api/auth/me`).
  2. **Thanh điều hướng & Lịch sử hội thoại bên trái** (thu gọn thành drawer trên mobile `<= 860px`): chuyển đổi 3 khu vực (`Tổng quan`, `Hỏi đáp`, `Tài liệu`), nút `+ Cuộc trò chuyện mới`, danh sách hội thoại (chọn, đổi tên, xoá), thông tin tài khoản & nút Đăng xuất.
  3. **Tổng quan (Dashboard):** Thẻ thống kê (tổng tài liệu, tổng đoạn đã lập chỉ mục, hội thoại, tin nhắn, dung lượng, trạng thái Gemini), lối tắt tải tài liệu nhanh, danh sách tài liệu & hội thoại gần đây.
  4. **Quản lý tài liệu:** Vùng kéo thả / chọn nhiều file PDF/DOCX (`#dropzone`, `#fileInput`, `#uploadStatus`), bảng/danh sách tài liệu (`#docList`) hiện loại file, số trang, số đoạn, kích thước, bộ chọn phạm vi tài liệu để hỏi đáp, nút xoá từng tài liệu & xoá tất cả (`#resetBtn`).
  5. **Khung Hỏi đáp trung tâm:** Banner cảnh báo thiếu `GEMINI_API_KEY` (`#keyBanner`), bộ chọn phạm vi tài liệu đang hỏi (`#docCount`), danh sách bong bóng tin nhắn (`#messages`) hiển thị Markdown an toàn, thẻ trích dẫn `[Nguồn i]` có thể mở rộng kèm tên file, mục/trang, thanh/nhãn `% tương đồng`, trạng thái Abstain nổi bật nhẹ nhàng, chỉ báo thời gian truy xuất/sinh/cache, hiệu ứng đang trả lời, khung nhập tự giãn (`#input`, `#sendBtn`, Enter gửi / Shift+Enter xuống dòng).
- **Kiểm định bắt buộc của Agent 6:** Áp dụng quy trình `AGENTS.md` (đọc `craft-floor.md`, tra `ui-ux-pro-max` khi cần, chạy `.agent/skills/impeccable/scripts/impeccable.cmd detect --json API_PDF_CHATBOT/templates API_PDF_CHATBOT/static`).

---

## 9. Kế hoạch Tích hợp cuối (Final Integration — sau Phase 2–6)

Sau khi toàn bộ module mới và bộ test `tests/` vượt qua 100%:
- Cập nhật `chatbot.py` thành lớp tương thích mỏng bọc `core.chatbot_service.ChatbotService` (cho `main.py`, `evaluate.py`, `giaodien.py`, `test_offline.py`).
- Cập nhật `evaluate.py`, `main.py`, `run.bat`, `README.md` đồng bộ với kiến trúc mới.
