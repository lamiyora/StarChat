"""Private conversations and invite-only groups, isolated from public rooms."""
from contextlib import closing
from datetime import datetime, timezone
from flask import request, jsonify
from database import get_db

def install_social(app, sio):
    lock=app.extensions['state_lock']; tokens=app.extensions['active_logins']; connections=app.extensions['chat_connections']
    with closing(get_db()) as db:
        db.executescript('''CREATE TABLE IF NOT EXISTS conversations(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL,name TEXT NOT NULL,owner INTEGER NOT NULL, pair TEXT UNIQUE);
        CREATE TABLE IF NOT EXISTS conversation_members(conversation_id INTEGER NOT NULL,user_id INTEGER NOT NULL,PRIMARY KEY(conversation_id,user_id));
        CREATE TABLE IF NOT EXISTS social_messages(id INTEGER PRIMARY KEY AUTOINCREMENT,conversation_id INTEGER NOT NULL,user_id INTEGER NOT NULL,username TEXT NOT NULL,message TEXT NOT NULL,created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS social_history ON social_messages(conversation_id,id);'''); db.commit()
    def user(): return tokens.get(connections.get(request.sid))
    def fail(s): return dict(ok=False,error=s)
    def allowed(db,c,u): return db.execute('SELECT 1 FROM conversation_members WHERE conversation_id=? AND user_id=?',(c,u)).fetchone()
    def notify(db,c,event,payload):
        ids={r[0] for r in db.execute('SELECT user_id FROM conversation_members WHERE conversation_id=?',(c,))}
        for sid,t in list(connections.items()):
            if tokens.get(t,{}).get('user_id') in ids: sio.emit(event,payload,to=sid)
    @sio.on('social_list')
    def listing():
        with lock,closing(get_db()) as db:
            u=user()
            if not u:return fail('登入失效')
            uid=u['user_id']; result=[]
            for row in db.execute('SELECT c.* FROM conversations c JOIN conversation_members m ON m.conversation_id=c.id WHERE m.user_id=? ORDER BY c.id DESC',(uid,)):
                d=dict(row)
                if d['kind']=='private':
                    other=db.execute('SELECT nickname FROM users JOIN conversation_members m ON users.id=m.user_id WHERE m.conversation_id=? AND users.id<>?',(d['id'],uid)).fetchone(); d['name']=other[0] if other else '私人聊天'
                result.append(d)
            return dict(ok=True,items=result)
    @sio.on('social_create')
    def create(d):
        with lock,closing(get_db()) as db:
            u=user()
            if not u or not isinstance(d,dict):return fail('資料錯誤')
            uid=u['user_id']; kind=d.get('kind'); ids=d.get('members'); name=d.get('name','')
            if kind not in ('private','group') or not isinstance(ids,list) or not all(type(i) is int for i in ids) or len(ids)>50:return fail('成員無效')
            ids=set(ids)-{uid}
            if not ids or (kind=='private' and len(ids)!=1):return fail('請選擇成員')
            if any(not db.execute('SELECT 1 FROM users WHERE id=?',(i,)).fetchone() for i in ids):return fail('成員不存在')
            pair=None
            if kind=='private':
                pair=':'.join(map(str,sorted(ids|{uid}))); name='私人聊天'; old=db.execute('SELECT id FROM conversations WHERE pair=?',(pair,)).fetchone()
                if old:return dict(ok=True,id=old[0])
            elif not isinstance(name,str) or not 1<=len(name.strip())<=30:return fail('群組名稱須為1至30字')
            c=db.execute('INSERT INTO conversations(kind,name,owner,pair) VALUES(?,?,?,?)',(kind,name.strip(),uid,pair)).lastrowid
            db.executemany('INSERT INTO conversation_members VALUES(?,?)',[(c,i) for i in ids|{uid}]); db.commit(); notify(db,c,'social_changed',{}); return dict(ok=True,id=c)
    @sio.on('social_history')
    def history(d):
        with lock,closing(get_db()) as db:
            u=user(); c=d.get('id') if isinstance(d,dict) else None
            if not u or type(c) is not int or not allowed(db,c,u['user_id']):return fail('沒有存取權限')
            rows=db.execute('SELECT * FROM social_messages WHERE conversation_id=? ORDER BY id DESC LIMIT 100',(c,)).fetchall()
            return dict(ok=True,history=[dict(r) for r in reversed(rows)])
    @sio.on('social_send')
    def send(d):
        with lock,closing(get_db()) as db:
            u=user(); c=d.get('id') if isinstance(d,dict) else None; msg=d.get('message') if isinstance(d,dict) else None
            if not u or type(c) is not int or not allowed(db,c,u['user_id']):return fail('沒有存取權限')
            if not isinstance(msg,str) or not 1<=len(msg.strip())<=1000:return fail('訊息無效')
            if db.execute('SELECT 1 FROM muted WHERE user_id=?',(u['user_id'],)).fetchone():return fail('你已被禁言')
            stamp=datetime.now(timezone.utc).isoformat(); msg=msg.strip(); mid=db.execute('INSERT INTO social_messages(conversation_id,user_id,username,message,created_at) VALUES(?,?,?,?,?)',(c,u['user_id'],u['nickname'],msg,stamp)).lastrowid; db.commit()
            notify(db,c,'social_message',dict(id=mid,conversation_id=c,user_id=u['user_id'],username=u['nickname'],message=msg,created_at=stamp)); return dict(ok=True,id=mid)
