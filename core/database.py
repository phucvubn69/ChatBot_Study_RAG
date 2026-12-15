"""Microsoft SQL Server database layer cho RAG Study Bot (users, documents, conversations, messages).

Kết nối qua ODBC (pyodbc). Cơ sở dữ liệu và các bảng được tự động khởi tạo nếu chưa có,
có thể xem/quản lý trực tiếp bằng SQL Server Management Studio (SSMS).
"""
from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Iterator, Optional, Sequence

import pyodbc
from werkzeug.security import check_password_hash, generate_password_hash

import config

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,40}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DB_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,128}$")
DEFAULT_CONVERSATION_TITLE = "Cuộc trò chuyện mới"
DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
DATABASE_COLLATION = "Vietnamese_CI_AS"

# Tận dụng connection pooling của ODBC Driver Manager (mở kết nối theo từng thao tác vẫn nhanh)
pyodbc.pooling = True


class DatabaseError(Exception):
    """Lỗi chung của tầng cơ sở dữ liệu SQL Server."""


class DuplicateUserError(DatabaseError):
    """Lỗi trùng username hoặc email khi đăng ký tài khoản."""


# ----------------------------------------------------------------------
# Tiện ích kết nối
# ----------------------------------------------------------------------
def detect_odbc_driver() -> str:
    """Chọn ODBC driver SQL Server mới nhất đang cài trên máy."""
    if config.MSSQL_DRIVER:
        return config.MSSQL_DRIVER
    installed = set(pyodbc.drivers())
    for name in (
        "ODBC Driver 18 for SQL Server",
        "ODBC Driver 17 for SQL Server",
        "ODBC Driver 13 for SQL Server",
        "SQL Server Native Client 11.0",
        "SQL Server",
    ):
        if name in installed:
            return name
    raise DatabaseError(
        "Không tìm thấy ODBC Driver cho SQL Server. Hãy cài 'ODBC Driver 17/18 for SQL Server'."
    )


def build_connection_string(database: Optional[str] = None) -> str:
    """Tạo chuỗi kết nối ODBC từ cấu hình .env (không kèm DATABASE nếu database=None)."""
    if config.MSSQL_CONNECTION_STRING:
        conn_str = config.MSSQL_CONNECTION_STRING.rstrip(";")
    else:
        parts = [
            f"DRIVER={{{detect_odbc_driver()}}}",
            f"SERVER={config.MSSQL_SERVER}",
        ]
        if config.MSSQL_TRUSTED_CONNECTION or not config.MSSQL_USER:
            parts.append("Trusted_Connection=yes")
        else:
            parts.append(f"UID={config.MSSQL_USER}")
            parts.append(f"PWD={{{config.MSSQL_PASSWORD.replace('}', '}}')}}}")
        if config.MSSQL_TRUST_SERVER_CERTIFICATE:
            parts.append("TrustServerCertificate=yes")
        conn_str = ";".join(parts)
    if database:
        conn_str += f";DATABASE={database}"
    return conn_str + ";"


def _validate_db_name(name: str) -> str:
    if not isinstance(name, str) or not DB_NAME_RE.match(name):
        raise DatabaseError(
            "Tên database SQL Server không hợp lệ (chỉ gồm chữ cái, số, dấu gạch dưới)."
        )
    return name


def _normalize_value(value: Any) -> Any:
    """Chuẩn hoá kiểu dữ liệu trả về để giữ nguyên hợp đồng JSON cũ (ngày giờ dạng chuỗi)."""
    if isinstance(value, datetime):
        return value.strftime(DATETIME_FORMAT)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


