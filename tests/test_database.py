"""Unit tests for core/database.py (SQL Server schema, auth hashing, CRUD, isolation, stats)."""
from __future__ import annotations

import os
import sys
import unittest

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from core.database import Database, DuplicateUserError, serialize_document  # noqa: F401
from tests.mssql_helpers import clear_tables, create_test_database, drop_test_database


class TestDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._shared_db = create_test_database("db")

    @classmethod
    def tearDownClass(cls):
        drop_test_database(cls._shared_db)

    def setUp(self):
        self.db = self._shared_db
        clear_tables(self.db)

    def test_schema_foreign_keys_cascade_and_case_insensitive(self):
        with self.db._connect() as conn:
            tables = {
                r["name"] for r in conn.execute("SELECT name FROM sys.tables").fetchall()
            }
            self.assertTrue({"users", "documents", "conversations", "messages"} <= tables)
            fks = conn.execute(
                "SELECT name, delete_referential_action_desc AS action FROM sys.foreign_keys"
            ).fetchall()
            self.assertEqual(len(fks), 3)
            self.assertTrue(all(fk["action"] == "CASCADE" for fk in fks))

        # init_db is idempotent (re-running on an existing schema must not fail)
        self.db.init_db()

        # Deleting a user cascades to documents/conversations/messages
        u = self.db.create_user("cascade_u", "cascade@test.com", "pass1234")
        self.db.create_document(u["id"], "x.pdf", "x.pdf", "/tmp/x.pdf", "pdf", 1)
        c = self.db.create_conversation(u["id"])
        self.db.add_message(c["id"], "user", "Xin chào")
        with self.db._connect() as conn:
            conn.execute("DELETE FROM dbo.users WHERE id = ?", (u["id"],))
        self.assertEqual(self.db.list_documents(u["id"]), [])
        self.assertEqual(self.db.get_messages(c["id"]), [])

        # created_at keeps the legacy "YYYY-MM-DD HH:MM:SS" string format
        u2 = self.db.create_user("fmt_user", "fmt@test.com", "pass1234")
        self.assertRegex(u2["created_at"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")

    def test_user_creation_hashing_and_authentication(self):
        user = self.db.create_user("nguyen_an", "An@Example.COM", "MatKhau123!", "Nguyễn An")
        self.assertEqual(user["username"], "nguyen_an")
        self.assertEqual(user["email"], "an@example.com")
        self.assertEqual(user["full_name"], "Nguyễn An")
        self.assertNotIn("password_hash", user)

        # Password is stored hashed, never plaintext
        with self.db._connect() as conn:
            row = conn.execute(
                "SELECT password_hash FROM dbo.users WHERE id = ?", (user["id"],)
            ).fetchone()
            self.assertNotEqual(row["password_hash"], "MatKhau123!")
            self.assertIn(":", row["password_hash"])

        # Login by username & email (case-insensitive)
        u1 = self.db.authenticate_user("NGUYEN_AN", "MatKhau123!")
        self.assertIsNotNone(u1)
        self.assertEqual(u1["id"], user["id"])
        self.assertNotIn("password_hash", u1)

        u2 = self.db.authenticate_user("AN@example.com", "MatKhau123!")
        self.assertIsNotNone(u2)
        self.assertEqual(u2["id"], user["id"])

        # Wrong password -> None
        self.assertIsNone(self.db.authenticate_user("nguyen_an", "wrongpass"))
        self.assertIsNone(self.db.authenticate_user("unknown", "MatKhau123!"))

        # Lookup helpers never leak password_hash
        by_id = self.db.get_user_by_id(user["id"])
        by_name = self.db.get_user_by_username("NGUYEN_AN")
        self.assertNotIn("password_hash", by_id)
        self.assertNotIn("password_hash", by_name)

    def test_user_validation_and_duplicates(self):
        self.db.create_user("alice_01", "alice@test.edu", "secret123")

        with self.assertRaises(DuplicateUserError):
            self.db.create_user("ALICE_01", "other@test.edu", "secret123")
        with self.assertRaises(DuplicateUserError):
            self.db.create_user("alice_02", "ALICE@test.edu", "secret123")

        for bad_args in [
            ("ab", "ok@test.com", "secret123"),            # username too short
            ("bad user!", "ok@test.com", "secret123"),     # invalid chars
            ("valid_u", "not-an-email", "secret123"),      # invalid email
            ("valid_u", "ok@test.com", "12345"),           # short password
        ]:
            with self.assertRaises(ValueError):
                self.db.create_user(*bad_args)

    def test_documents_crud_isolation_and_safe_serialization(self):
        u1 = self.db.create_user("user_one", "u1@test.com", "pass1234")
        u2 = self.db.create_user("user_two", "u2@test.com", "pass1234")

        d1 = self.db.create_document(
            u1["id"], "giao_trinh.pdf", "abcd_giao_trinh.pdf", "/secret/path/abcd.pdf",
            "pdf", 12345, page_count=10, chunk_count=25, status="ready"
        )
        d2 = self.db.create_document(
            u1["id"], "bai_giang.docx", "efgh_bai_giang.docx", "/secret/path/efgh.docx",
            "docx", 5432, page_count=3, chunk_count=8, status="processing"
        )
        d3 = self.db.create_document(
            u2["id"], "u2_file.pdf", "ijkl_u2.pdf", "/secret/path/ijkl.pdf",
            "pdf", 999, page_count=2, chunk_count=4, status="ready"
        )

        # Safe DTO omits physical file_path and stored_name
        dto = serialize_document(d1)
        self.assertNotIn("file_path", dto)
        self.assertNotIn("stored_name", dto)
        self.assertEqual(dto["original_name"], "giao_trinh.pdf")

        # List newest first and isolated by user
        u1_docs = self.db.list_documents(u1["id"])
        self.assertEqual([d["id"] for d in u1_docs], [d2["id"], d1["id"]])

        # Cross-user get/delete denied
        self.assertIsNone(self.db.get_document(d1["id"], user_id=u2["id"]))
        self.assertIsNone(self.db.delete_document(d1["id"], user_id=u2["id"]))

        # Status update
        self.assertTrue(self.db.update_document_status(d2["id"], "ready", chunk_count=12, page_count=4))
        d2_updated = self.db.get_document(d2["id"], user_id=u1["id"])
        self.assertEqual(d2_updated["status"], "ready")
        self.assertEqual(d2_updated["chunk_count"], 12)
        self.assertEqual(d2_updated["page_count"], 4)

        # Delete single & delete all scoped to user
        deleted = self.db.delete_document(d1["id"], user_id=u1["id"])
        self.assertEqual(deleted["id"], d1["id"])
        self.assertEqual(len(self.db.list_documents(u1["id"])), 1)
        self.assertEqual(len(self.db.list_documents(u2["id"])), 1)

        removed_all = self.db.delete_all_documents(u1["id"])
        self.assertEqual(len(removed_all), 1)
        self.assertEqual(self.db.list_documents(u1["id"]), [])
        self.assertEqual(len(self.db.list_documents(u2["id"])), 1)

    def test_conversations_messages_cascade_and_history(self):
        u1 = self.db.create_user("chat_u1", "cu1@test.com", "pass1234")
        u2 = self.db.create_user("chat_u2", "cu2@test.com", "pass1234")

        conv = self.db.create_conversation(u1["id"])
        self.assertEqual(conv["title"], "Cuộc trò chuyện mới")
        self.assertEqual(conv["message_count"], 0)

        # Cross-user access blocked
        self.assertIsNone(self.db.get_conversation(conv["id"], u2["id"]))
        self.assertIsNone(self.db.update_conversation_title(conv["id"], u2["id"], "Hacked"))
        self.assertFalse(self.db.delete_conversation(conv["id"], u2["id"]))

        # Rename & empty title validation
        renamed = self.db.update_conversation_title(conv["id"], u1["id"], "Ôn tập RAG")
        self.assertEqual(renamed["title"], "Ôn tập RAG")
        with self.assertRaises(ValueError):
            self.db.update_conversation_title(conv["id"], u1["id"], "   ")

        # Add multiple turns & verify JSON parsing + history truncation
        for i in range(5):
            self.db.add_message(conv["id"], "user", f"Câu hỏi {i}")
            self.db.add_message(
                conv["id"],
                "assistant",
                f"Trả lời {i} [Nguồn 1]",
                sources=[{"index": 1, "source": "doc.pdf", "page": i + 1, "score": 0.85, "text": "snippet"}],
                abstained=(i == 4),
                timing={"retrieval_ms": 10, "generation_ms": 200},
            )

        bundle = self.db.get_conversation_with_messages(conv["id"], u1["id"])
        self.assertEqual(bundle["conversation"]["message_count"], 10)
        self.assertEqual(len(bundle["messages"]), 10)
        self.assertEqual(bundle["messages"][1]["sources"][0]["page"], 1)
        self.assertFalse(bundle["messages"][1]["abstained"])
        self.assertTrue(bundle["messages"][9]["abstained"])

        # Recent history bounded to max_turns*2 in chronological order
        hist = self.db.get_recent_history(conv["id"], max_turns=2)
        self.assertEqual(len(hist), 4)
        self.assertEqual(hist[0]["content"], "Câu hỏi 3")
        self.assertEqual(hist[-1]["content"], "Trả lời 4 [Nguồn 1]")

        # User 2 cannot read User 1's messages
        self.assertEqual(self.db.get_messages(conv["id"], user_id=u2["id"]), [])

        # Cascade delete removes messages
        self.assertTrue(self.db.delete_conversation(conv["id"], u1["id"]))
        self.assertEqual(self.db.get_messages(conv["id"]), [])

    def test_user_stats_and_sql_injection_safety(self):
        u1 = self.db.create_user("stats_u1", "su1@test.com", "pass1234")
        u2 = self.db.create_user("stats_u2", "su2@test.com", "pass1234")

        self.db.create_document(u1["id"], "a.pdf", "1.pdf", "/tmp/1.pdf", "pdf", 1000, 2, 5)
        self.db.create_document(u1["id"], "b.docx", "2.docx", "/tmp/2.docx", "docx", 2000, 3, 7)
        self.db.create_document(u2["id"], "c.pdf", "3.pdf", "/tmp/3.pdf", "pdf", 9999, 9, 99)

        c1 = self.db.create_conversation(u1["id"], "'; DROP TABLE users; --")
        self.db.add_message(c1["id"], "user", "Hi")
        self.db.add_message(c1["id"], "assistant", "Hello")

        stats = self.db.get_user_stats(u1["id"])
        self.assertEqual(stats["total_documents"], 2)
        self.assertEqual(stats["total_chunks"], 12)
        self.assertEqual(stats["total_conversations"], 1)
        self.assertEqual(stats["total_messages"], 2)
        self.assertEqual(stats["total_storage_bytes"], 3000)
        self.assertEqual(stats["pdf_count"], 1)
        self.assertEqual(stats["docx_count"], 1)
        self.assertEqual(len(stats["recent_documents"]), 2)
        self.assertNotIn("file_path", stats["recent_documents"][0])

        # SQL injection payload did not drop users table
        self.assertIsNotNone(self.db.get_user_by_id(u1["id"]))
        self.assertIsNone(self.db.authenticate_user("' OR '1'='1", "anything"))


if __name__ == "__main__":
    unittest.main()
