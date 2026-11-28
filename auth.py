import re
import secrets
import sqlite3

from contextlib import closing
from flask import (
    Blueprint, render_template, request,
    redirect, url_for, session, abort,
    current_app, jsonify
)

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from database import get_db

auth = Blueprint("auth", __name__)


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)

    return session["csrf_token"]


def check_csrf():
    token = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")

    if not expected or not secrets.compare_digest(token, expected):
        abort(400)


@auth.route("/register", methods=["GET", "POST"])
def register():

    error = None

    if request.method == "POST":

        check_csrf()

        username = request.form.get("username", "").strip()
        nickname = request.form.get("nickname", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")

        if not re.fullmatch(r"[A-Za-z0-9_]{4,20}", username):
            error = "帳號須為4至20位英文、數字或底線"

        elif not 1 <= len(nickname) <= 20:
            error = "暱稱須為1至20個字元"

        elif not 8 <= len(password) <= 128:
            error = "密碼須為8至128個字元"

        elif password != confirm:
            error = "兩次輸入的密碼不一致"

        else:

            try:

                with closing(get_db()) as conn:

                    conn.execute("""
                        INSERT INTO users
                        (username, nickname, password_hash)
                        VALUES (?, ?, ?)
                    """, (
                        username,
                        nickname,
                        generate_password_hash(password)
                    ))

                    conn.commit()

                refresh = current_app.extensions.get(
                    "refresh_members"
                )

                if refresh:
                    refresh()

                return redirect(
                    url_for("auth.login", registered=1)
                )

            except sqlite3.IntegrityError:
                error = "帳號或暱稱已被使用"

    return render_template(
        "register.html",
        error=error,
        csrf_token=csrf_token()
    )


@auth.route("/login", methods=["GET", "POST"])
def login():

    error = None

    if request.method == "POST":

        check_csrf()

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        with closing(get_db()) as conn:

            user = conn.execute("""
                SELECT * FROM users
                WHERE username = ?
            """, (username,)).fetchone()

        if (
            user
            and len(password) <= 128
            and check_password_hash(
                user["password_hash"], password
            )
        ):

            token = secrets.token_urlsafe(32)
            with current_app.extensions["state_lock"]:
                current_app.extensions["active_logins"][token] = {
                    "user_id": user["id"],
                    "username": user["username"],
                    "nickname": user["nickname"]
                }
            return jsonify(token=token)

        return jsonify(error="帳號或密碼錯誤"), 401

    return render_template(
        "login.html",
        error=error,
        registered=request.args.get("registered"),
        csrf_token=csrf_token()
    )


def bearer_token():
    value = request.headers.get("Authorization", "")
    return value[7:] if value.startswith("Bearer ") else None


@auth.route("/api/session")
def session_info():
    with current_app.extensions["state_lock"]:
        user = current_app.extensions["active_logins"].get(bearer_token())
        if not user:
            return jsonify(error="登入已失效"), 401
        return jsonify(user)


@auth.route("/logout", methods=["POST"])
def logout():
    token = bearer_token()
    if not token:
        return jsonify(error="缺少登入憑證"), 401
    with current_app.extensions["state_lock"]:
        current_app.extensions["active_logins"].pop(token, None)
        sids = [sid for sid, value in current_app.extensions["chat_connections"].items()
                if value == token]
    socketio = current_app.extensions["socketio"]
    for sid in sids:
        socketio.server.disconnect(sid, namespace="/")
    return jsonify(ok=True)