class _Cursor:
    """Bọc pyodbc.Cursor: fetchone/fetchall trả về dict (truy cập row["cot"] như sqlite3.Row)."""

    def __init__(self, cursor: pyodbc.Cursor) -> None:
        self._cursor = cursor

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    def _columns(self) -> list[str]:
        return [col[0] for col in (self._cursor.description or [])]

    def fetchone(self) -> Optional[dict]:
        if self._cursor.description is None:
            return None
        row = self._cursor.fetchone()
        if row is None:
            return None
        return {k: _normalize_value(v) for k, v in zip(self._columns(), row)}

    def fetchall(self) -> list[dict]:
        if self._cursor.description is None:
            return []
        cols = self._columns()
        return [
            {k: _normalize_value(v) for k, v in zip(cols, row)}
            for row in self._cursor.fetchall()
        ]


class _Connection:
    """Bọc pyodbc.Connection với API execute(sql, params) quen thuộc."""

    def __init__(self, conn: pyodbc.Connection) -> None:
        self.raw = conn

    def execute(self, sql: str, params: Sequence[Any] = ()) -> _Cursor:
        cur = self.raw.cursor()
        cur.execute(sql, tuple(params))
        return _Cursor(cur)


# ----------------------------------------------------------------------
# Serializers
# ----------------------------------------------------------------------
def serialize_document(doc: dict) -> dict:
    """Chuyển bản ghi document sang DTO an toàn (không lộ đường dẫn vật lý trên server)."""
    return {
        "id": doc["id"],
        "original_name": doc["original_name"],
        "file_type": doc["file_type"],
        "file_size": doc["file_size"],
        "page_count": doc["page_count"],
        "chunk_count": doc["chunk_count"],
        "status": doc["status"],
        "error_message": doc.get("error_message"),
        "created_at": doc["created_at"],
    }


def _serialize_user(row: dict) -> dict:
    """Chuyển bản ghi user sang dict an toàn (tuyệt đối không trả password_hash)."""
    return {
        "id": row["id"],
        "username": row["username"],
        "email": row["email"],
        "full_name": row["full_name"],
        "created_at": row["created_at"],
    }


def _safe_json_loads(raw: Optional[str], default):
    if not raw:
        return default
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, type(default)):
            return parsed
    except (ValueError, TypeError):
        pass
    return default


def _serialize_message(row: dict) -> dict:
    return {
        "id": row["id"],
        "conversation_id": row["conversation_id"],
        "role": row["role"],
        "content": row["content"],
        "sources": _safe_json_loads(row["sources_json"], []),
        "abstained": bool(row["abstained"]),
        "timing": _safe_json_loads(row["timing_json"], {}),
        "created_at": row["created_at"],
    }


def _serialize_conversation(row: dict) -> dict:
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "title": row["title"],
        "message_count": int(row.get("message_count") or 0),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


_CONVERSATION_SELECT = """
    SELECT
        c.id,
        c.user_id,
        c.title,
        (SELECT COUNT(*) FROM dbo.messages m WHERE m.conversation_id = c.id) AS message_count,
        c.created_at,
        c.updated_at
    FROM dbo.conversations c
"""

