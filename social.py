"""私人聊天與群組。"""
import common
from common import event, fail, is_muted, ok, text


def install_social(sio):
    def allowed(db, cid, user):
        return type(cid) is int and db.execute(
            "SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?", (cid, user["user_id"])).fetchone()

    def notify(db, cid, name, payload):
        ids = {r[0] for r in db.execute("SELECT user_id FROM conversation_members WHERE conversation_id=?", (cid,))}
        for sid in list(common.connections):
            if (common.sid_user(sid) or {}).get("user_id") in ids:
                sio.emit(name, payload, to=sid)

    @event(sio, "social_list")
    def listing(db, user, data):
        uid, items = user["user_id"], []
        for row in db.execute("SELECT c.* FROM conversations c JOIN conversation_members m ON m.conversation_id=c.id "
                              "WHERE m.user_id=? ORDER BY c.id DESC", (uid,)).fetchall():
            item = dict(row)
            if item["kind"] == "private":
                other = db.execute("SELECT nickname FROM users u JOIN conversation_members m ON u.id=m.user_id "
                                   "WHERE m.conversation_id=? AND u.id<>?", (item["id"], uid)).fetchone()
                item["name"] = other[0] if other else "私人聊天"
            items.append(item)
        return ok(items=items)

    @event(sio, "social_create")
    def create(db, user, data):
        uid, kind, ids = user["user_id"], data.get("kind"), data.get("members")
        if kind not in ("private", "group") or not isinstance(ids, list) or len(ids) > 50 \
                or not all(type(i) is int for i in ids):
            return fail("成員無效")
        ids = set(ids) - {uid}
        if not ids or (kind == "private" and len(ids) != 1):
            return fail("請選擇成員")
        # 只能邀請與自己同在某個伺服器的人
        for other in ids:
            if not db.execute("SELECT 1 FROM server_members a JOIN server_members b ON a.server_id=b.server_id "
                              "WHERE a.user_id=? AND b.user_id=?", (uid, other)).fetchone():
                return fail("成員不存在或沒有共同伺服器")
        pair, name = None, text(data.get("name"), 30)
        if kind == "private":
            pair, name = ":".join(map(str, sorted(ids | {uid}))), "私人聊天"
            if old := db.execute("SELECT id FROM conversations WHERE pair=?", (pair,)).fetchone():
                return ok(id=old[0])
        elif not name:
            return fail("群組名稱須為 1 至 30 字")
        if is_muted(db, uid):
            return fail("你已被禁言")
        if not common.allow(("create", uid), 5, 60):
            return fail("建立太頻繁，請稍後再試")
        cid = db.execute("INSERT INTO conversations(kind,name,owner,pair) VALUES(?,?,?,?)", (kind, name, uid, pair)).lastrowid
        db.executemany("INSERT INTO conversation_members VALUES(?,?)", [(cid, i) for i in ids | {uid}])
        db.commit()
        notify(db, cid, "social_changed", {})
        return ok(id=cid)

    @event(sio, "social_history")
    def history(db, user, data):
        if not allowed(db, data.get("id"), user):
            return fail("沒有存取權限")
        rows = db.execute("SELECT * FROM social_messages WHERE conversation_id=? ORDER BY id DESC LIMIT 100",
                          (data["id"],)).fetchall()
        return ok(history=[dict(r) for r in reversed(rows)])

    @event(sio, "social_send")
    def send(db, user, data):
        cid, message = data.get("id"), text(data.get("message"), 1000)
        if not allowed(db, cid, user):
            return fail("沒有存取權限")
        if not message:
            return fail("訊息無效")
        if is_muted(db, user["user_id"]):
            return fail("你已被禁言")
        if not common.allow(("write", user["user_id"]), 8, 10):
            return fail("發送太快，請稍後再試")
        payload = dict(conversation_id=cid, user_id=user["user_id"], username=user["nickname"],
                       message=message, created_at=common.now())
        payload["id"] = db.execute("INSERT INTO social_messages(conversation_id,user_id,username,message,created_at) "
                                   "VALUES(:conversation_id,:user_id,:username,:message,:created_at)", payload).lastrowid
        db.commit()
        notify(db, cid, "social_message", payload)
        return ok(id=payload["id"])
