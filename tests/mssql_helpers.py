"""Tiện ích kiểm thử: tạo database SQL Server tạm thời (tách biệt hoàn toàn với dữ liệu thật)."""
from __future__ import annotations

import uuid

from core.database import Database

_TABLES_CHILD_FIRST = ("messages", "conversations", "documents", "users")


def create_test_database(prefix: str = "test") -> Database:
    """Tạo database tạm có tên ngẫu nhiên, ví dụ RAG_Test_api_1a2b3c4d."""
    return Database(database=f"RAG_Test_{prefix}_{uuid.uuid4().hex[:8]}")


def clear_tables(db: Database) -> None:
    """Xoá sạch dữ liệu giữa các test case (nhanh hơn tạo lại database)."""
    with db._connect() as conn:
        for table in _TABLES_CHILD_FIRST:
            conn.execute(f"DELETE FROM dbo.{table}")


def drop_test_database(db: Database) -> None:
    db.drop_database()
