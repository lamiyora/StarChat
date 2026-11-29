"""執行：python test_ezchat.py（使用臨時資料庫，不影響正式資料）"""
import tempfile
from contextlib import closing
from pathlib import Path

import database

with tempfile.TemporaryDirectory() as tmp:
    database.DB_PATH = Path(tmp) / "test.db"
    import common
    from app import app, socketio

    web = app.test_client()
    web.get("/login")
    with web.session_transaction() as s:
        csrf = s["csrf_token"]

    def sql(query, args=()):
        with closing(database.get_db()) as db:
            rows = db.execute(query, args).fetchall()
            db.commit()
            return rows

    def register(name):
        web.post("/register", data=dict(username=name, nickname=name, password="Test123456",
                                        confirm_password="Test123456", csrf_token=csrf))
        return sql("SELECT id FROM users WHERE username=?", (name,))[0][0]

    def login(name, password="Test123456"):
        return web.post("/login", data=dict(username=name, password=password, csrf_token=csrf))

    def auth(token):
        return {"Authorization": "Bearer " + token}

    def connect(token):
        return socketio.test_client(app, flask_test_client=web, auth={"token": token})

    def call(client, event, /, **data):
        common._hits.clear() if not data.pop("keep_limit", False) else None
        return client.emit(event, data, callback=True)

    def room(client, server, kind):
        return next(r["id"] for r in call(client, "server_info", id=server)["rooms"] if r["kind"] == kind)

    ids = {n: register(n) for n in ("admin1", "alice", "bobby")}
    sql("UPDATE users SET role='admin' WHERE username='admin1'")
    assert login("testuser", "pw123").status_code == 401, "不可有預設帳號"
    from werkzeug.security import generate_password_hash
    sql("INSERT INTO users(username,nickname,password_hash) VALUES('testuser','old',?)", (generate_password_hash("pw123"),))
    database.init_db()
    assert login("testuser", "pw123").status_code == 401, "舊預設密碼應停用"

    tokens = {n: login(n).json["token"] for n in ids}
    admin, alice, bob = (connect(tokens[n]) for n in ids)
    assert not socketio.test_client(app, auth={"token": "bad"}).is_connected()

    # 伺服器彼此隔離：成員與頻道各自不同
    layouts = {i: [r[0] for r in sql("SELECT name FROM rooms WHERE server_id=? ORDER BY id", (i,))] for i in (1, 2, 3)}
    assert len({tuple(v) for v in layouts.values()}) == 3
    assert not call(bob, "server_info", id=2)["ok"]
    sid = call(alice, "server_create", name="A club", layout="dev")["id"]
    info = call(alice, "server_info", id=sid)
    assert [m["nickname"] for m in info["members"]] == ["alice"]
    code = info["server"]["invite"]
    text_room, forum, voice = (room(alice, sid, k) for k in ("text", "forum", "voice"))
    for event, args in [("room_join", {"id": text_room}), ("post_list", {"room_id": forum}), ("voice_join", {"id": voice})]:
        assert not call(bob, event, **args)["ok"], event
    assert call(bob, "server_join", code=code)["ok"]
    assert call(bob, "server_info", id=sid)["server"]["invite"] is None
    assert not call(bob, "room_create", server_id=sid, name="x", kind="text")["ok"]

    # 文字訊息：名稱由伺服器決定
    assert call(alice, "room_join", id=text_room)["ok"] and call(bob, "room_join", id=text_room)["ok"]
    bob.get_received()
    assert call(alice, "chat_message", room_id=text_room, message="hi", username="fake")["ok"]
    assert [e["args"][0]["username"] for e in bob.get_received() if e["name"] == "chat_message"] == ["alice"]

    # 論壇
    post = call(bob, "post_create", room_id=forum, title="t", body="b")["id"]
    assert call(alice, "reply_create", post_id=post, body="r")["ok"]
    assert len(call(bob, "post_open", id=post)["replies"]) == 1

    # 語音
    assert call(alice, "voice_join", id=voice)["ok"]
    assert len(call(bob, "voice_join", id=voice)["peers"]) == 1

    # 限速
    common._hits.clear()
    results = [call(alice, "chat_message", room_id=text_room, message="x", keep_limit=True)["ok"] for _ in range(12)]
    assert sum(results) == 8

    # 移出並封鎖後立刻失去權限，也收不到訊息
    bob.get_received()
    assert call(alice, "member_remove", server_id=sid, user_id=ids["bobby"])["ok"]
    assert any(e["name"] == "voice_kicked" for e in bob.get_received())
    assert call(alice, "chat_message", room_id=text_room, message="secret")["ok"]
    assert not any(e["name"] == "chat_message" for e in bob.get_received())
    assert not call(bob, "server_join", code=code)["ok"]
    assert not call(bob, "post_open", id=post)["ok"]

    # 禁言涵蓋語音、建立群組、論壇
    assert call(admin, "member_mute", user_id=ids["bobby"], muted=True)["ok"]
    assert not call(bob, "voice_join", id=room(bob, 1, "voice"))["ok"]
    assert not call(bob, "social_create", kind="group", name="g", members=[ids["alice"]])["ok"]
    assert not call(bob, "post_create", room_id=room(bob, 1, "forum"), title="t", body="b")["ok"]

    # 私訊
    chat_id = call(alice, "social_create", kind="private", members=[ids["admin1"]])["id"]
    assert call(admin, "social_send", id=chat_id, message="yo")["ok"]
    assert not call(bob, "social_history", id=chat_id)["ok"]

    assert not call(alice, "room_delete", id=99999)["ok"]
    assert call(alice, "room_delete", id=forum)["ok"]
    assert not sql("SELECT 1 FROM posts") and not sql("SELECT 1 FROM replies")

    # 改密碼會登出其他裝置
    second = login("alice").json["token"]
    assert web.post("/api/profile", headers=auth(tokens["alice"]), json=dict(
        nickname="alice", status="", password="NewPass12345", current_password="Test123456")).json["ok"]
    assert web.get("/api/session", headers=auth(second)).status_code == 401
    assert web.get("/api/session", headers=auth(tokens["alice"])).status_code == 200

    # 登出只影響自己；Token 到期失效
    assert web.post("/logout", headers=auth(tokens["alice"])).status_code == 200
    assert not alice.is_connected() and bob.is_connected()
    common.logins[tokens["bobby"]]["expires"] = 0
    assert web.get("/api/session", headers=auth(tokens["bobby"])).status_code == 401

    # 登入失敗限制
    common._hits.clear()
    assert [login("admin1", "wrong-pass").status_code for _ in range(6)] == [401] * 5 + [429]
    print("PASS: 全部測試通過")
