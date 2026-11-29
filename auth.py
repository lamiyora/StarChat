import re
import secrets
import sqlite3
import time
from contextlib import closing

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import common
from database import get_db

auth = Blueprint("auth", __name__)


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def check_csrf():
    expected = session.get("csrf_token", "")
    if not expected or not secrets.compare_digest(request.form.get("csrf_token", "").encode(), expected.encode()):
        abort(400)


def bearer_token():
    value = request.headers.get("Authorization", "")
    return value[7:] if value.startswith("Bearer ") else None


def drop_tokens(tokens):
    """撤銷登入並中斷相關連線。"""
    with common.lock:
        for token in tokens:
            common.logins.pop(token, None)
        sids = [s for s, t in common.connections.items() if t in tokens]
    for sid in sids:
        current_app.extensions["socketio"].server.disconnect(sid, namespace="/")


@auth.route("/register", methods=["GET", "POST"])
def register():
    error = None
    if request.method == "POST":
        check_csrf()
        username = request.form.get("username", "").strip()
        nickname = request.form.get("nickname", "").strip()
        password = request.form.get("password", "")
        if not re.fullmatch(r"[A-Za-z0-9_]{4,20}", username):
            error = "帳號須為4至20位英文、數字或底線"
        elif not 1 <= len(nickname) <= 20:
            error = "暱稱須為1至20個字元"
        elif not 8 <= len(password) <= 128:
            error = "密碼須為8至128個字元"
        elif password != request.form.get("confirm_password", ""):
            error = "兩次輸入的密碼不一致"
        elif not common.allow(("register", request.remote_addr), 10, 600):
            error = "註冊次數過多，請稍後再試"
        else:
            try:
                with closing(get_db()) as db:
                    uid = db.execute("INSERT INTO users(username,nickname,password_hash) VALUES(?,?,?)",
                                     (username, nickname, generate_password_hash(password))).lastrowid
                    db.execute("INSERT INTO server_members VALUES(1,?)", (uid,))
                    db.commit()
                current_app.extensions["broadcast_refresh"]()
                return redirect(url_for("auth.login", registered=1))
            except sqlite3.IntegrityError:
                error = "帳號或暱稱已被使用"
    return render_template("register.html", error=error, csrf_token=csrf_token())


@auth.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", registered=request.args.get("registered"), csrf_token=csrf_token())
    check_csrf()
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    key = ("login", request.remote_addr, username.lower())
    with common.lock:
        if len(common.recent(key, 300)) >= 5:
            return jsonify(error="登入失敗次數過多，請 5 分鐘後再試"), 429
    with closing(get_db()) as db:
        user = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not (user and len(password) <= 128 and check_password_hash(user["password_hash"], password)):
        with common.lock:
            common.allow(key, 5, 300)
        return jsonify(error="帳號或密碼錯誤"), 401
    token = secrets.token_urlsafe(32)
    with common.lock:
        common.logins[token] = dict(user_id=user["id"], username=user["username"],
                                    nickname=user["nickname"], expires=time.time() + common.TOKEN_TTL)
    return jsonify(token=token)


@auth.route("/api/session")
def session_info():
    with common.lock:
        user = common.session_user(bearer_token())
        return jsonify(user) if user else (jsonify(error="登入已失效"), 401)


@auth.route("/logout", methods=["POST"])
def logout():
    token = bearer_token()
    if not token:
        return jsonify(error="缺少登入憑證"), 401
    drop_tokens({token})
    return jsonify(ok=True)


@auth.route("/api/profile", methods=["GET", "POST"])
def profile():
    token = bearer_token()
    with common.lock:
        user = common.session_user(token)
    if not user:
        return jsonify(common.fail("登入失效")), 401
    with closing(get_db()) as db:
        row = db.execute("SELECT * FROM users WHERE id=?", (user["user_id"],)).fetchone()
        if request.method == "GET":
            return jsonify(common.ok(nickname=row["nickname"], status=row["status"], role=row["role"]))
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(common.fail("資料格式錯誤")), 400
        nickname = common.text(data.get("nickname"), 20)
        status, password = data.get("status"), data.get("password", "")
        if not nickname or not isinstance(status, str) or len(status) > 80 or not isinstance(password, str):
            return jsonify(common.fail("資料格式錯誤")), 400
        current = data.get("current_password")
        if password and not (8 <= len(password) <= 128 and isinstance(current, str)
                             and check_password_hash(row["password_hash"], current)):
            return jsonify(common.fail("原密碼錯誤或新密碼長度不符")), 400
        try:
            db.execute("UPDATE users SET nickname=?,status=?,password_hash=? WHERE id=?",
                       (nickname, status.strip(), generate_password_hash(password) if password else row["password_hash"], row["id"]))
            db.commit()
        except sqlite3.IntegrityError:
            return jsonify(common.fail("暱稱已使用")), 409
    with common.lock:
        mine = {t for t, u in common.logins.items() if u["user_id"] == user["user_id"]}
        for t in mine:
            common.logins[t]["nickname"] = nickname
    if password:
        drop_tokens(mine - {token})  # 改密碼後，其他裝置一律登出
    current_app.extensions["broadcast_refresh"]()
    return jsonify(common.ok())
