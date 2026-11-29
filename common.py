"""登入狀態、限速等共用工具。"""
import time
from collections import defaultdict, deque
from contextlib import closing
from datetime import datetime, timezone
from functools import wraps
from threading import RLock

from flask import request

from database import get_db

TOKEN_TTL = 12 * 3600
lock = RLock()       # 同一執行緒會重複取得，必須用 RLock
logins = {}          # token -> {user_id, username, nickname, expires}
connections = {}     # sid -> token
_hits = defaultdict(deque)


def session_user(token):
    user = logins.get(token)
    if user and user["expires"] < time.time():
        logins.pop(token, None)
        return None
    return user


def sid_user(sid):
    return session_user(connections.get(sid))


def recent(key, window):
    q, now = _hits[key], time.time()
    while q and q[0] <= now - window:
        q.popleft()
    return q


def allow(key, limit, window):
    q = recent(key, window)
    if len(q) >= limit:
        return False
    q.append(time.time())
    return True


def now():
    return datetime.now(timezone.utc).isoformat()


def fail(error):
    return {"ok": False, "error": error}


def ok(**data):
    return {"ok": True, **data}


def text(value, limit):
    """回傳去除空白後的字串；型別或長度不符回傳 None。"""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if 1 <= len(value) <= limit else None


def is_muted(db, user_id):
    return db.execute("SELECT 1 FROM muted WHERE user_id=?", (user_id,)).fetchone()


def event(sio, name):
    """Socket 事件：統一處理鎖、登入檢查、資料格式與資料庫連線。"""
    def decorate(func):
        @sio.on(name)
        @wraps(func)
        def handler(data=None):
            with lock, closing(get_db()) as db:
                user = sid_user(request.sid)
                if not user:
                    return fail("登入失效，請重新登入")
                if data is not None and not isinstance(data, dict):
                    return fail("資料格式錯誤")
                result = func(db, user, data or {})
                db.commit()
                return result
        return handler
    return decorate
