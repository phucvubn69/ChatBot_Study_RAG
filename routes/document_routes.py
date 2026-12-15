"""Blueprint quản lý tài liệu (/api/documents/*): liệt kê, tải lên an toàn, xoá và reset."""
from __future__ import annotations

import os
import re
import unicodedata
import uuid
from functools import wraps
from typing import Optional

from flask import Blueprint, current_app, g, jsonify, request

import config
from core.database import serialize_document
from routes.auth_routes import get_db, login_required

document_bp = Blueprint("documents", __name__)

_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def safe_filename(name: str) -> str:
    """Làm sạch tên file: giữ dấu tiếng Việt, chặn path traversal và ký tự nguy hiểm."""
    raw = unicodedata.normalize("NFC", str(name or ""))
    # Chỉ lấy basename sau khi chuẩn hoá dấu phân cách để loại hoàn toàn ../ hoặc đường dẫn tuyệt đối
    base = os.path.basename(raw.replace("\\", "/"))
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(". ")
    # Loại chuỗi '..' còn sót lại
    while ".." in cleaned:
        cleaned = cleaned.replace("..", ".")
    cleaned = cleaned.strip(". ")
    if not cleaned:
        return "tai_lieu"

    stem, ext = os.path.splitext(cleaned)
    stem = stem.strip(". ") or "tai_lieu"
    if stem.upper() in _WINDOWS_RESERVED_NAMES:
        stem = f"_{stem}"

    max_stem_len = max(16, 180 - len(ext))
    if len(stem) > max_stem_len:
        stem = stem[:max_stem_len].rstrip(". ")

    return f"{stem}{ext}"


def get_file_extension(name: str) -> str:
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[1].lower()


def _resolve_document_path(doc: Optional[dict]) -> Optional[str]:
    """Dựng lại đường dẫn vật lý từ UPLOAD_DIR/user_<id>/<stored_name> để không phụ thuộc máy gốc."""
    if not doc:
        return None
    upload_root = current_app.config["UPLOAD_DIR"]
    user_id = doc.get("user_id")
    stored_name = doc.get("stored_name")
    if user_id is not None and stored_name:
        candidate = os.path.join(upload_root, f"user_{user_id}", str(stored_name))
        if os.path.isfile(candidate):
            return candidate
    raw_path = doc.get("file_path")
    if raw_path:
        if os.path.isabs(raw_path):
            return raw_path if os.path.isfile(raw_path) else None
        rel_candidate = os.path.join(upload_root, raw_path)
        if os.path.isfile(rel_candidate):
            return rel_candidate
    return None


def _get_chatbot():
    getter = current_app.extensions.get("get_chatbot")
    if callable(getter):
        return getter()
    return current_app.extensions["chatbot"]