_SCHEMA_STATEMENTS = [
    """
    IF OBJECT_ID(N'dbo.users', N'U') IS NULL
    CREATE TABLE dbo.users (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_users PRIMARY KEY,
        username NVARCHAR(40) COLLATE Vietnamese_CI_AS NOT NULL CONSTRAINT UQ_users_username UNIQUE,
        email NVARCHAR(254) COLLATE Vietnamese_CI_AS NOT NULL CONSTRAINT UQ_users_email UNIQUE,
        full_name NVARCHAR(100) NOT NULL CONSTRAINT DF_users_full_name DEFAULT N'',
        password_hash NVARCHAR(512) NOT NULL,
        created_at DATETIME2(0) NOT NULL CONSTRAINT DF_users_created_at DEFAULT SYSUTCDATETIME()
    );
    """,
    """
    IF OBJECT_ID(N'dbo.documents', N'U') IS NULL
    CREATE TABLE dbo.documents (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_documents PRIMARY KEY,
        user_id INT NOT NULL,
        original_name NVARCHAR(255) NOT NULL,
        stored_name NVARCHAR(255) NOT NULL,
        file_path NVARCHAR(1000) NOT NULL,
        file_type VARCHAR(10) NOT NULL
            CONSTRAINT CK_documents_file_type CHECK (file_type IN ('pdf', 'docx')),
        file_size BIGINT NOT NULL CONSTRAINT DF_documents_file_size DEFAULT 0,
        page_count INT NOT NULL CONSTRAINT DF_documents_page_count DEFAULT 0,
        chunk_count INT NOT NULL CONSTRAINT DF_documents_chunk_count DEFAULT 0,
        status VARCHAR(20) NOT NULL CONSTRAINT DF_documents_status DEFAULT 'ready'
            CONSTRAINT CK_documents_status CHECK (status IN ('processing', 'ready', 'error')),
        error_message NVARCHAR(MAX) NULL,
        created_at DATETIME2(0) NOT NULL CONSTRAINT DF_documents_created_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT FK_documents_users FOREIGN KEY (user_id)
            REFERENCES dbo.users(id) ON DELETE CASCADE
    );
    """,
    """
    IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_documents_user_id'
                   AND object_id = OBJECT_ID(N'dbo.documents'))
    CREATE INDEX IX_documents_user_id ON dbo.documents(user_id);
    """,
    """
    IF OBJECT_ID(N'dbo.conversations', N'U') IS NULL
    CREATE TABLE dbo.conversations (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_conversations PRIMARY KEY,
        user_id INT NOT NULL,
        title NVARCHAR(120) NOT NULL CONSTRAINT DF_conversations_title DEFAULT N'Cuộc trò chuyện mới',
        created_at DATETIME2(0) NOT NULL CONSTRAINT DF_conversations_created_at DEFAULT SYSUTCDATETIME(),
        updated_at DATETIME2(0) NOT NULL CONSTRAINT DF_conversations_updated_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT FK_conversations_users FOREIGN KEY (user_id)
            REFERENCES dbo.users(id) ON DELETE CASCADE
    );
    """,
    """
    IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_conversations_user_updated'
                   AND object_id = OBJECT_ID(N'dbo.conversations'))
    CREATE INDEX IX_conversations_user_updated ON dbo.conversations(user_id, updated_at DESC);
    """,
    """
    IF OBJECT_ID(N'dbo.messages', N'U') IS NULL
    CREATE TABLE dbo.messages (
        id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_messages PRIMARY KEY,
        conversation_id INT NOT NULL,
        role VARCHAR(20) NOT NULL CONSTRAINT CK_messages_role CHECK (role IN ('user', 'assistant')),
        content NVARCHAR(MAX) NOT NULL,
        sources_json NVARCHAR(MAX) NOT NULL CONSTRAINT DF_messages_sources DEFAULT N'[]',
        abstained BIT NOT NULL CONSTRAINT DF_messages_abstained DEFAULT 0,
        timing_json NVARCHAR(MAX) NOT NULL CONSTRAINT DF_messages_timing DEFAULT N'{}',
        created_at DATETIME2(0) NOT NULL CONSTRAINT DF_messages_created_at DEFAULT SYSUTCDATETIME(),
        CONSTRAINT FK_messages_conversations FOREIGN KEY (conversation_id)
            REFERENCES dbo.conversations(id) ON DELETE CASCADE
    );
    """,
    """
    IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = N'IX_messages_conversation_id'
                   AND object_id = OBJECT_ID(N'dbo.messages'))
    CREATE INDEX IX_messages_conversation_id ON dbo.messages(conversation_id, id ASC);
    """,
]


