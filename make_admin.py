import sys
from contextlib import closing
from database import get_db, init_db
from features import init_features
if len(sys.argv)!=2: raise SystemExit('Usage: python make_admin.py USERNAME')
init_db(); init_features()
with closing(get_db()) as db:
    result=db.execute("UPDATE users SET role='admin' WHERE username=?",(sys.argv[1],)); db.commit()
    print('Administrator enabled' if result.rowcount else 'Account not found')
