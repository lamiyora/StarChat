"""伺服器、頻道、文字訊息、論壇、語音訊號。"""
import secrets
import sqlite3

from flask import request
from flask_socketio import join_room, leave_room

import common
from common import event, fail, is_muted, ok, text
from database import LAYOUTS, add_rooms

KINDS = ("text", "voice", "forum")


def install(app, sio):
    viewing, voices = {}, {}  # sid -> 目前的文字頻道 / 語音室 id

    def emit_users(user_ids, name, payload):
        for sid in list(common.connections):
            user = common.sid_user(sid)
            if user and user["user_id"] in user_ids:
                sio.emit(name, payload, to=sid)

    def refresh():
        """成員、頻道或上線狀態變動；各用戶端自行重新讀取有權限的內容。"""
        sio.emit("refresh", {})
    app.extensions["broadcast_refresh"] = refresh

    def global_admin(db, user):
        row = db.execute("SELECT role FROM users WHERE id=?", (user["user_id"],)).fetchone()
        return bool(row and row["role"] == "admin")

    def membership(db, server_id, user):
        if type(server_id) is not int:
            return None
        return db.execute("SELECT s.* FROM servers s JOIN server_members m ON m.server_id=s.id "
                          "WHERE s.id=? AND m.user_id=?", (server_id, user["user_id"])).fetchone()

    def can_manage(db, server, user):
        return server["owner_id"] == user["user_id"] or global_admin(db, user)

    def room_for(db, room_id, user, kind):
        """使用者有權限且類型正確時回傳 (頻道, 伺服器)。"""
        if type(room_id) is not int:
            return None, None
        room = db.execute("SELECT * FROM rooms WHERE id=? AND kind=?", (room_id, kind)).fetchone()
        server = room and membership(db, room["server_id"], user)
        return (room, server) if server else (None, None)

    def leave_voice(sid):
        room_id = voices.pop(sid, None)
        if room_id is not None:
            leave_room(f"voice:{room_id}", sid=sid, namespace="/")
            sio.emit("voice_left", {"sid": sid}, to=f"voice:{room_id}")

    def leave_text(sid):
        room_id = viewing.pop(sid, None)
        if room_id is not None:
            leave_room(f"text:{room_id}", sid=sid, namespace="/")

    def revoke_access(db):
        """頻道刪除或成員移除後，讓失去權限的連線立刻退出。"""
        for table, leave in ((viewing, leave_text), (voices, leave_voice)):
            for sid, room_id in list(table.items()):
                user = common.sid_user(sid)
                allowed = user and db.execute(
                    "SELECT 1 FROM rooms r JOIN server_members m ON m.server_id=r.server_id "
                    "WHERE r.id=? AND m.user_id=?", (room_id, user["user_id"])).fetchone()
                if not allowed:
                    leave(sid)
                    if table is voices:
                        sio.emit("voice_kicked", {}, to=sid)

    def changed(db):
        db.commit()
        revoke_access(db)
        refresh()
        return ok()

    def write_check(db, user):
        if is_muted(db, user["user_id"]):
            return "你已被禁言"
        if not common.allow(("write", user["user_id"]), 8, 10):
            return "發送太快，請稍後再試"

    @sio.on("connect")
    def connect(auth_data=None):
        token = auth_data.get("token") if isinstance(auth_data, dict) else None
        with common.lock:
            if not isinstance(token, str) or not common.session_user(token):
                return False
            common.connections[request.sid] = token
        refresh()

    @sio.on("disconnect")
    def disconnect(reason=None):
        with common.lock:
            leave_voice(request.sid)
            leave_text(request.sid)
            common.connections.pop(request.sid, None)
        refresh()

    # ---------- 伺服器 ----------
    @event(sio, "server_list")
    def server_list(db, user, data):
        uid = user["user_id"]
        mine = db.execute("SELECT s.id,s.name FROM servers s JOIN server_members m ON m.server_id=s.id "
                          "WHERE m.user_id=? ORDER BY s.id", (uid,))
        public = db.execute("SELECT id,name FROM servers WHERE is_public=1 "
                            "AND id NOT IN (SELECT server_id FROM server_members WHERE user_id=?) "
                            "AND id NOT IN (SELECT server_id FROM server_bans WHERE user_id=?)", (uid, uid))
        return ok(servers=[dict(r) for r in mine], public=[dict(r) for r in public])

    @event(sio, "server_info")
    def server_info(db, user, data):
        server = membership(db, data.get("id"), user)
        if not server:
            return fail("你不是此伺服器成員")
        manage = can_manage(db, server, user)
        online = {u["user_id"] for u in map(common.sid_user, list(common.connections)) if u}
        members = [dict(r, online=r["id"] in online, owner=r["id"] == server["owner_id"]) for r in map(dict, db.execute(
            "SELECT u.id,u.nickname,u.role,u.status,EXISTS(SELECT 1 FROM muted WHERE user_id=u.id) muted "
            "FROM users u JOIN server_members m ON m.user_id=u.id WHERE m.server_id=? ORDER BY u.nickname", (server["id"],)))]
        rooms = [dict(r) for r in db.execute("SELECT * FROM rooms WHERE server_id=? ORDER BY id", (server["id"],))]
        for room in rooms:
            if room["kind"] == "voice":
                room["people"] = [common.sid_user(s)["nickname"] for s, r in voices.items()
                                  if r == room["id"] and common.sid_user(s)]
        return ok(server=dict(id=server["id"], name=server["name"], manage=manage,
                              owner=server["owner_id"] == user["user_id"], admin=global_admin(db, user),
                              invite=server["invite"] if manage else None), rooms=rooms, members=members)

    @event(sio, "server_create")
    def server_create(db, user, data):
        name, layout = text(data.get("name"), 30), data.get("layout")
        if not name or not isinstance(layout, str) or layout not in LAYOUTS:
            return fail("名稱須為 1 至 30 字，並選擇範本")
        if db.execute("SELECT COUNT(*) FROM servers WHERE owner_id=?", (user["user_id"],)).fetchone()[0] >= 5:
            return fail("每人最多建立 5 個伺服器")
        server_id = db.execute("INSERT INTO servers(name,owner_id,invite) VALUES(?,?,?)",
                               (name, user["user_id"], secrets.token_urlsafe(12))).lastrowid
        db.execute("INSERT INTO server_members VALUES(?,?)", (server_id, user["user_id"]))
        add_rooms(db, server_id, layout)
        changed(db)
        return ok(id=server_id)

    @event(sio, "server_join")
    def server_join(db, user, data):
        if not common.allow(("join", user["user_id"]), 10, 60):
            return fail("嘗試次數過多")
        if isinstance(data.get("code"), str):
            server = db.execute("SELECT id FROM servers WHERE invite=?", (data["code"].strip(),)).fetchone()
        else:
            server = type(data.get("id")) is int and db.execute(
                "SELECT id FROM servers WHERE id=? AND is_public=1", (data["id"],)).fetchone()
        if not server:
            return fail("找不到伺服器或邀請碼錯誤")
        key = (server["id"], user["user_id"])
        if db.execute("SELECT 1 FROM server_bans WHERE server_id=? AND user_id=?", key).fetchone():
            return fail("你已被此伺服器封鎖")
        db.execute("INSERT OR IGNORE INTO server_members VALUES(?,?)", key)
        changed(db)
        return ok(id=server["id"])

    @event(sio, "server_leave")
    def server_leave(db, user, data):
        server = membership(db, data.get("id"), user)
        if not server or server["id"] == 1 or server["owner_id"] == user["user_id"]:
            return fail("大廳與自己擁有的伺服器無法退出")
        db.execute("DELETE FROM server_members WHERE server_id=? AND user_id=?", (server["id"], user["user_id"]))
        return changed(db)

    @event(sio, "member_remove")
    def member_remove(db, user, data):
        server, target = membership(db, data.get("server_id"), user), data.get("user_id")
        if not server or not can_manage(db, server, user):
            return fail("沒有管理權限")
        row = type(target) is int and db.execute("SELECT role FROM users WHERE id=?", (target,)).fetchone()
        if not row or row["role"] == "admin" or target in (user["user_id"], server["owner_id"]):
            return fail("無法移除此成員")
        if not db.execute("DELETE FROM server_members WHERE server_id=? AND user_id=?", (server["id"], target)).rowcount:
            return fail("此人不在伺服器中")
        # 移出即封鎖，避免立刻重新加入
        db.execute("INSERT OR IGNORE INTO server_bans VALUES(?,?)", (server["id"], target))
        return changed(db)

    @event(sio, "member_mute")
    def member_mute(db, user, data):
        target = data.get("user_id")
        if not global_admin(db, user):
            return fail("需要系統管理員權限")
        row = type(target) is int and db.execute("SELECT role FROM users WHERE id=?", (target,)).fetchone()
        if not row or row["role"] == "admin":
            return fail("無法操作此帳號")
        if data.get("muted") is True:
            db.execute("INSERT OR IGNORE INTO muted VALUES(?)", (target,))
            for sid in list(voices):
                if (common.sid_user(sid) or {}).get("user_id") == target:
                    leave_voice(sid)
                    sio.emit("voice_kicked", {}, to=sid)
        else:
            db.execute("DELETE FROM muted WHERE user_id=?", (target,))
        return changed(db)

    # ---------- 頻道 ----------
    @event(sio, "room_create")
    def room_create(db, user, data):
        server, name, kind = membership(db, data.get("server_id"), user), text(data.get("name"), 30), data.get("kind")
        if not server or not can_manage(db, server, user):
            return fail("沒有管理權限")
        if not name or kind not in KINDS:
            return fail("頻道名稱無效")
        try:
            db.execute("INSERT INTO rooms(server_id,name,kind) VALUES(?,?,?)", (server["id"], name, kind))
        except sqlite3.IntegrityError:
            return fail("頻道已存在")
        return changed(db)

    @event(sio, "room_delete")
    def room_delete(db, user, data):
        room_id = data.get("id")
        room = type(room_id) is int and db.execute("SELECT * FROM rooms WHERE id=?", (room_id,)).fetchone()
        server = room and membership(db, room["server_id"], user)
        if not server or not can_manage(db, server, user):
            return fail("頻道不存在或沒有權限")
        if room["kind"] == "text" and db.execute(
                "SELECT COUNT(*) FROM rooms WHERE server_id=? AND kind='text'", (server["id"],)).fetchone()[0] <= 1:
            return fail("至少要保留一個文字頻道")
        db.execute("DELETE FROM replies WHERE post_id IN (SELECT id FROM posts WHERE room_id=?)", (room_id,))
        for table in ("posts", "messages"):
            db.execute(f"DELETE FROM {table} WHERE room_id=?", (room_id,))
        db.execute("DELETE FROM rooms WHERE id=?", (room_id,))
        return changed(db)

    # ---------- 文字訊息 ----------
    @event(sio, "room_join")
    def room_join(db, user, data):
        room, _ = room_for(db, data.get("id"), user, "text")
        if not room:
            return fail("頻道不存在或沒有權限")
        leave_text(request.sid)
        viewing[request.sid] = room["id"]
        join_room(f"text:{room['id']}")
        rows = db.execute("SELECT * FROM messages WHERE room_id=? ORDER BY id DESC LIMIT 50", (room["id"],)).fetchall()
        return ok(history=[dict(r) for r in reversed(rows)])

    @event(sio, "chat_message")
    def chat_message(db, user, data):
        room, _ = room_for(db, data.get("room_id"), user, "text")
        message = text(data.get("message"), 1000)
        if not room or viewing.get(request.sid) != room["id"] or not message:
            return fail("訊息無效或頻道已切換")
        if error := write_check(db, user):
            return fail(error)
        payload = dict(room_id=room["id"], user_id=user["user_id"], username=user["nickname"],
                       message=message, created_at=common.now())
        payload["id"] = db.execute("INSERT INTO messages(room_id,user_id,username,message,created_at) "
                                   "VALUES(:room_id,:user_id,:username,:message,:created_at)", payload).lastrowid
        db.commit()
        sio.emit("chat_message", payload, to=f"text:{room['id']}")
        return ok(id=payload["id"])

    @event(sio, "message_delete")
    def message_delete(db, user, data):
        row = type(data.get("id")) is int and db.execute("SELECT * FROM messages WHERE id=?", (data["id"],)).fetchone()
        room, server = room_for(db, row["room_id"], user, "text") if row else (None, None)
        if not room or not (row["user_id"] == user["user_id"] or can_manage(db, server, user)):
            return fail("無法刪除此訊息")
        db.execute("DELETE FROM messages WHERE id=?", (row["id"],))
        db.commit()
        sio.emit("message_deleted", {"id": row["id"]}, to=f"text:{room['id']}")
        return ok()

    # ---------- 論壇 ----------
    def post_for(db, post_id, user):
        post = type(post_id) is int and db.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
        room, server = room_for(db, post["room_id"], user, "forum") if post else (None, None)
        return (post, server) if room else (None, None)

    def forum_changed(db, server_id, room_id):
        db.commit()
        ids = {r[0] for r in db.execute("SELECT user_id FROM server_members WHERE server_id=?", (server_id,))}
        emit_users(ids, "forum_changed", {"room_id": room_id})

    @event(sio, "post_list")
    def post_list(db, user, data):
        room, _ = room_for(db, data.get("room_id"), user, "forum")
        if not room:
            return fail("沒有存取權限")
        rows = db.execute("SELECT p.*,(SELECT COUNT(*) FROM replies WHERE post_id=p.id) reply_count "
                          "FROM posts p WHERE room_id=? ORDER BY id DESC LIMIT 100", (room["id"],))
        return ok(posts=[dict(r) for r in rows])

    @event(sio, "post_create")
    def post_create(db, user, data):
        room, server = room_for(db, data.get("room_id"), user, "forum")
        title, body = text(data.get("title"), 80), text(data.get("body"), 5000)
        if not room or not title or not body:
            return fail("請填寫標題（80 字內）與內容（5000 字內）")
        if error := write_check(db, user):
            return fail(error)
        post_id = db.execute("INSERT INTO posts(room_id,user_id,username,title,body,created_at) VALUES(?,?,?,?,?,?)",
                             (room["id"], user["user_id"], user["nickname"], title, body, common.now())).lastrowid
        forum_changed(db, server["id"], room["id"])
        return ok(id=post_id)

    @event(sio, "post_open")
    def post_open(db, user, data):
        post, server = post_for(db, data.get("id"), user)
        if not post:
            return fail("文章不存在")
        rows = db.execute("SELECT * FROM replies WHERE post_id=? ORDER BY id", (post["id"],))
        return ok(post=dict(post), replies=[dict(r) for r in rows],
                  can_delete=post["user_id"] == user["user_id"] or can_manage(db, server, user))

    @event(sio, "reply_create")
    def reply_create(db, user, data):
        post, server = post_for(db, data.get("post_id"), user)
        body = text(data.get("body"), 2000)
        if not post or not body:
            return fail("回覆須為 1 至 2000 字")
        if error := write_check(db, user):
            return fail(error)
        db.execute("INSERT INTO replies(post_id,user_id,username,body,created_at) VALUES(?,?,?,?,?)",
                   (post["id"], user["user_id"], user["nickname"], body, common.now()))
        forum_changed(db, server["id"], post["room_id"])
        return ok()

    @event(sio, "post_delete")
    def post_delete(db, user, data):
        post, server = post_for(db, data.get("id"), user)
        if not post or not (post["user_id"] == user["user_id"] or can_manage(db, server, user)):
            return fail("無法刪除此文章")
        db.execute("DELETE FROM replies WHERE post_id=?", (post["id"],))
        db.execute("DELETE FROM posts WHERE id=?", (post["id"],))
        forum_changed(db, server["id"], post["room_id"])
        return ok()

    # ---------- 語音（WebRTC 訊號轉送） ----------
    @event(sio, "voice_join")
    def voice_join(db, user, data):
        sid = request.sid
        room, _ = room_for(db, data.get("id"), user, "voice")
        if not room:
            return fail("語音室不存在或沒有權限")
        if is_muted(db, user["user_id"]):
            return fail("你已被禁言")
        peers = [{"sid": s} for s, r in voices.items() if r == room["id"] and s != sid and common.sid_user(s)]
        if len(peers) >= 6:
            return fail("語音室最多六人")
        leave_voice(sid)
        voices[sid] = room["id"]
        join_room(f"voice:{room['id']}")
        refresh()
        return ok(peers=peers)

    @event(sio, "voice_leave")
    def voice_leave(db, user, data):
        leave_voice(request.sid)
        refresh()
        return ok()

    @event(sio, "voice_signal")
    def voice_signal(db, user, data):
        sid, target, signal = request.sid, data.get("target"), data.get("signal")
        if (not isinstance(target, str) or target == sid or sid not in voices
                or voices.get(target) != voices[sid] or not common.sid_user(target)):
            return fail("無效語音對象")
        if not isinstance(signal, dict) or len(str(signal)) > 60000:
            return fail("無效訊號")
        sio.emit("voice_signal", {"sid": sid, "signal": signal}, to=target)
        return ok()