class Database:
    """Quản lý kết nối và thao tác CRUD an toàn đa luồng trên Microsoft SQL Server."""

    def __init__(
        self,
        database: Optional[str] = None,
        connection_string: Optional[str] = None,
        create_database: bool = True,
    ) -> None:
        self.database = _validate_db_name(database or config.MSSQL_DATABASE)
        # Chuỗi kết nối cấp server (không chỉ định database) - dùng để tạo/xoá database
        self._server_conn_str = (
            connection_string.rstrip(";") + ";" if connection_string else build_connection_string()
        )
        self.connection_string = f"{self._server_conn_str}DATABASE={self.database};"
        self.timeout = config.MSSQL_TIMEOUT

        if create_database:
            self.ensure_database()
        self.init_db()

    # ------------------------------------------------------------------
    # Kết nối & khởi tạo
    # ------------------------------------------------------------------
    def _raw_connect(self, conn_str: str, autocommit: bool = False) -> pyodbc.Connection:
        try:
            return pyodbc.connect(conn_str, autocommit=autocommit, timeout=self.timeout)
        except pyodbc.Error as exc:
            raise DatabaseError(
                f"Không thể kết nối SQL Server ({config.MSSQL_SERVER}): {exc}"
            ) from exc

    @contextmanager
    def _connect(self) -> Iterator[_Connection]:
        """Mở kết nối mới cho mỗi thao tác (an toàn đa luồng), tự commit/rollback."""
        raw = self._raw_connect(self.connection_string)
        try:
            yield _Connection(raw)
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()

    def ensure_database(self) -> None:
        """Tạo database trên SQL Server nếu chưa tồn tại (cần quyền CREATE DATABASE)."""
        conn = self._raw_connect(self._server_conn_str + "DATABASE=master;", autocommit=True)
        try:
            exists = conn.execute("SELECT DB_ID(?)", (self.database,)).fetchone()[0]
            if exists is None:
                conn.execute(
                    f"CREATE DATABASE [{self.database}] COLLATE {DATABASE_COLLATION}"
                )
        finally:
            conn.close()

    def drop_database(self) -> None:
        """Xoá hẳn database (chỉ dùng cho kiểm thử)."""
        conn = self._raw_connect(self._server_conn_str + "DATABASE=master;", autocommit=True)
        try:
            if conn.execute("SELECT DB_ID(?)", (self.database,)).fetchone()[0] is not None:
                conn.execute(
                    f"ALTER DATABASE [{self.database}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE"
                )
                conn.execute(f"DROP DATABASE [{self.database}]")
        finally:
            conn.close()

    def init_db(self) -> None:
        """Khởi tạo schema (bảng, ràng buộc khoá ngoại ON DELETE CASCADE, chỉ mục) nếu chưa có."""
        with self._connect() as conn:
            for stmt in _SCHEMA_STATEMENTS:
                conn.execute(stmt)

    # ------------------------------------------------------------------
    # Users
    # ------------------------------------------------------------------
    def create_user(
        self, username: str, email: str, password: str, full_name: str = ""
    ) -> dict:
        """Tạo người dùng mới; ném ValueError nếu dữ liệu không hợp lệ, DuplicateUserError nếu trùng."""
        if not isinstance(username, str) or not isinstance(email, str) or not isinstance(password, str):
            raise ValueError("Thông tin đăng ký không hợp lệ.")

        clean_username = username.strip()
        clean_email = email.strip().lower()
        clean_full_name = (full_name if isinstance(full_name, str) else "").strip()[:100]

        if not USERNAME_RE.match(clean_username):
            raise ValueError(
                "Tên đăng nhập phải dài từ 3 đến 40 ký tự và chỉ gồm chữ cái, số, dấu chấm, gạch ngang hoặc gạch dưới."
            )
        if len(clean_email) > 254 or not EMAIL_RE.match(clean_email):
            raise ValueError("Địa chỉ email không hợp lệ.")
        if len(password) < 6:
            raise ValueError("Mật khẩu phải có ít nhất 6 ký tự.")
        if len(password) > 128:
            raise ValueError("Mật khẩu không được vượt quá 128 ký tự.")

        password_hash = generate_password_hash(password)

        try:
            with self._connect() as conn:
                row = conn.execute(
                    """
                    INSERT INTO dbo.users (username, email, full_name, password_hash)
                    OUTPUT INSERTED.id, INSERTED.username, INSERTED.email,
                           INSERTED.full_name, INSERTED.created_at
                    VALUES (?, ?, ?, ?)
                    """,
                    (clean_username, clean_email, clean_full_name, password_hash),
                ).fetchone()
                return _serialize_user(row)
        except pyodbc.IntegrityError as exc:
            with self._connect() as conn:
                if conn.execute(
                    "SELECT 1 AS x FROM dbo.users WHERE username = ?",
                    (clean_username,),
                ).fetchone():
                    raise DuplicateUserError("Tên đăng nhập đã được sử dụng.") from exc
                if conn.execute(
                    "SELECT 1 AS x FROM dbo.users WHERE email = ?",
                    (clean_email,),
                ).fetchone():
                    raise DuplicateUserError("Địa chỉ email đã được đăng ký.") from exc
            raise DuplicateUserError("Tên đăng nhập hoặc email đã tồn tại.") from exc

    def authenticate_user(self, identifier: str, password: str) -> Optional[dict]:
        """Xác thực bằng username hoặc email (không phân biệt hoa thường nhờ collation CI)."""
        if not isinstance(identifier, str) or not isinstance(password, str):
            return None
        ident = identifier.strip()
        if not ident or not password:
            return None

        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT TOP (1) id, username, email, full_name, password_hash, created_at
                FROM dbo.users
                WHERE username = ? OR email = ?
                ORDER BY id
                """,
                (ident, ident),
            ).fetchone()

        if row is None or not check_password_hash(row["password_hash"], password):
            return None
        return _serialize_user(row)

    def get_user_by_id(self, user_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, username, email, full_name, created_at
                FROM dbo.users WHERE id = ?
                """,
                (user_id,),
            ).fetchone()
        return _serialize_user(row) if row is not None else None

    def get_user_by_username(self, username: str) -> Optional[dict]:
        if not isinstance(username, str) or not username.strip():
            return None
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, username, email, full_name, created_at
                FROM dbo.users WHERE username = ?
                """,
                (username.strip(),),
            ).fetchone()
        return _serialize_user(row) if row is not None else None

    # ------------------------------------------------------------------
    # Documents
    # ------------------------------------------------------------------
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
        with self._connect() as conn:
            row = conn.execute(
                """
                INSERT INTO dbo.documents (
                    user_id, original_name, stored_name, file_path,
                    file_type, file_size, page_count, chunk_count,
                    status, error_message
                )
                OUTPUT INSERTED.*
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    original_name,
                    stored_name,
                    file_path,
                    file_type,
                    int(file_size),
                    int(page_count),
                    int(chunk_count),
                    status,
                    error_message,
                ),
            ).fetchone()
        return row

    def list_documents(self, user_id: int) -> list[dict]:
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT * FROM dbo.documents
                WHERE user_id = ?
                ORDER BY created_at DESC, id DESC
                """,
                (user_id,),
            ).fetchall()

    def get_document(self, doc_id: int, user_id: Optional[int] = None) -> Optional[dict]:
        with self._connect() as conn:
            if user_id is not None:
                return conn.execute(
                    "SELECT * FROM dbo.documents WHERE id = ? AND user_id = ?",
                    (doc_id, user_id),
                ).fetchone()
            return conn.execute(
                "SELECT * FROM dbo.documents WHERE id = ?",
                (doc_id,),
            ).fetchone()

    def get_document_by_name(self, user_id: int, original_name: str) -> Optional[dict]:
        with self._connect() as conn:
            return conn.execute(
                """
                SELECT TOP (1) * FROM dbo.documents
                WHERE user_id = ? AND original_name = ?
                ORDER BY id DESC
                """,
                (user_id, original_name),
            ).fetchone()

    def update_document_status(
        self,
        doc_id: int,
        status: str,
        chunk_count: Optional[int] = None,
        page_count: Optional[int] = None,
        error_message: Optional[str] = None,
    ) -> bool:
        fields = ["status = ?"]
        params: list = [status]
        if chunk_count is not None:
            fields.append("chunk_count = ?")
            params.append(int(chunk_count))
        if page_count is not None:
            fields.append("page_count = ?")
            params.append(int(page_count))
        if error_message is not None or status == "ready":
            fields.append("error_message = ?")
            params.append(error_message)
        params.append(doc_id)

        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE dbo.documents SET {', '.join(fields)} WHERE id = ?",
                params,
            )
            return cur.rowcount > 0

    def delete_document(self, doc_id: int, user_id: int) -> Optional[dict]:
        with self._connect() as conn:
            return conn.execute(
                "DELETE FROM dbo.documents OUTPUT DELETED.* WHERE id = ? AND user_id = ?",
                (doc_id, user_id),
            ).fetchone()

    def delete_all_documents(self, user_id: int) -> list[dict]:
        with self._connect() as conn:
            return conn.execute(
                "DELETE FROM dbo.documents OUTPUT DELETED.* WHERE user_id = ?",
                (user_id,),
            ).fetchall()

    # ------------------------------------------------------------------
    # Conversations & Messages
    # ------------------------------------------------------------------
    def create_conversation(
        self, user_id: int, title: str = DEFAULT_CONVERSATION_TITLE
    ) -> dict:
        clean_title = (title if isinstance(title, str) else "").strip()[:120]
        if not clean_title:
            clean_title = DEFAULT_CONVERSATION_TITLE

        with self._connect() as conn:
            row = conn.execute(
                """
                INSERT INTO dbo.conversations (user_id, title)
                OUTPUT INSERTED.id, INSERTED.user_id, INSERTED.title,
                       0 AS message_count, INSERTED.created_at, INSERTED.updated_at
                VALUES (?, ?)
                """,
                (user_id, clean_title),
            ).fetchone()
        return _serialize_conversation(row)

    def list_conversations(self, user_id: int, limit: int = 50) -> list[dict]:
        safe_limit = max(1, min(int(limit), 200))
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT TOP (?) * FROM ({_CONVERSATION_SELECT} WHERE c.user_id = ?) AS t
                ORDER BY t.updated_at DESC, t.id DESC
                """,
                (safe_limit, user_id),
            ).fetchall()
        return [_serialize_conversation(r) for r in rows]

    def get_conversation(self, conversation_id: int, user_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                f"{_CONVERSATION_SELECT} WHERE c.id = ? AND c.user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
        return _serialize_conversation(row) if row is not None else None

    def update_conversation_title(
        self, conversation_id: int, user_id: int, title: str
    ) -> Optional[dict]:
        clean_title = (title if isinstance(title, str) else "").strip()[:120]
        if not clean_title:
            raise ValueError("Tiêu đề cuộc trò chuyện không được để trống.")

        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE dbo.conversations
                SET title = ?, updated_at = SYSUTCDATETIME()
                WHERE id = ? AND user_id = ?
                """,
                (clean_title, conversation_id, user_id),
            )
            if cur.rowcount == 0:
                return None

        return self.get_conversation(conversation_id, user_id)

    def delete_conversation(self, conversation_id: int, user_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM dbo.conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
            return cur.rowcount > 0

    def add_message(
        self,
        conversation_id: int,
        role: str,
        content: str,
        sources: Optional[list[dict]] = None,
        abstained: bool = False,
        timing: Optional[dict] = None,
    ) -> dict:
        sources_json = json.dumps(sources or [], ensure_ascii=False)
        timing_json = json.dumps(timing or {}, ensure_ascii=False)
        abstained_bit = 1 if abstained else 0

        with self._connect() as conn:
            row = conn.execute(
                """
                INSERT INTO dbo.messages (
                    conversation_id, role, content, sources_json, abstained, timing_json
                )
                OUTPUT INSERTED.*
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conversation_id, role, content, sources_json, abstained_bit, timing_json),
            ).fetchone()
            conn.execute(
                "UPDATE dbo.conversations SET updated_at = SYSUTCDATETIME() WHERE id = ?",
                (conversation_id,),
            )
        return _serialize_message(row)

    def get_messages(
        self,
        conversation_id: int,
        user_id: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> list[dict]:
        params: list = []
        top_clause = ""
        if limit is not None:
            top_clause = "TOP (?) "
            params.append(max(0, int(limit)))
        params.append(conversation_id)

        if user_id is not None:
            sql = f"""
                SELECT {top_clause}m.*
                FROM dbo.messages m
                INNER JOIN dbo.conversations c ON c.id = m.conversation_id
                WHERE m.conversation_id = ? AND c.user_id = ?
                ORDER BY m.id ASC
            """
            params.append(user_id)
        else:
            sql = f"""
                SELECT {top_clause}m.*
                FROM dbo.messages m
                WHERE m.conversation_id = ?
                ORDER BY m.id ASC
            """

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_serialize_message(r) for r in rows]

    def get_conversation_with_messages(
        self, conversation_id: int, user_id: int
    ) -> Optional[dict]:
        conv = self.get_conversation(conversation_id, user_id)
        if conv is None:
            return None
        messages = self.get_messages(conversation_id, user_id=user_id)
        return {"conversation": conv, "messages": messages}

    def get_recent_history(
        self, conversation_id: int, max_turns: int = config.MAX_HISTORY_TURNS
    ) -> list[dict]:
        max_messages = max(0, int(max_turns)) * 2
        if max_messages == 0:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT TOP (?) role, content
                FROM dbo.messages
                WHERE conversation_id = ?
                ORDER BY id DESC
                """,
                (max_messages, conversation_id),
            ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    # ------------------------------------------------------------------
    # Dashboard Stats
    # ------------------------------------------------------------------
    def get_user_stats(self, user_id: int) -> dict:
        with self._connect() as conn:
            doc_stats = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_documents,
                    COALESCE(SUM(CAST(chunk_count AS BIGINT)), 0) AS total_chunks,
                    COALESCE(SUM(file_size), 0) AS total_storage_bytes,
                    COALESCE(SUM(CASE WHEN file_type = 'pdf' THEN 1 ELSE 0 END), 0) AS pdf_count,
                    COALESCE(SUM(CASE WHEN file_type = 'docx' THEN 1 ELSE 0 END), 0) AS docx_count
                FROM dbo.documents
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()

            conv_count_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM dbo.conversations WHERE user_id = ?",
                (user_id,),
            ).fetchone()

            msg_count_row = conn.execute(
                """
                SELECT COUNT(m.id) AS cnt
                FROM dbo.messages m
                INNER JOIN dbo.conversations c ON c.id = m.conversation_id
                WHERE c.user_id = ?
                """,
                (user_id,),
            ).fetchone()

            recent_doc_rows = conn.execute(
                """
                SELECT TOP (5) * FROM dbo.documents
                WHERE user_id = ?
                ORDER BY created_at DESC, id DESC
                """,
                (user_id,),
            ).fetchall()

        recent_documents = [serialize_document(r) for r in recent_doc_rows]
        recent_conversations = self.list_conversations(user_id, limit=5)

        return {
            "total_documents": int(doc_stats["total_documents"]),
            "total_chunks": int(doc_stats["total_chunks"]),
            "total_conversations": int(conv_count_row["cnt"]),
            "total_messages": int(msg_count_row["cnt"]),
            "total_storage_bytes": int(doc_stats["total_storage_bytes"]),
            "pdf_count": int(doc_stats["pdf_count"]),
            "docx_count": int(doc_stats["docx_count"]),
            "recent_documents": recent_documents,
            "recent_conversations": recent_conversations,
        }

    def get_total_chunks(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(CAST(chunk_count AS BIGINT)), 0) AS total FROM dbo.documents"
            ).fetchone()
        return int(row["total"]) if row is not None else 0
