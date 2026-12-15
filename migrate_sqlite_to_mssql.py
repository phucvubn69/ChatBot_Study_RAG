
from __future__ import annotations

import os
import sqlite3
import sys

import config
from core.database import Database

TABLES = [
    ("users", ["id", "username", "email", "full_name", "password_hash", "created_at"]),
    ("documents", [
        "id", "user_id", "original_name", "stored_name", "file_path", "file_type",
        "file_size", "page_count", "chunk_count", "status", "error_message", "created_at",
    ]),
    ("conversations", ["id", "user_id", "title", "created_at", "updated_at"]),
    ("messages", [
        "id", "conversation_id", "role", "content", "sources_json", "abstained",
        "timing_json", "created_at",
    ]),
]


def main(argv: list[str]) -> int:
    force = "--force" in argv
    paths = [a for a in argv if not a.startswith("--")]
    sqlite_path = paths[0] if paths else config.SQLITE_DB_PATH

    if not os.path.isfile(sqlite_path):
        print(f"[LỖI] Không tìm thấy file SQLite: {sqlite_path}")
        return 1

    db = Database()
    print(f"SQL Server: {config.MSSQL_SERVER} / database: {db.database}")
    print(f"Nguồn SQLite: {sqlite_path}")

    src = sqlite3.connect(sqlite_path)
    src.row_factory = sqlite3.Row

    with db._connect() as conn:
        existing = conn.execute("SELECT COUNT(*) AS n FROM dbo.users").fetchone()["n"]
        if existing and not force:
            print(
                "[DỪNG] Database SQL Server đã có dữ liệu. Chạy lại với --force để xoá và chép đè."
            )
            return 1
        if force:
            for table, _ in reversed(TABLES):
                conn.execute(f"DELETE FROM dbo.{table}")

        for table, cols in TABLES:
            rows = src.execute(f"SELECT {', '.join(cols)} FROM {table} ORDER BY id").fetchall()
            placeholders = ", ".join("?" for _ in cols)
            conn.execute(f"SET IDENTITY_INSERT dbo.{table} ON")
            for row in rows:
                values = [row[c] for c in cols]
                if table == "messages":
                    values[cols.index("abstained")] = 1 if row["abstained"] else 0
                conn.execute(
                    f"INSERT INTO dbo.{table} ({', '.join(cols)}) VALUES ({placeholders})",
                    values,
                )
            conn.execute(f"SET IDENTITY_INSERT dbo.{table} OFF")
            # Đặt lại bộ đếm IDENTITY để bản ghi mới tiếp tục sau ID lớn nhất
            max_id = conn.execute(f"SELECT COALESCE(MAX(id), 0) AS m FROM dbo.{table}").fetchone()["m"]
            if max_id:
                conn.execute(f"DBCC CHECKIDENT ('dbo.{table}', RESEED, {int(max_id)}) WITH NO_INFOMSGS")
            print(f"  - {table}: {len(rows)} bản ghi")

    src.close()
    print("Hoàn tất. File app.db được giữ nguyên làm bản sao lưu.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
