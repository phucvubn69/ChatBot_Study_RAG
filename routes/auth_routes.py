"""Blueprint xác thực người dùng (/api/auth/*) và decorator bảo vệ phiên đăng nhập."""
from __future__ import annotations

from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request, session

from core.database import Database, DuplicateUserError

auth_bp = Blueprint("auth", __name__)


def get_db() -> Database:
    """Lấy thể hiện Database hiện tại từ app.extensions."""
    return current_app.extensions["db"]


def login_required(fn):
    """Decorator bắt buộc người dùng phải đăng nhập hợp lệ và gắn g.user_id / g.current_user."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        user_id = session.get("user_id")
        if not isinstance(user_id, int) or isinstance(user_id, bool):
            return jsonify({"error": "Vui lòng đăng nhập để tiếp tục."}), 401

        user = get_db().get_user_by_id(user_id)
        if user is None:
            session.clear()
            return jsonify({"error": "Vui lòng đăng nhập để tiếp tục."}), 401

        g.user_id = user["id"]
        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper


@auth_bp.post("/api/auth/register")
def register():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Dữ liệu đăng ký không hợp lệ."}), 400

    username = data.get("username")
    email = data.get("email")
    password = data.get("password")
    full_name = data.get("full_name", "")

    if not isinstance(username, str) or not isinstance(email, str) or not isinstance(password, str):
        return jsonify({"error": "Vui lòng nhập đầy đủ tên đăng nhập, email và mật khẩu."}), 400
    if full_name is not None and not isinstance(full_name, str):
        return jsonify({"error": "Họ tên không hợp lệ."}), 400

    try:
        user = get_db().create_user(
            username=username,
            email=email,
            password=password,
            full_name=full_name or "",
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except DuplicateUserError as exc:
        return jsonify({"error": str(exc)}), 409

    session.clear()
    session["user_id"] = user["id"]
    session.permanent = True
    return jsonify({"user": user}), 201


@auth_bp.post("/api/auth/login")
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Dữ liệu đăng nhập không hợp lệ."}), 400

    identifier = data.get("identifier")
    if identifier is None:
        identifier = data.get("username")
    if identifier is None:
        identifier = data.get("email")
    password = data.get("password")

    if (
        not isinstance(identifier, str)
        or not identifier.strip()
        or not isinstance(password, str)
        or not password
    ):
        return jsonify({"error": "Vui lòng nhập tên đăng nhập/email và mật khẩu."}), 400

    user = get_db().authenticate_user(identifier, password)
    if user is None:
        return jsonify({"error": "Tên đăng nhập/email hoặc mật khẩu không đúng."}), 401

    session.clear()
    session["user_id"] = user["id"]
    session.permanent = True
    return jsonify({"user": user}), 200


@auth_bp.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify({"ok": True}), 200


@auth_bp.get("/api/auth/me")
def me():
    user_id = session.get("user_id")
    if isinstance(user_id, int) and not isinstance(user_id, bool):
        user = get_db().get_user_by_id(user_id)
        if user is not None:
            return jsonify({"authenticated": True, "user": user}), 200
        session.clear()
    return jsonify({"authenticated": False, "user": None}), 200
