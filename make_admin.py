import sys
from contextlib import closing

from database import get_db, init_db

if len(sys.argv) != 2:
    raise SystemExit("Usage: python make_admin.py USERNAME")
init_db()
with closing(get_db()) as db:
    result = db.execute("UPDATE users SET role='admin' WHERE username=?", (sys.argv[1],))
    db.commit()
    print("已設為系統管理員" if result.rowcount else "找不到帳號")
