"""Run: python test_tab_sessions.py (uses a temporary database)."""
import os
import tempfile
from pathlib import Path
from contextlib import closing
from werkzeug.security import generate_password_hash
import database

with tempfile.TemporaryDirectory() as tmp:
    database.DB_PATH = Path(tmp) / 'test.db'
    os.environ['STARCHAT_SECRET_KEY'] = 'test-only-key'
    from app import app, socketio
    with closing(database.get_db()) as db:
        for name in ('test_a', 'test_b'):
            db.execute('INSERT INTO users (username,nickname,password_hash) VALUES (?,?,?)',
                       (name, name, generate_password_hash('Test123456')))
        db.commit()
    browser = app.test_client()
    browser.get('/login')
    with browser.session_transaction() as session:
        csrf = session['csrf_token']
    def login(name):
        r = browser.post('/login', data={'username':name,'password':'Test123456','csrf_token':csrf})
        assert r.status_code == 200, r.status_code
        return r.json['token']
    def headers(token):
        return {'Authorization':'Bearer '+token}
    a, b = login('test_a'), login('test_b')
    assert a != b
    assert browser.get('/api/session', headers=headers(a)).json['username'] == 'test_a'
    assert browser.get('/api/session', headers=headers(b)).json['username'] == 'test_b'
    ca = socketio.test_client(app, flask_test_client=browser, auth={'token':a})
    cb = socketio.test_client(app, flask_test_client=browser, auth={'token':b})
    assert ca.is_connected() and cb.is_connected()
    ca.get_received(); cb.get_received()
    ca.emit('chat_message', {'message':'hello','username':'fake'})
    assert any(e['name']=='chat_message' and e['args'][0]['username']=='test_a' for e in cb.get_received())
    assert browser.post('/logout', headers=headers(a)).status_code == 200
    assert not ca.is_connected() and cb.is_connected()
    assert browser.get('/api/session', headers=headers(a)).status_code == 401
    assert browser.get('/api/session', headers=headers(b)).json['username'] == 'test_b'
    cb.get_received()
    cb.emit('chat_message', {'message':'still online'})
    assert any(e['name']=='chat_message' and e['args'][0]['message']=='still online' for e in cb.get_received())
    cb.disconnect()
    print('PASS: independent logins, message broadcast, targeted logout, remaining client.')
