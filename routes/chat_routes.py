"""Blueprint quản lý hội thoại, hỏi đáp RAG và thống kê Dashboard (/api/conversations/*, /api/chat, /api/dashboard/stats)."""
from __future__ import annotations

from typing import Optional

from flask import Blueprint, current_app, g, jsonify, request

import config
from core.database import DEFAULT_CONVERSATION_TITLE
from routes.auth_routes import get_db, login_required

chat_bp = Blueprint("chat", __name__)


def _get_chatbot():
    getter = current_app.extensions.get("get_chatbot")
    if callable(getter):
        return getter()
    return current_app.extensions["chatbot"]


def _is_llm_error(exc: Exception) -> bool:
    try:
        from core.chatbot_service import LLMError

        if isinstance(exc, LLMError):
            return True
    except ImportError:
        pass
    return exc.__class__.__name__ == "LLMError"


def _make_conversation_title(question: str) -> str:
    collapsed = " ".join(question.split())
    return collapsed[:60] or DEFAULT_CONVERSATION_TITLE


# ------------------------------------------------------------------
# Dashboard Stats
# ------------------------------------------------------------------
@chat_bp.get("/api/dashboard/stats")
@chat_bp.get("/api/stats")
@login_required
def dashboard_stats():
    stats = get_db().get_user_stats(g.user_id)
    stats["gemini_configured"] = config.gemini_configured()
    stats["model"] = config.GEMINI_MODEL
    return jsonify(stats), 200


# ------------------------------------------------------------------
# Conversations CRUD
# ------------------------------------------------------------------
@chat_bp.get("/api/conversations")
@login_required
def list_conversations():
    raw_limit = request.args.get("limit", "50")
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(limit, 200))
    convs = get_db().list_conversations(g.user_id, limit=limit)
    return jsonify({"conversations": convs}), 200


@chat_bp.post("/api/conversations")
@login_required
def create_conversation():
    data = request.get_json(silent=True)
    if data is None:
        data = {}
    elif not isinstance(data, dict):
        return jsonify({"error": "Dữ liệu yêu cầu không hợp lệ."}), 400

    title = data.get("title")
    if title is not None and not isinstance(title, str):
        return jsonify({"error": "Tiêu đề cuộc trò chuyện không hợp lệ."}), 400

    conv = get_db().create_conversation(
        g.user_id, title=(title or "").strip() or DEFAULT_CONVERSATION_TITLE
    )
    return jsonify({"conversation": conv}), 201


@chat_bp.get("/api/conversations/<int:conv_id>")
@login_required
def get_conversation(conv_id: int):
    payload = get_db().get_conversation_with_messages(conv_id, g.user_id)
    if payload is None:
        return jsonify({"error": "Không tìm thấy cuộc trò chuyện."}), 404
    return jsonify(payload), 200


@chat_bp.patch("/api/conversations/<int:conv_id>")
@login_required
def rename_conversation(conv_id: int):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Dữ liệu yêu cầu không hợp lệ."}), 400

    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        return jsonify({"error": "Tiêu đề cuộc trò chuyện không được để trống."}), 400

    try:
        conv = get_db().update_conversation_title(conv_id, g.user_id, title)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    if conv is None:
        return jsonify({"error": "Không tìm thấy cuộc trò chuyện."}), 404
    return jsonify({"conversation": conv}), 200


@chat_bp.delete("/api/conversations/<int:conv_id>")
@login_required
def delete_conversation(conv_id: int):
    deleted = get_db().delete_conversation(conv_id, g.user_id)
    if not deleted:
        return jsonify({"error": "Không tìm thấy cuộc trò chuyện."}), 404
    return jsonify({"ok": True, "deleted_id": conv_id}), 200


# ------------------------------------------------------------------
# RAG Chat
# ------------------------------------------------------------------
@chat_bp.post("/api/chat")
@login_required
def chat():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Dữ liệu yêu cầu không hợp lệ."}), 400

    raw_question = data.get("question")
    if not isinstance(raw_question, str):
        return jsonify({"error": "Câu hỏi không được để trống."}), 400

    question = raw_question.strip()
    if not question:
        return jsonify({"error": "Câu hỏi không được để trống."}), 400
    if len(question) > config.MAX_QUESTION_LENGTH:
        return (
            jsonify(
                {
                    "error": (
                        f"Câu hỏi quá dài (tối đa {config.MAX_QUESTION_LENGTH} ký tự)."
                    )
                }
            ),
            400,
        )

    db = get_db()

    # Xác thực conversation_id nếu được truyền
    conv: Optional[dict] = None
    raw_conv_id = data.get("conversation_id")
    if raw_conv_id is not None:
        if isinstance(raw_conv_id, bool) or not isinstance(raw_conv_id, int):
            return jsonify({"error": "conversation_id không hợp lệ."}), 400
        conv = db.get_conversation(raw_conv_id, g.user_id)
        if conv is None:
            return jsonify({"error": "Không tìm thấy cuộc trò chuyện."}), 404

    # Lọc document_ids chỉ giữ tài liệu thuộc sở hữu user hiện tại
    scoped_doc_ids: Optional[list[int]] = None
    raw_doc_ids = data.get("document_ids")
    if raw_doc_ids is not None:
        if not isinstance(raw_doc_ids, list):
            return jsonify({"error": "document_ids phải là danh sách ID tài liệu."}), 400
        if len(raw_doc_ids) > 0:
            user_doc_ids = {d["id"] for d in db.list_documents(g.user_id)}
            scoped_doc_ids = [
                did
                for did in raw_doc_ids
                if isinstance(did, int) and not isinstance(did, bool) and did in user_doc_ids
            ]

    history = (
        db.get_recent_history(conv["id"], max_turns=config.MAX_HISTORY_TURNS)
        if conv is not None
        else []
    )

    chatbot = _get_chatbot()
    try:
        result = chatbot.ask(
            question=question,
            history=history,
            user_id=g.user_id,
            document_ids=scoped_doc_ids,
        )
    except Exception as exc:  # noqa: BLE001
        if _is_llm_error(exc):
            return jsonify({"error": str(exc)}), 502
        current_app.logger.exception("Lỗi hệ thống khi xử lý câu hỏi RAG")
        return jsonify({"error": "Đã xảy ra lỗi hệ thống khi xử lý câu hỏi."}), 500

    # Chỉ tạo/cập nhật hội thoại & lưu tin nhắn khi gọi RAG/LLM thành công
    auto_title = _make_conversation_title(question)
    if conv is None:
        conv = db.create_conversation(g.user_id, title=auto_title)
    elif conv["title"] == DEFAULT_CONVERSATION_TITLE and conv.get("message_count", 0) == 0:
        renamed = db.update_conversation_title(conv["id"], g.user_id, auto_title)
        if renamed is not None:
            conv = renamed

    answer = result.get("answer", "")
    sources = result.get("sources") or []
    abstained = bool(result.get("abstained", False))
    timing = result.get("timing") or {}
    best_score = float(result.get("best_score", 0.0))
    cached = bool(result.get("cached", False))

    user_message = db.add_message(conv["id"], "user", question)
    assistant_message = db.add_message(
        conv["id"],
        "assistant",
        answer,
        sources=sources,
        abstained=abstained,
        timing=timing,
    )

    return (
        jsonify(
            {
                "conversation_id": conv["id"],
                "conversation_title": conv["title"],
                "user_message": user_message,
                "assistant_message": assistant_message,
                "answer": answer,
                "sources": sources,
                "abstained": abstained,
                "best_score": best_score,
                "timing": timing,
                "cached": cached,
            }
        ),
        200,
    )
