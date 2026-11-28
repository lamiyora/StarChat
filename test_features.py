import os,tempfile
from pathlib import Path
from contextlib import closing
from werkzeug.security import generate_password_hash
import database
with tempfile.TemporaryDirectory() as tmp:
    database.DB_PATH=Path(tmp)/'test.db'; os.environ['STARCHAT_SECRET_KEY']='test-only'
    from app import app,socketio
    with closing(database.get_db()) as db:
        for name,role in [('alpha','admin'),('bravo','member')]:
            db.execute('INSERT INTO users(username,nickname,password_hash,role) VALUES(?,?,?,?)',(name,name,generate_password_hash('Test123456'),role))
        db.commit()
    browser=app.test_client();browser.get('/login')
    with browser.session_transaction() as s: csrf=s['csrf_token']
    def login(name):
        token=browser.post('/login',data=dict(username=name,password='Test123456',csrf_token=csrf)).json['token']
        return token,socketio.test_client(app,flask_test_client=browser,auth={'token':token})
    ta,a=login('alpha');tb,b=login('bravo')
    def call(c,event,data=None): return c.emit(event,*([] if data is None else [data]),callback=True)
    assert not call(b,'admin_action',{'action':'create_room','name':'X'})['ok']
    assert call(a,'admin_action',{'action':'create_room','name':'X'})['ok']
    rid=call(a,'room_list')['rooms'][-1]['id'];assert call(a,'room_join',{'room_id':rid})['ok']
    a.get_received();b.get_received();assert call(a,'chat_message',{'message':'persist','room_id':rid})['ok']
    assert not any(e['name']=='chat_message' for e in b.get_received())
    assert call(b,'room_join',{'room_id':rid})['history'][-1]['message']=='persist'
    assert call(a,'admin_action',{'action':'mute','id':2})['ok'];assert not call(b,'chat_message',{'message':'blocked'})['ok']
    assert call(a,'admin_action',{'action':'unmute','id':2})['ok']
    assert call(a,'voice_join')['ok'];assert len(call(b,'voice_join')['peers'])==1
    assert browser.post('/api/profile',headers={'Authorization':'Bearer '+tb},json={'nickname':'Bravo2','status':'hello'}).json['ok']
    assert call(a,'admin_action',{'action':'delete_room','id':rid})['ok']
    assert call(b,'room_join',{'room_id':1})['ok']
    a.disconnect();b.disconnect();print('PASS: rooms, persistence, roles, mute, profile, voice membership, deletion')
