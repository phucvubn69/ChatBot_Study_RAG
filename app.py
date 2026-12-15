"""Flask Application Factory và entrypoint chính cho RAG Study Bot."""
from __future__ import annotations

import os
import threading
from datetime import timedelta
from typing import Any, Optional

from flask import Flask, jsonify, render_template

import config
from core.database import Database
from routes.auth_routes import auth_bp
from routes.chat_routes import chat_bp
from routes.document_routes import document_bp


def _resolve_total_chunks(app: Flask) -> int:
    """Lấy tổng số chunk đang lập chỉ mục mà không ép tải mô hình Embedding lúc khởi động."""
    bot = app.extensions.get("chatbot")
    if bot is not None:
        for attr in ("rag_engine", "rag"):
            engine = getattr(bot, attr, None)
            if engine is not None and callable(getattr(engine, "count_chunks", None)):
                try:
                    return int(engine.count_chunks())
                except Exception:  # noqa: BLE001
                    pass
        if callable(getattr(bot, "count_chunks", None)):
            try:
                return int(bot.count_chunks())
            except Exception:  # noqa: BLE001
                pass
        store = getattr(bot, "store", None)
        if store is not None:
            try:
                return int(len(store))
            except Exception:  # noqa: BLE001
                pass

    db: Optional[Database] = app.extensions.get("db")
    if db is not None:
        try:
            return int(db.get_total_chunks())
        except Exception:  # noqa: BLE001
            pass
    return 0


def create_app(
    db: Optional[Database] = None,
    chatbot_service: Optional[Any] = None,
    test_config: Optional[dict] = None,
) -> Flask:
    """Khởi tạo Flask app hỗ trợ dependency injection cho kiểm thử."""
    app = Flask(
        __name__,
        template_folder=os.path.join(config.BASE_DIR, "templates"),
        static_folder=os.path.join(config.BASE_DIR, "static"),
    )

    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        MAX_CONTENT_LENGTH=config.MAX_UPLOAD_MB * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=config.SESSION_LIFETIME_DAYS),
        UPLOAD_DIR=config.UPLOAD_DIR,
        MSSQL_DATABASE=config.MSSQL_DATABASE,
    )
    app.json.ensure_ascii = False

    if test_config:
        app.config.update(test_config)

    os.makedirs(app.config["UPLOAD_DIR"], exist_ok=True)

    database = db if db is not None else Database(database=app.config["MSSQL_DATABASE"])
    chatbot_lock = threading.Lock()

    app.extensions["db"] = database
    app.extensions["chatbot"] = chatbot_service
    app.extensions["document_write_lock"] = threading.Lock()

    def _get_chatbot():
        if app.extensions["chatbot"] is None:
            with chatbot_lock:
                if app.extensions["chatbot"] is None:
                    from core.chatbot_service import ChatbotService

                    app.extensions["chatbot"] = ChatbotService()
        return app.extensions["chatbot"]

    app.extensions["get_chatbot"] = _get_chatbot

    # Đăng ký các Blueprint REST API
    app.register_blueprint(auth_bp)
    app.register_blueprint(document_bp)
    app.register_blueprint(chat_bp)

    # ------------------------------------------------------------------
    # Trang chính & Kiểm tra sức khoẻ hệ thống
    # ------------------------------------------------------------------
    @app.get("/")
    def index():
        return render_template(
            "index.html",
            max_mb=config.MAX_UPLOAD_MB,
            gemini_configured=config.gemini_configured(),
        )

    @app.get("/health")
    @app.get("/api/health")
    def health():
        return (
            jsonify(
                {
                    "status": "ok",
                    "gemini_configured": config.gemini_configured(),
                    "model": config.GEMINI_MODEL,
                    "embedding_model": config.EMBEDDING_MODEL,
                    "total_chunks": _resolve_total_chunks(app),
                }
            ),
            200,
        )

    # ------------------------------------------------------------------
    # Global JSON Error Handlers
    # ------------------------------------------------------------------
    @app.errorhandler(400)
    def handle_400(_err):
        return jsonify({"error": "Yêu cầu không hợp lệ."}), 400

    @app.errorhandler(401)
    def handle_401(_err):
        return jsonify({"error": "Vui lòng đăng nhập để tiếp tục."}), 401

    @app.errorhandler(403)
    def handle_403(_err):
        return jsonify({"error": "Bạn không có quyền thực hiện thao tác này."}), 403

    @app.errorhandler(404)
    def handle_404(_err):
        return jsonify({"error": "Không tìm thấy tài nguyên yêu cầu."}), 404

    @app.errorhandler(405)
    def handle_405(_err):
        return jsonify({"error": "Phương thức HTTP không được hỗ trợ."}), 405

    @app.errorhandler(413)
    def handle_413(_err):
        return (
            jsonify({"error": f"File quá lớn (tối đa {config.MAX_UPLOAD_MB} MB)."}),
            413,
        )

    @app.errorhandler(500)
    def handle_500(_err):
        return jsonify({"error": "Đã xảy ra lỗi hệ thống. Vui lòng thử lại sau."}), 500

    @app.errorhandler(502)
    def handle_502(_err):
        return (
            jsonify({"error": "Không thể kết nối đến dịch vụ AI. Vui lòng thử lại sau."}),
            502,
        )

    return app


if __name__ == "__main__":
    config.ensure_directories()
    application = create_app()
    if not config.gemini_configured():
        print(
            "\n[CẢNH BÁO] Chưa điền GEMINI_API_KEY trong file .env - "
            "chatbot chưa thể sinh câu trả lời.\n"
        )
    print(f"Mở trình duyệt tại: http://localhost:{config.FLASK_PORT}")
    application.run(
        host=config.FLASK_HOST,
        port=config.FLASK_PORT,
        debug=config.FLASK_DEBUG,
        threaded=True,
    )
