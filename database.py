import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

BASE = Path(__file__).resolve().parent
DB_PATH = BASE / "ezchat.db"

# 公開伺服器：各自有不同的頻道配置。所有人自動加入第一個，其餘自行加入。
LAYOUTS = {
    "general": [("大廳", "text"), ("閒聊區", "text"), ("語音大廳", "voice"), ("公告討論", "forum")],
    "dev": [("程式討論", "text"), ("求助區", "text"), ("結對編程", "voice"), ("技術論壇", "forum"), ("作品展示", "forum")],
    "game": [("揪團區", "text"), ("開黑房 1", "voice"), ("開黑房 2", "voice"), ("攻略論壇", "forum")],
}
PUBLIC_SERVERS = [(1, "EzChat 大廳", "general"), (2, "開發者交流", "dev"), (3, "小遊戲大廳", "game")]


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def columns(db, table):
    return {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}


def add_rooms(db, server_id, layout):
    db.executemany("INSERT OR IGNORE INTO rooms(server_id,name,kind) VALUES(?,?,?)",
                   [(server_id, name, kind) for name, kind in LAYOUTS[layout]])


def init_db():
    old = DB_PATH.parent / "starchat.db"
    if not DB_PATH.exists() and old.exists():
        shutil.copy2(old, DB_PATH)  # 原檔保留作為備份
    with closing(get_db()) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT,
          username TEXT NOT NULL UNIQUE COLLATE NOCASE, nickname TEXT NOT NULL UNIQUE COLLATE NOCASE,
          password_hash TEXT NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
        """)
        for name, spec in [("role", "TEXT NOT NULL DEFAULT 'member'"), ("status", "TEXT NOT NULL DEFAULT ''")]:
            if name not in columns(db, "users"):
                db.execute(f"ALTER TABLE users ADD COLUMN {name} {spec}")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS servers(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
          owner_id INTEGER, invite TEXT UNIQUE, is_public INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS server_members(server_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
          PRIMARY KEY(server_id,user_id));
        CREATE TABLE IF NOT EXISTS server_bans(server_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
          PRIMARY KEY(server_id,user_id));
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL,
          user_id INTEGER NOT NULL, username TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS messages_room ON messages(room_id,id);
        CREATE TABLE IF NOT EXISTS muted(user_id INTEGER PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL,
          user_id INTEGER NOT NULL, username TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS replies(id INTEGER PRIMARY KEY AUTOINCREMENT, post_id INTEGER NOT NULL,
          user_id INTEGER NOT NULL, username TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS conversations(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
          name TEXT NOT NULL, owner INTEGER NOT NULL, pair TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS conversation_members(conversation_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
          PRIMARY KEY(conversation_id,user_id));
        CREATE TABLE IF NOT EXISTS social_messages(id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL,
          user_id INTEGER NOT NULL, username TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS social_history ON social_messages(conversation_id,id);
        """)
        fresh = not db.execute("SELECT 1 FROM servers").fetchone()
        if fresh:
            db.executemany("INSERT INTO servers(id,name,is_public) VALUES(?,?,1)",
                           [(i, n) for i, n, _ in PUBLIC_SERVERS])
        # 舊版 rooms 沒有 server_id：保留原 id 重建，全部歸到第一個伺服器
        room_cols = columns(db, "rooms")
        if "server_id" not in room_cols:
            db.execute("""CREATE TABLE rooms_new(id INTEGER PRIMARY KEY AUTOINCREMENT, server_id INTEGER NOT NULL,
                name TEXT NOT NULL, kind TEXT NOT NULL, UNIQUE(server_id,name))""")
            if room_cols:
                db.execute("INSERT INTO rooms_new SELECT id,1,name,'text' FROM rooms")
                db.execute("DROP TABLE rooms")
            db.execute("ALTER TABLE rooms_new RENAME TO rooms")
        if fresh:
            for server_id, _, layout in PUBLIC_SERVERS:
                add_rooms(db, server_id, layout)
        db.execute("INSERT OR IGNORE INTO server_members SELECT 1,id FROM users "
                   "WHERE id NOT IN (SELECT user_id FROM server_bans WHERE server_id=1)")
        # 舊版自動建立的測試帳號：若仍是公開的預設密碼就停用（改成隨機密碼）
        row = db.execute("SELECT id,password_hash FROM users WHERE username='testuser'").fetchone()
        if row and check_password_hash(row["password_hash"], "pw123"):
            db.execute("UPDATE users SET password_hash=? WHERE id=?",
                       (generate_password_hash(os.urandom(32).hex()), row["id"]))
        db.commit()


def secret_key():
    if os.environ.get("EZCHAT_SECRET_KEY"):
        return os.environ["EZCHAT_SECRET_KEY"]
    path = DB_PATH.parent / ".ezchat_secret"
    if not path.exists():
        path.write_text(os.urandom(32).hex())
    return path.read_text().strip()
