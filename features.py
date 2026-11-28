"""Persistent chat, profiles, room administration and WebRTC signaling."""
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from flask import request, jsonify
from flask_socketio import join_room, leave_room
from werkzeug.security import check_password_hash, generate_password_hash
from database import get_db


def init_features():
    with closing(get_db()) as db:
        columns = {r['name'] for r in db.execute('PRAGMA table_info(users)')}
        for name, spec in [('role', "TEXT NOT NULL DEFAULT 'member'"), ('status', "TEXT NOT NULL DEFAULT ''")]:
            if name not in columns:
                db.execute(f'ALTER TABLE users ADD COLUMN {name} {spec}')
        db.executescript('''
        CREATE TABLE IF NOT EXISTS rooms(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL);
        INSERT OR IGNORE INTO rooms(id,name) VALUES(1,'大廳');
        CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL REFERENCES rooms(id), user_id INTEGER NOT NULL REFERENCES users(id), username TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS messages_room ON messages(room_id,id);
        CREATE TABLE IF NOT EXISTS muted(user_id INTEGER PRIMARY KEY REFERENCES users(id));
        ''')
        db.commit()


def install(app, sio):
    lock = app.extensions['state_lock']
    tokens = app.extensions['active_logins']
    connections = app.extensions['chat_connections']
    rooms, voices = {}, {}
    def user_for(sid):
        return tokens.get(connections.get(sid))
    def room_key(r): return f'text:{r}'
    def voice_key(r): return f'voice:{r}'
    def fail(msg): return {'ok': False, 'error': msg}
    def ok(**kw): return {'ok': True, **kw}
    def admin(u, db):
        return u and db.execute('SELECT role FROM users WHERE id=?',(u['user_id'],)).fetchone()['role']=='admin'
    def room_list():
        with closing(get_db()) as db:
            return [dict(r) for r in db.execute('SELECT * FROM rooms ORDER BY id')]
    def history(r):
        with closing(get_db()) as db:
            return [dict(x) for x in reversed(db.execute('SELECT * FROM messages WHERE room_id=? ORDER BY id DESC LIMIT 50',(r,)).fetchall())]
    def leave_voice(sid):
        r = voices.pop(sid,None)
        if r is not None:
            leave_room(voice_key(r),sid=sid,namespace='/')
            sio.emit('voice_left',{'sid':sid},to=voice_key(r))
    def cleanup(sid):
        with lock:
            leave_voice(sid)
            rooms.pop(sid,None)
    app.extensions['feature_cleanup']=cleanup
    def enter(sid,r):
        previous=rooms.get(sid)
        if previous is not None and previous!=r:
            leave_room(room_key(previous),sid=sid,namespace='/')
            leave_voice(sid)
        rooms[sid]=r
        join_room(room_key(r),sid=sid,namespace='/')
        return ok(room_id=r,history=history(r))
    @sio.on('room_join')
    def room_join(data):
        with lock:
            u=user_for(request.sid)
            r=data.get('room_id') if isinstance(data,dict) else None
            if not u or type(r) is not int or not any(x['id']==r for x in room_list()): return fail('頻道不存在或登入失效')
            return enter(request.sid,r)
    @sio.on('room_list')
    def list_rooms():
        with lock:
            if not user_for(request.sid): return fail('登入失效')
            return ok(rooms=room_list())
    @sio.on('chat_message')
    def chat(data):
        with lock:
            u=user_for(request.sid)
            msg=data.get('message') if isinstance(data,dict) else None
            if not u or not isinstance(msg,str) or not 1<=len(msg.strip())<=1000: return fail('訊息無效或登入失效')
            r=rooms.get(request.sid)
            # Legacy clients default to lobby; modern clients explicitly join.
            if r is None:
                r=1; enter(request.sid,r)
            if data.get('room_id',r)!=r: return fail('頻道已切換')
            with closing(get_db()) as db:
                if db.execute('SELECT 1 FROM muted WHERE user_id=?',(u['user_id'],)).fetchone(): return fail('你已被禁言')
                stamp=datetime.now(timezone.utc).isoformat()
                cur=db.execute('INSERT INTO messages(room_id,user_id,username,message,created_at) VALUES(?,?,?,?,?)',(r,u['user_id'],u['nickname'],msg.strip(),stamp))
                db.commit(); payload=dict(id=cur.lastrowid,room_id=r,user_id=u['user_id'],username=u['nickname'],message=msg.strip(),created_at=stamp)
            sio.emit('chat_message',payload,to=room_key(r))
            return ok(id=payload['id'])
    @app.route('/api/profile',methods=['GET','POST'])
    def profile():
        token=request.headers.get('Authorization','').removeprefix('Bearer ')
        with lock, closing(get_db()) as db:
            u=tokens.get(token)
            if not u: return jsonify(fail('登入失效')),401
            row=db.execute('SELECT * FROM users WHERE id=?',(u['user_id'],)).fetchone()
            if request.method=='GET': return jsonify(ok(nickname=row['nickname'],status=row['status'],role=row['role']))
            d=request.get_json(silent=True) or {}
            if not isinstance(d,dict): return jsonify(fail('資料格式錯誤')),400
            n=d.get('nickname'); s=d.get('status'); pw=d.get('password','')
            if not all(isinstance(x,str) for x in (n,s,pw)) or not 1<=len(n.strip())<=20 or len(s)>80: return jsonify(fail('資料格式錯誤')),400
            if pw and (not 8<=len(pw)<=128 or not isinstance(d.get('current_password'),str) or not check_password_hash(row['password_hash'],d['current_password'])): return jsonify(fail('原密碼錯誤或新密碼長度不符')),400
            try:
                db.execute('UPDATE users SET nickname=?,status=?,password_hash=? WHERE id=?',(n.strip(),s,generate_password_hash(pw) if pw else row['password_hash'],u['user_id'])); db.commit()
            except sqlite3.IntegrityError: return jsonify(fail('暱稱已使用')),409
            for info in tokens.values():
                if info['user_id']==u['user_id']: info['nickname']=n.strip()
            app.extensions['refresh_members']()
            return jsonify(ok())
    @sio.on('admin_action')
    def manage(d):
        if not isinstance(d,dict): return fail('資料錯誤')
        with lock, closing(get_db()) as db:
            if not admin(user_for(request.sid),db): return fail('需要管理員權限')
            action=d.get('action'); target=d.get('id')
            if action=='create_room':
                name=d.get('name')
                if not isinstance(name,str) or not 1<=len(name.strip())<=30: return fail('頻道名稱無效')
                try: db.execute('INSERT INTO rooms(name) VALUES(?)',(name.strip(),)); db.commit()
                except sqlite3.IntegrityError: return fail('頻道已存在')
            elif action=='delete_room' and type(target) is int and target!=1:
                db.execute('DELETE FROM messages WHERE room_id=?',(target,)); db.execute('DELETE FROM rooms WHERE id=?',(target,)); db.commit()
                for sid,r in list(rooms.items()):
                    if r==target:
                        result=enter(sid,1); sio.emit('room_reset',result,to=sid)
            elif action in ('mute','unmute','kick') and type(target) is int:
                row=db.execute('SELECT role FROM users WHERE id=?',(target,)).fetchone()
                if not row or row['role']=='admin': return fail('無法操作此帳號')
                if action=='mute': db.execute('INSERT OR IGNORE INTO muted VALUES(?)',(target,)); db.commit()
                if action=='unmute': db.execute('DELETE FROM muted WHERE user_id=?',(target,)); db.commit()
                if action=='kick':
                    for t,u in list(tokens.items()):
                        if u['user_id']==target: tokens.pop(t)
                    for sid,t in list(connections.items()):
                        if t not in tokens: sio.server.disconnect(sid,namespace='/')
            elif action=='delete_message' and type(target) is int:
                row=db.execute('SELECT room_id FROM messages WHERE id=?',(target,)).fetchone()
                if row:
                    db.execute('DELETE FROM messages WHERE id=?',(target,)); db.commit(); sio.emit('message_deleted',{'id':target},to=room_key(row['room_id']))
            else: return fail('操作無效')
            sio.emit('rooms_changed',{'rooms':room_list()}); return ok()
    @sio.on('voice_join')
    def voice_join():
        with lock:
            sid=request.sid; r=rooms.get(sid)
            if not user_for(sid) or r is None: return fail('請先加入頻道')
            if sum(x==r for x in voices.values())>=6 and sid not in voices: return fail('語音頻道最多六人')
            leave_voice(sid)
            peers=[{'sid':p,'nickname':user_for(p)['nickname']} for p,x in voices.items() if x==r and user_for(p)]
            voices[sid]=r; join_room(voice_key(r)); return ok(peers=peers)
    @sio.on('voice_leave')
    def voice_leave():
        with lock: leave_voice(request.sid); return ok()
    @sio.on('voice_signal')
    def signal(d):
        with lock:
            sid=request.sid
            if not isinstance(d,dict) or not user_for(sid): return fail('無效訊號')
            target=d.get('target'); r=voices.get(sid)
            if not isinstance(target,str) or r is None or voices.get(target)!=r or not user_for(target) or target==sid: return fail('無效語音對象')
            payload=d.get('signal')
            if not isinstance(payload,dict) or len(str(payload))>60000: return fail('無效訊號')
            sio.emit('voice_signal',{'sid':sid,'signal':payload,'nickname':user_for(sid)['nickname']},to=target); return ok()
    app.extensions['feature_enter']=enter
