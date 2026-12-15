"""Cấu hình tập trung của hệ thống RAG Study Bot (đọc từ file .env)."""
import os
import secrets

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Đọc .env tại thư mục gốc dự án; không ghi đè biến môi trường đã đặt sẵn (hỗ trợ test cô lập)
load_dotenv(os.path.join(BASE_DIR, ".env"), override=False)

# --- Đường dẫn lưu trữ dữ liệu ---
DATA_DIR = os.getenv("DATA_DIR", BASE_DIR)
# File SQLite cũ - chỉ dùng cho script chuyển dữ liệu migrate_sqlite_to_mssql.py
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", os.path.join(DATA_DIR, "app.db"))
UPLOAD_DIR = os.getenv("UPLOAD_DIR", os.path.join(DATA_DIR, "uploads"))
FAISS_INDEX_PATH = os.getenv("FAISS_INDEX_PATH", os.path.join(DATA_DIR, "faiss_index.bin"))
CHUNKS_PATH = os.getenv("CHUNKS_PATH", os.path.join(DATA_DIR, "chunks.pkl"))

# --- Microsoft SQL Server (quản lý bằng SSMS) ---
# Nếu đặt MSSQL_CONNECTION_STRING thì dùng nguyên chuỗi đó (không cần ghi DATABASE=...).
MSSQL_CONNECTION_STRING = os.getenv("MSSQL_CONNECTION_STRING", "").strip()
MSSQL_SERVER = os.getenv("MSSQL_SERVER", r"localhost\SQLEXPRESS").strip()
MSSQL_DATABASE = os.getenv("MSSQL_DATABASE", "RAG_PDF_Chatbot").strip()
MSSQL_DRIVER = os.getenv("MSSQL_DRIVER", "").strip()  # để trống -> tự chọn driver ODBC mới nhất
MSSQL_TRUSTED_CONNECTION = os.getenv("MSSQL_TRUSTED_CONNECTION", "yes").strip().lower() in {"1", "true", "yes"}
MSSQL_USER = os.getenv("MSSQL_USER", "").strip()
MSSQL_PASSWORD = os.getenv("MSSQL_PASSWORD", "")
MSSQL_TRUST_SERVER_CERTIFICATE = os.getenv("MSSQL_TRUST_SERVER_CERTIFICATE", "yes").strip().lower() in {"1", "true", "yes"}
MSSQL_TIMEOUT = int(os.getenv("MSSQL_TIMEOUT", "15"))

# --- Bảo mật & Phiên đăng nhập (Flask Session) ---
SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
if SECRET_KEY in {"", "rag-study-bot-dev-secret-change-in-env", "change_me_to_a_random_secret_key"}:
    SECRET_KEY = secrets.token_hex(32)
SESSION_LIFETIME_DAYS = int(os.getenv("SESSION_LIFETIME_DAYS", "7"))

# --- Google Gemini API (google-genai SDK) ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite"
GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "3"))

# --- SentenceTransformers Embedding ---
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "intfloat/multilingual-e5-small")

# --- Tiền xử lý & Chunking (đơn vị: ký tự) ---
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "1000"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "200"))
MIN_CHUNK_LENGTH = int(os.getenv("MIN_CHUNK_LENGTH", "30"))

# --- Truy xuất ngữ nghĩa (FAISS Retriever) ---
TOP_K = int(os.getenv("TOP_K", "5"))
MIN_SCORE = float(os.getenv("MIN_SCORE", "0.80"))  # dưới ngưỡng -> từ chối trả lời (Abstain)

# --- Giới hạn upload & Hội thoại ---
ALLOWED_EXTENSIONS = {"pdf", "docx"}
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "50"))
MAX_QUESTION_LENGTH = int(os.getenv("MAX_QUESTION_LENGTH", "2000"))
MAX_HISTORY_TURNS = int(os.getenv("MAX_HISTORY_TURNS", "4"))
CACHE_SIZE = int(os.getenv("CACHE_SIZE", "64"))

# --- Cấu hình máy chủ Flask ---
FLASK_HOST = os.getenv("FLASK_HOST", "0.0.0.0")
FLASK_PORT = int(os.getenv("FLASK_PORT", "5000"))
FLASK_DEBUG = os.getenv("FLASK_DEBUG", "false").strip().lower() in {"1", "true", "yes"}


def gemini_configured() -> bool:
    """Kiểm tra GEMINI_API_KEY đã được cấu hình hợp lệ (khác rỗng và placeholder)."""
    key = (GEMINI_API_KEY or "").strip()
    return bool(key) and key != "your_api_key_here"


def ensure_directories() -> None:
    """Tạo sẵn các thư mục lưu trữ cần thiết nếu chưa tồn tại."""
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    for file_path in (FAISS_INDEX_PATH, CHUNKS_PATH):
        parent = os.path.dirname(os.path.abspath(file_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