def serialize_document_writes(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with current_app.extensions["document_write_lock"]:
            return fn(*args, **kwargs)

    return wrapped


def _safe_remove_file(path: Optional[str]) -> None:
    if not path:
        return
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        current_app.logger.warning("Không thể xoá file tạm trên đĩa: %s", path)


def _build_user_upload_path(user_id: int, clean_name: str) -> tuple[str, str]:
    upload_root = os.path.abspath(current_app.config.get("UPLOAD_DIR", config.UPLOAD_DIR))
    user_dir = os.path.abspath(os.path.join(upload_root, f"user_{int(user_id)}"))
    if os.path.commonpath([upload_root, user_dir]) != upload_root:
        raise ValueError("Đường dẫn thư mục tải lên không hợp lệ.")
    os.makedirs(user_dir, exist_ok=True)

    stored_name = f"{uuid.uuid4().hex[:8]}_{clean_name}"
    dest_path = os.path.abspath(os.path.join(user_dir, stored_name))
    if (
        os.path.commonpath([upload_root, dest_path]) != upload_root
        or os.path.commonpath([user_dir, dest_path]) != user_dir
    ):
        raise ValueError("Tên file không hợp lệ.")
    return stored_name, dest_path


@document_bp.get("/api/documents")
@login_required
def list_documents():
    docs = [serialize_document(d) for d in get_db().list_documents(g.user_id)]
    return jsonify({"documents": docs}), 200


@document_bp.post("/api/documents/upload")
@login_required
@serialize_document_writes
def upload_documents():
    uploaded = list(request.files.getlist("files")) + list(request.files.getlist("file"))
    valid_files = [f for f in uploaded if f is not None and (f.filename or "").strip()]
    if not valid_files:
        return jsonify({"error": "Chưa chọn file nào để tải lên."}), 400

    db = get_db()
    chatbot = _get_chatbot()
    max_bytes = current_app.config.get("MAX_CONTENT_LENGTH") or (
        config.MAX_UPLOAD_MB * 1024 * 1024
    )
    results = []

    for f in valid_files:
        clean_name = safe_filename(f.filename or "")
        ext = get_file_extension(clean_name)
        if ext not in config.ALLOWED_EXTENSIONS:
            results.append(
                {
                    "ok": False,
                    "name": clean_name,
                    "error": "Chỉ hỗ trợ định dạng file PDF hoặc DOCX.",
                }
            )
            continue

        dest_path: Optional[str] = None
        doc_row: Optional[dict] = None
        try:
            stored_name, dest_path = _build_user_upload_path(g.user_id, clean_name)
            f.save(dest_path)
            file_size = os.path.getsize(dest_path)

            if file_size <= 0:
                _safe_remove_file(dest_path)
                results.append(
                    {
                        "ok": False,
                        "name": clean_name,
                        "error": "File tải lên rỗng (0 byte).",
                    }
                )
                continue

            if max_bytes and file_size > max_bytes:
                _safe_remove_file(dest_path)
                results.append(
                    {
                        "ok": False,
                        "name": clean_name,
                        "error": f"File vượt quá dung lượng tối đa ({config.MAX_UPLOAD_MB} MB).",
                    }
                )
                continue

            existing_doc = db.get_document_by_name(g.user_id, clean_name)

            relative_path = os.path.join(f"user_{g.user_id}", stored_name)

            # Tạo bản ghi tạm để lấy document_id gắn vào metadata FAISS; rollback sạch nếu lỗi
            doc_row = db.create_document(
                user_id=g.user_id,
                original_name=clean_name,
                stored_name=stored_name,
                file_path=relative_path,
                file_type=ext,
                file_size=file_size,
                page_count=0,
                chunk_count=0,
                status="processing",
            )

            info = chatbot.ingest_document(
                file_path=dest_path,
                original_name=clean_name,
                document_id=doc_row["id"],
                user_id=g.user_id,
            )

            db.update_document_status(
                doc_row["id"],
                status="ready",
                chunk_count=int(info.get("chunk_count", 0)),
                page_count=int(info.get("page_count", 0)),
                error_message=None,
            )

            # Chỉ xoá bản trùng tên cũ sau khi bản mới đã xử lý & lập chỉ mục thành công
            if existing_doc is not None and existing_doc["id"] != doc_row["id"]:
                chatbot.delete_document_vectors(existing_doc["id"], user_id=g.user_id)
                db.delete_document(existing_doc["id"], g.user_id)
                _safe_remove_file(_resolve_document_path(existing_doc))

            saved_doc = db.get_document(doc_row["id"], g.user_id)
            results.append(
                {
                    "ok": True,
                    "name": clean_name,
                    "document": serialize_document(saved_doc),
                }
            )
        except Exception as exc:  # noqa: BLE001
            if doc_row is not None:
                try:
                    chatbot.delete_document_vectors(doc_row["id"], user_id=g.user_id)
                except Exception:  # noqa: BLE001
                    pass
                db.delete_document(doc_row["id"], g.user_id)
            _safe_remove_file(dest_path)
            results.append(
                {
                    "ok": False,
                    "name": clean_name,
                    "error": str(exc) or "Không thể xử lý tài liệu.",
                }
            )

    docs = [serialize_document(d) for d in db.list_documents(g.user_id)]
    return jsonify({"results": results, "documents": docs}), 200


@document_bp.delete("/api/documents/<int:doc_id>")
@login_required
@serialize_document_writes
def delete_document(doc_id: int):
    db = get_db()
    document = db.get_document(doc_id, g.user_id)
    if document is None:
        return jsonify({"error": "Không tìm thấy tài liệu."}), 404

    chatbot = _get_chatbot()
    chatbot.delete_document_vectors(doc_id, user_id=g.user_id)
    db.delete_document(doc_id, g.user_id)
    _safe_remove_file(_resolve_document_path(document))

    docs = [serialize_document(d) for d in db.list_documents(g.user_id)]
    return jsonify({"ok": True, "deleted_id": doc_id, "documents": docs}), 200


@document_bp.post("/api/documents/reset")
@login_required
@serialize_document_writes
def reset_documents():
    db = get_db()
    chatbot = _get_chatbot()
    chatbot.clear_user_vectors(g.user_id)
    deleted_docs = db.delete_all_documents(g.user_id)

    for doc in deleted_docs:
        _safe_remove_file(_resolve_document_path(doc))

    return jsonify({"ok": True, "deleted_count": len(deleted_docs), "documents": []}), 200
